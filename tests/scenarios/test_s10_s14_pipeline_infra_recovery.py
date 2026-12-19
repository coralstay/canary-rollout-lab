# ---
# title: test-s10-s14-pipeline-infra-recovery
# description: S10(중복 카나리 차단)·S11(취소/좀비 자동 복구)·S12(Terraform traffic 보호)·S13(읽기 전용 프로브)·S14(불변 다이제스트 및 10초 비상 수동 롤백) 시뮬레이션 테스트
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-19'
# ---
# [왜] 운영 사고가 가장 빈번한 중복 배포, 취소 중단, 원장 오염, 태그 변조, 사후 비상 복구 분기를 결정적으로 검증하기 위함이다.
# [동작] S10~S14 각 실패·중단·공격 입력을 주입해 자동 차단과 복구 트래픽 100% 일치를 단언한다.
# [확인] python3 -m unittest tests/scenarios/test_s10_s14_pipeline_infra_recovery.py -v로 검증한다.
# [한계] 실제 GitHub Actions concurrency 락과 Terraform apply 실행은 각 저장소 워크플로 계약 테스트에서 함께 검증한다.
"""S10~S14 파이프라인·인프라·운영 격리·비상 복구 시나리오 테스트."""
from __future__ import annotations

import unittest

from engine.canary_rollout import (
    ProbeSummary,
    ProbeTarget,
    RevisionMetrics,
    RolloutController,
    TrafficAllocation,
    check_terraform_cloudrun_traffic_protected,
    validate_image_reference,
)
from tests.scenarios.fakes import (
    VALID_DIGEST_IMAGE,
    FakeCloudRunBackend,
    FakeMetricsBackend,
    FakeProbeRunner,
    ServiceRecord,
    make_single_service_manifest,
)


class PipelineInfraAndRecoveryScenarioTests(unittest.TestCase):
    def test_s10_duplicate_canary_start_blocked_to_protect_stable_anchor(self) -> None:
        """S10: 카나리 트래픽이 이미 활성화된 상태에서 신규 start 호출 시 즉시 차단한다."""
        run = FakeCloudRunBackend(
            {
                "media-orchestrator-gateway": ServiceRecord(
                    "media-orchestrator-gateway",
                    "https://gw.run.app",
                    "media-orchestrator-gateway-00002",
                    [
                        TrafficAllocation("media-orchestrator-gateway-00001", 95, tag="stable"),
                        TrafficAllocation(
                            "media-orchestrator-gateway-00002",
                            5,
                            tag="canary",
                            url="https://canary---gw.run.app",
                        ),
                    ],
                )
            }
        )
        ctrl = RolloutController(
            manifest=make_single_service_manifest(),
            run_backend=run,
            metrics_backend=FakeMetricsBackend({}),
            probe_runner=FakeProbeRunner(),
        )
        with self.assertRaisesRegex(RuntimeError, "중복 카나리 차단"):
            ctrl.start(image=VALID_DIGEST_IMAGE)

    def test_s11_cancelled_mid_soak_auto_restores_stable_and_stale_watchdog_rolls_back(self) -> None:
        """S11: 관찰 중 KeyboardInterrupt/취소 시 즉시 stable=100으로 복구하고, 만료 카나리는 워치독이 정리한다."""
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
        # 0번 호출(워밍업)은 성공하고, 1번 호출(본 관찰 창)에서 취소 예외 발생
        probes = FakeProbeRunner(raise_on_call=KeyboardInterrupt("workflow cancelled"), raise_on_call_index=1)
        ctrl = RolloutController(
            manifest=make_single_service_manifest(),
            run_backend=run,
            metrics_backend=FakeMetricsBackend({}),
            probe_runner=probes,
        )
        with self.assertRaises(KeyboardInterrupt):
            ctrl.start(image=VALID_DIGEST_IMAGE)

        snap = run.describe_service("demo-proj", "asia-northeast3", "media-orchestrator-gateway")
        self.assertEqual(snap.canary_percent(), 0)
        self.assertEqual(snap.revision_percent("media-orchestrator-gateway-00001"), 100)

        # 만료된 좀비 카나리(30시간 방치 > 24시간) 자동 정리 검증
        stale_run = FakeCloudRunBackend(
            {
                "media-orchestrator-gateway": ServiceRecord(
                    "media-orchestrator-gateway",
                    "https://gw.run.app",
                    "media-orchestrator-gateway-00002",
                    [
                        TrafficAllocation("media-orchestrator-gateway-00001", 95, tag="stable"),
                        TrafficAllocation(
                            "media-orchestrator-gateway-00002",
                            5,
                            tag="canary",
                            url="https://canary---gw.run.app",
                        ),
                    ],
                )
            }
        )
        stale_ctrl = RolloutController(
            manifest=make_single_service_manifest(),
            run_backend=stale_run,
            metrics_backend=FakeMetricsBackend({}),
            probe_runner=FakeProbeRunner(),
        )
        stale_res = stale_ctrl.observe(canary_age_hours=30.0, rollback_on_stale=True)
        self.assertFalse(stale_res["passed"])
        self.assertEqual(stale_res["results"][0]["status"], "STALE_CANARY_ROLLED_BACK")
        self.assertEqual(
            stale_run.describe_service("demo-proj", "asia-northeast3", "media-orchestrator-gateway").canary_percent(),
            0,
        )

    def test_s12_terraform_ignore_changes_traffic_guard_blocks_unprotected_cloudrun(self) -> None:
        """S12: Terraform google_cloud_run_v2_service에 traffic ignore_changes가 빠지면 차단한다."""
        unsafe_tf = '''
        resource "google_cloud_run_v2_service" "gateway" {
          lifecycle {
            ignore_changes = [template[0].containers[0].image, scaling]
          }
        }
        '''
        ok_bad, missing_bad = check_terraform_cloudrun_traffic_protected(unsafe_tf)
        self.assertFalse(ok_bad)
        self.assertEqual(missing_bad, ["gateway"])

        safe_tf = '''
        resource "google_cloud_run_v2_service" "gateway" {
          lifecycle {
            ignore_changes = [template[0].containers[0].image, scaling, traffic]
          }
        }
        '''
        ok_good, missing_good = check_terraform_cloudrun_traffic_protected(safe_tf)
        self.assertTrue(ok_good)
        self.assertEqual(missing_good, [])

    def test_s13_non_readonly_probe_rejected_to_prevent_ledger_pollution(self) -> None:
        """S13: POST/PUT/DELETE 합성 프로브는 운영 금융 원장 오염 방지를 위해 즉시 거부한다."""
        for unsafe_method in ("POST", "PUT", "DELETE", "PATCH"):
            with self.assertRaisesRegex(ValueError, "읽기 전용"):
                ProbeTarget(path="/api/v1/settlements", method=unsafe_method).validate()
        ProbeTarget(path="/v3/api-docs", method="GET").validate()
        ProbeTarget(path="/", method="HEAD").validate()

    def test_s14_immutable_digest_enforced_and_emergency_post_promote_rollback_restores_prev_stable(self) -> None:
        """S14: 가변 태그(:sha) 거부, 승격 직후 프로브 실패 자동 복구, 승격 후 비상 수동 롤백(prev-stable=100)을 검증한다."""
        with self.assertRaisesRegex(ValueError, "불변 다이제스트"):
            validate_image_reference(
                "asia-northeast3-docker.pkg.dev/demo/app/svc:deadbeef",
                require_digest=True,
            )
        validate_image_reference(VALID_DIGEST_IMAGE, require_digest=True)

        # 1) 승격 직후 사후 프로브 실패 시 prev-stable로 자동 복구
        run_post_fail = FakeCloudRunBackend(
            {
                "media-orchestrator-gateway": ServiceRecord(
                    "media-orchestrator-gateway",
                    "https://gw.run.app",
                    "media-orchestrator-gateway-00002",
                    [
                        TrafficAllocation("media-orchestrator-gateway-00001", 50, tag="stable"),
                        TrafficAllocation(
                            "media-orchestrator-gateway-00002",
                            50,
                            tag="canary",
                            url="https://canary---gw.run.app",
                        ),
                    ],
                )
            }
        )
        ctrl_post_fail = RolloutController(
            manifest=make_single_service_manifest(),
            run_backend=run_post_fail,
            metrics_backend=FakeMetricsBackend(
                {
                    "media-orchestrator-gateway-00001": RevisionMetrics("media-orchestrator-gateway-00001", 200, 0, 40, 90),
                    "media-orchestrator-gateway-00002": RevisionMetrics("media-orchestrator-gateway-00002", 200, 0, 40, 90),
                }
            ),
            probe_runner=FakeProbeRunner(
                summary_sequence=[
                    ProbeSummary(total=20, passed=20, failed=0, p95_ms=80.0),  # pre-advance OK
                    ProbeSummary(total=4, passed=0, failed=4, p95_ms=500.0, failures=("/: 500",)),  # post-promote FAIL
                ]
            ),
        )
        res_fail = ctrl_post_fail.advance(force_promote=True)
        self.assertEqual(res_fail["status"], "POST_PROMOTE_ROLLED_BACK")
        self.assertTrue(res_fail["rolled_back"])
        snap_fail = run_post_fail.describe_service("demo-proj", "asia-northeast3", "media-orchestrator-gateway")
        self.assertEqual(snap_fail.primary_revision(), "media-orchestrator-gateway-00001")
        self.assertEqual(snap_fail.revision_percent("media-orchestrator-gateway-00001"), 100)

        # 2) 이미 100% 승격 완료된 서비스에서 사후 논리 장애 발생 -> 비상 수동 롤백으로 prev-stable=100 즉시 복구
        run_promoted = FakeCloudRunBackend(
            {
                "media-orchestrator-gateway": ServiceRecord(
                    "media-orchestrator-gateway",
                    "https://gw.run.app",
                    "media-orchestrator-gateway-00002",
                    [
                        TrafficAllocation("media-orchestrator-gateway-00002", 100, tag="stable"),
                        TrafficAllocation("media-orchestrator-gateway-00001", 0, tag="prev-stable"),
                    ],
                )
            }
        )
        ctrl_emerg = RolloutController(
            manifest=make_single_service_manifest(),
            run_backend=run_promoted,
            metrics_backend=FakeMetricsBackend({}),
            probe_runner=FakeProbeRunner(),
        )
        rb = ctrl_emerg.rollback()
        self.assertEqual(rb["mode"], "EMERGENCY_POST_PROMOTE")
        self.assertEqual(rb["restored_revision"], "media-orchestrator-gateway-00001")
        self.assertTrue(rb["rolled_back"])
        snap_after = run_promoted.describe_service("demo-proj", "asia-northeast3", "media-orchestrator-gateway")
        self.assertEqual(snap_after.primary_revision(), "media-orchestrator-gateway-00001")
        self.assertEqual(snap_after.revision_percent("media-orchestrator-gateway-00001"), 100)

        # 3) 적대적 검증 C-1/C1: dev 태그 리비전 롤백 승격 우회 차단, strict_prev_stable 강제, abort_canary_only 이중 롤백 차단
        run_with_dev = FakeCloudRunBackend(
            {
                "media-orchestrator-gateway": ServiceRecord(
                    "media-orchestrator-gateway",
                    "https://gw.run.app",
                    "media-orchestrator-gateway-00003-dev",
                    [
                        TrafficAllocation("media-orchestrator-gateway-00002", 100, tag="stable"),
                        TrafficAllocation("media-orchestrator-gateway-00001", 0, tag="prev-stable"),
                        TrafficAllocation("media-orchestrator-gateway-00003-dev", 0, tag="dev"),
                    ],
                )
            }
        )
        ctrl_sec = RolloutController(
            manifest=make_single_service_manifest(),
            run_backend=run_with_dev,
            metrics_backend=FakeMetricsBackend({}),
            probe_runner=FakeProbeRunner(),
        )
        with self.assertRaises(RuntimeError):
            ctrl_sec.rollback(target_revision="media-orchestrator-gateway-00003-dev")
        with self.assertRaises(RuntimeError):
            ctrl_sec.rollback(target_revision="media-orchestrator-gateway-00009-arbitrary", strict_prev_stable=True)
        noop = ctrl_sec.rollback(abort_canary_only=True)
        self.assertEqual(noop["mode"], "NOOP_NO_ACTIVE_CANARY")
        self.assertFalse(noop["rolled_back"])
        self.assertEqual(
            run_with_dev.describe_service("demo-proj", "asia-northeast3", "media-orchestrator-gateway").primary_revision(),
            "media-orchestrator-gateway-00002",
        )


if __name__ == "__main__":
    unittest.main()
