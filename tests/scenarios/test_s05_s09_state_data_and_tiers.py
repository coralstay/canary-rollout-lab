# ---
# title: test-s05-s09-state-data-and-tiers
# description: S05(파괴적 SQL 차단)·S06(Flyway *:future)·S07(3계층 순차 롤아웃)·S08/S09(세션 어피니티·하위 호환) 시뮬레이션 테스트
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-19'
# ---
# [왜] 데이터베이스 비가역 DDL, 롤백 후 Flyway 부팅 실패, 다중 서비스 버전 엇갈림, 세션·상태 분열 방어가 실제로 동작하는지 검증한다.
# [동작] sql_migration_guard와 RolloutController 다중 계층 시뮬레이션을 실행해 위반 차단과 정상 허용 분기를 단언한다.
# [확인] python3 -m unittest tests/scenarios/test_s05_s09_state_data_and_tiers.py -v로 검증한다.
# [한계] 실제 Cloud SQL 마이그레이션 실행은 settlebook Testcontainers 통합 테스트에서 추가 검증한다.
"""S05~S09 데이터·상태·다중 계층 시나리오 단위 테스트."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from engine.canary_rollout import (
    AnalysisThresholds,
    ProbeTarget,
    RevisionMetrics,
    RolloutController,
    RolloutManifest,
    ServiceTier,
    TrafficAllocation,
)
from engine.sql_migration_guard import check_flyway_future_tolerant, scan_sql_text
from tests.scenarios.fakes import (
    VALID_DIGEST_IMAGE,
    FakeCloudRunBackend,
    FakeMetricsBackend,
    FakeProbeRunner,
    ServiceRecord,
    make_single_service_manifest,
)


class StateDataAndTiersScenarioTests(unittest.TestCase):
    def test_s05_destructive_ddl_blocked_and_safe_expand_allowed(self) -> None:
        """S05: 파괴적 SQL 6종은 정적 차단하고, 안전한 Expand DDL과 명시적 Contract 주석은 허용한다."""
        bad_sql = """
        ALTER TABLE ledger_entries DROP COLUMN old_fee;
        ALTER TABLE settlements RENAME COLUMN amount TO total_amount;
        ALTER TABLE vouchers ALTER COLUMN amount TYPE NUMERIC(20, 4);
        ALTER TABLE vouchers ADD COLUMN tenant_region VARCHAR(32) NOT NULL;
        DROP TABLE temp_old_table;
        TRUNCATE TABLE audit_log;
        """
        violations = scan_sql_text("V6__bad.sql", bad_sql)
        rules = {v.rule for v in violations}
        self.assertEqual(
            rules,
            {
                "NO_DROP_COLUMN",
                "NO_RENAME_COLUMN_OR_TABLE",
                "NO_ALTER_COLUMN_TYPE",
                "NO_ADD_NOT_NULL_WITHOUT_DEFAULT",
                "NO_DROP_TABLE",
                "NO_TRUNCATE_TABLE",
            },
        )

        safe_expand = """
        -- Expand phase: NULL 허용 또는 DEFAULT 포함 추가는 구 리비전과 100% 공존 가능
        ALTER TABLE vouchers ADD COLUMN tenant_region VARCHAR(32);
        ALTER TABLE vouchers ADD COLUMN currency_code VARCHAR(3) NOT NULL DEFAULT 'KRW';
        CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_vouchers_region ON vouchers (tenant_region);
        """
        self.assertEqual(scan_sql_text("V6__safe_expand.sql", safe_expand), [])

        explicit_contract = """
        -- canary-rollout:allow-contract-ddl reason="V5 구 리비전 100% 퇴역 확인 완료"
        ALTER TABLE ledger_entries DROP COLUMN legacy_unused_col;
        """
        self.assertEqual(scan_sql_text("V7__contract.sql", explicit_contract), [])

        # 적대적 우회 차단: COLUMN 키워드 생략, SET NOT NULL, 쉼표 다중 ADD, 문자열 리터럴 '--' 은닉
        evasion_sql = """
        ALTER TABLE vouchers DROP legacy_col;
        ALTER TABLE vouchers ALTER amount TYPE BIGINT;
        ALTER TABLE vouchers ALTER amount SET NOT NULL;
        ALTER TABLE vouchers RENAME old_name TO new_name;
        ALTER TABLE vouchers ADD col_a INT DEFAULT 1, ADD col_b TEXT NOT NULL;
        SELECT '--'; DROP TABLE users;
        """
        evasion_rules = {v.rule for v in scan_sql_text("V8__evasion.sql", evasion_sql)}
        self.assertEqual(
            evasion_rules,
            {
                "NO_DROP_COLUMN",
                "NO_ALTER_COLUMN_TYPE",
                "NO_SET_NOT_NULL",
                "NO_RENAME_COLUMN_OR_TABLE",
                "NO_ADD_NOT_NULL_WITHOUT_DEFAULT",
                "NO_DROP_TABLE",
            },
        )

    def test_s06_flyway_ignore_future_migration_enforced(self) -> None:
        """S06: Spring Boot 설정에 ignore-migration-patterns: '*:future' 누락 시 실패하고 존재 시 통과한다."""
        with tempfile.TemporaryDirectory() as tmp:
            bad_cfg = Path(tmp) / "application-bad.yml"
            bad_cfg.write_text("spring:\n  flyway:\n    enabled: true\n", encoding="utf-8")
            ok_bad, missing = check_flyway_future_tolerant([bad_cfg])
            self.assertFalse(ok_bad)
            self.assertEqual(len(missing), 1)

            good_cfg = Path(tmp) / "application-good.yml"
            good_cfg.write_text(
                "spring:\n  flyway:\n    enabled: true\n    ignore-migration-patterns: '*:future'\n",
                encoding="utf-8",
            )
            ok_good, missing_good = check_flyway_future_tolerant([good_cfg])
            self.assertTrue(ok_good)
            self.assertEqual(missing_good, [])

            commented_cfg = Path(tmp) / "application-commented.yml"
            commented_cfg.write_text(
                "spring:\n  flyway:\n    # ignore-migration-patterns: '*:future'\n",
                encoding="utf-8",
            )
            ok_commented, _ = check_flyway_future_tolerant([commented_cfg])
            self.assertFalse(ok_commented)

    def test_s07_multi_tier_sequential_rollout_blocks_web_while_api_canary_is_active(self) -> None:
        """S07: settlebook 3계층(simulator->api->web)에서 api 카나리가 끝나기 전에 web 카나리 시작을 차단한다."""
        manifest = RolloutManifest(
            schema_version=1,
            app_name="settlebook",
            project_id="settlebook-coralstay",
            region="asia-northeast3",
            default_steps=(1, 5, 25, 50),
            tiers=(
                ServiceTier(name="simulator", service="external-simulator", ingress="internal"),
                ServiceTier(name="api", service="settlebook-api", ingress="internal"),
                ServiceTier(
                    name="web",
                    service="settlebook-web",
                    ingress="all",
                    session_affinity=True,
                    probes=(ProbeTarget(path="/"), ProbeTarget(path="/v3/api-docs")),
                ),
            ),
            thresholds=AnalysisThresholds(min_canary_requests=10),
            soak_seconds=0,
        )
        run = FakeCloudRunBackend(
            {
                "external-simulator": ServiceRecord(
                    "external-simulator",
                    "https://sim.internal",
                    "external-simulator-00001",
                    [TrafficAllocation("external-simulator-00001", 100, tag="stable")],
                ),
                "settlebook-api": ServiceRecord(
                    "settlebook-api",
                    "https://api.internal",
                    "settlebook-api-00002",
                    [
                        TrafficAllocation("settlebook-api-00001", 90, tag="stable"),
                        TrafficAllocation("settlebook-api-00002", 10, tag="canary", url="https://canary---api.internal"),
                    ],
                ),
                "settlebook-web": ServiceRecord(
                    "settlebook-web",
                    "https://web.run.app",
                    "settlebook-web-00001",
                    [TrafficAllocation("settlebook-web-00001", 100, tag="stable")],
                ),
            }
        )
        ctrl = RolloutController(
            manifest=manifest,
            run_backend=run,
            metrics_backend=FakeMetricsBackend(
                {
                    "settlebook-api-00001": RevisionMetrics("settlebook-api-00001", 200, 0, 50, 120),
                    "settlebook-api-00002": RevisionMetrics("settlebook-api-00002", 40, 0, 52, 125),
                    "settlebook-web-00001": RevisionMetrics("settlebook-web-00001", 200, 0, 30, 80),
                    "settlebook-web-00002": RevisionMetrics("settlebook-web-00002", 40, 0, 32, 85),
                }
            ),
            probe_runner=FakeProbeRunner(),
        )
        with self.assertRaisesRegex(RuntimeError, "계층 순차 롤아웃 위반"):
            ctrl.start(image=VALID_DIGEST_IMAGE, tier_name="web")

        # api를 100% 승격하고 나면 web 카나리가 정상 시작되어야 한다.
        api_prom = ctrl.advance(tier_name="api", force_promote=True)
        self.assertEqual(api_prom["status"], "PROMOTED_100")

        web_start = ctrl.start(image=VALID_DIGEST_IMAGE, tier_name="web")
        self.assertEqual(web_start["status"], "CANARY_ACTIVE")
        self.assertEqual(web_start["current_percent"], 1)

    def test_s08_s09_session_affinity_enabled_during_canary_deploy(self) -> None:
        """S08/S09: 카나리 배포 시 세션 어피니티(--session-affinity)가 백엔드 배포 호출에 반드시 전달된다."""
        run = FakeCloudRunBackend(
            {
                "media-orchestrator-gateway": ServiceRecord(
                    "media-orchestrator-gateway",
                    "https://gw.run.app",
                    "media-orchestrator-gateway-00001",
                    [TrafficAllocation("media-orchestrator-gateway-00001", 100, tag="stable")],
                )
            }
        )
        ctrl = RolloutController(
            manifest=make_single_service_manifest(),
            run_backend=run,
            metrics_backend=FakeMetricsBackend(
                {
                    "media-orchestrator-gateway-00001": RevisionMetrics("media-orchestrator-gateway-00001", 100, 0, 40, 90),
                    "media-orchestrator-gateway-00002": RevisionMetrics("media-orchestrator-gateway-00002", 30, 0, 42, 95),
                }
            ),
            probe_runner=FakeProbeRunner(),
        )
        res = ctrl.start(image=VALID_DIGEST_IMAGE)
        self.assertEqual(res["status"], "CANARY_ACTIVE")
        self.assertEqual(run.services["media-orchestrator-gateway"].session_affinity_calls, [True])


if __name__ == "__main__":
    unittest.main()
