# ---
# title: test-s01-s04-statistical-and-soak
# description: S01(표본 부족 차단)·S02(베이스라인 상대 대조)·S03(콜드 스타트 워밍업 분리)·S04(워치독 자동 롤백 및 임의 단계 램프업) 시뮬레이션 테스트
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-19'
# ---
# [왜] 통계적 오탐/미탐, 콜드 스타트 지연 왜곡, 장기 누수 감시 누락을 결정적 시뮬레이션으로 검증하기 위함이다.
# [동작] S01~S04 각각에 대해 정상·장애·외부 동반 장애·표본 부족·장기 누수 시나리오를 실행하고 판정과 트래픽 전이를 단언한다.
# [확인] python3 -m unittest tests/scenarios/test_s01_s04_statistical_and_soak.py -v로 검증한다.
# [한계] 실제 Cloud Monitoring 네트워크 왕복 대신 FakeMetricsBackend를 사용한다.
"""S01~S04 시나리오 시뮬레이션 단위 테스트."""
from __future__ import annotations

import unittest

from engine.canary_rollout import (
    AnalysisThresholds,
    GcloudRunBackend,
    ProbeSummary,
    RevisionMetrics,
    RolloutController,
    ServiceSnapshot,
    TrafficAllocation,
    evaluate_canary_health,
    parse_steps,
)
from tests.scenarios.fakes import (
    VALID_DIGEST_IMAGE,
    FakeCloudRunBackend,
    FakeMetricsBackend,
    FakeProbeRunner,
    ServiceRecord,
    make_single_service_manifest,
)


class StatisticalAndSoakScenarioTests(unittest.TestCase):
    def test_s01_low_traffic_inconclusive_blocks_blind_advance_without_false_rollback(self) -> None:
        """S01: 표본이 최소 기준 미만이면 롤백하지 않되 맹목 승격을 차단(INCONCLUSIVE)한다."""
        verdict = evaluate_canary_health(
            baseline=RevisionMetrics("svc-00001", requests=100, errors_5xx=0, latency_p50_ms=40, latency_p95_ms=90),
            canary=RevisionMetrics("svc-00002", requests=2, errors_5xx=0, latency_p50_ms=45, latency_p95_ms=95),
            synthetic=ProbeSummary(total=3, passed=3, failed=0, p95_ms=80.0),
            thresholds=AnalysisThresholds(min_canary_requests=15),
        )
        self.assertEqual(verdict.verdict, "INCONCLUSIVE")
        self.assertFalse(verdict.should_rollback)
        self.assertFalse(verdict.can_advance)

        # advance() 역시 INCONCLUSIVE면 승격을 차단하고 카나리 비율을 유지해야 한다.
        run = FakeCloudRunBackend(
            {
                "media-orchestrator-gateway": ServiceRecord(
                    service="media-orchestrator-gateway",
                    url="https://gw.run.app",
                    latest_ready="media-orchestrator-gateway-00002",
                    traffic=[
                        TrafficAllocation("media-orchestrator-gateway-00001", 99, tag="stable"),
                        TrafficAllocation(
                            "media-orchestrator-gateway-00002",
                            1,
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
            probe_runner=FakeProbeRunner(summary=ProbeSummary(total=2, passed=2, failed=0, p95_ms=70.0)),
        )
        res = ctrl.advance()
        self.assertEqual(res["status"], "BLOCKED_INCONCLUSIVE")
        self.assertFalse(res["rolled_back"])
        self.assertEqual(run.describe_service("demo-proj", "asia-northeast3", "media-orchestrator-gateway").canary_percent(), 1)

    def test_s02_baseline_vs_canary_suppresses_external_outage_and_catches_relative_regression(self) -> None:
        """S02: 외부 장애로 stable·canary가 동반 상승하면 오탐 롤백을 억제하고, canary만 악화되면 즉시 롤백한다."""
        thresholds = AnalysisThresholds(
            min_canary_requests=20,
            min_baseline_requests=20,
            max_error_rate=0.02,
            max_error_rate_delta=0.015,
            max_p95_ratio_vs_baseline=2.0,
            min_regression_p95_ms=250.0,
        )
        # 케이스 A: 외부 의존성 장애로 stable 4.0%, canary 4.5% (차이 +0.5% <= +1.5%) -> 오탐 롤백 억제
        shared_outage = evaluate_canary_health(
            baseline=RevisionMetrics("rev-1", requests=200, errors_5xx=8, latency_p50_ms=90, latency_p95_ms=200),
            canary=RevisionMetrics("rev-2", requests=100, errors_5xx=4, latency_p50_ms=95, latency_p95_ms=220),
            synthetic=ProbeSummary(total=20, passed=20, failed=0, p95_ms=150.0),
            thresholds=thresholds,
        )
        self.assertEqual(shared_outage.verdict, "PASS")
        self.assertFalse(shared_outage.should_rollback)

        # 케이스 B: 절대 상한(3000ms) 미만이지만 stable 90ms 대비 canary 450ms(5x) 악화 -> 상대 퇴행 탐지 롤백
        latency_regression = evaluate_canary_health(
            baseline=RevisionMetrics("rev-1", requests=200, errors_5xx=0, latency_p50_ms=40, latency_p95_ms=90),
            canary=RevisionMetrics("rev-2", requests=100, errors_5xx=0, latency_p50_ms=180, latency_p95_ms=450),
            synthetic=ProbeSummary(total=20, passed=20, failed=0, p95_ms=120.0),
            thresholds=thresholds,
        )
        self.assertEqual(latency_regression.verdict, "FAIL")
        self.assertTrue(latency_regression.should_rollback)

        # 케이스 C: canary만 5xx 5% 상승 (stable 0.5%) -> 즉시 FAIL 롤백
        err_regression = evaluate_canary_health(
            baseline=RevisionMetrics("rev-1", requests=200, errors_5xx=1, latency_p50_ms=40, latency_p95_ms=90),
            canary=RevisionMetrics("rev-2", requests=100, errors_5xx=5, latency_p50_ms=45, latency_p95_ms=95),
            synthetic=ProbeSummary(total=20, passed=20, failed=0, p95_ms=90.0),
            thresholds=thresholds,
        )
        self.assertEqual(err_regression.verdict, "FAIL")
        self.assertTrue(err_regression.should_rollback)

    def test_s03_warmup_pre_traffic_aborts_at_zero_percent_without_touching_stable(self) -> None:
        """S03: 0% 태그 워밍업/검수가 실패하면 1% 트래픽조차 열지 않고 stable 100%를 무영향 유지한다."""
        run = FakeCloudRunBackend(
            {
                "media-orchestrator-gateway": ServiceRecord(
                    service="media-orchestrator-gateway",
                    url="https://gw.run.app",
                    latest_ready="media-orchestrator-gateway-00001",
                    traffic=[TrafficAllocation("media-orchestrator-gateway-00001", 100, tag="stable")],
                )
            }
        )
        probes = FakeProbeRunner(
            summary=ProbeSummary(total=4, passed=2, failed=2, p95_ms=5000.0, failures=("/readyz: 503",))
        )
        ctrl = RolloutController(
            manifest=make_single_service_manifest(),
            run_backend=run,
            metrics_backend=FakeMetricsBackend({}),
            probe_runner=probes,
        )
        res = ctrl.start(image=VALID_DIGEST_IMAGE)
        self.assertEqual(res["status"], "ABORTED_PRE_TRAFFIC")
        self.assertTrue(res["rolled_back"])
        # 트래픽 이력에 카나리 비율 > 0%가 단 한 번도 들어가면 안 된다.
        for alloc in run.services["media-orchestrator-gateway"].history:
            self.assertEqual(alloc, {"media-orchestrator-gateway-00001": 100})

    def test_s04_arbitrary_ramp_1_5_25_50_100_and_watchdog_auto_rollback_on_delayed_leak(self) -> None:
        """S04: 임의 단계(1->5->25->50->100%) 정상 승격과 장기 누수 워치독 자동 롤백을 모두 검증한다."""
        self.assertEqual(parse_steps("1,5,25,50"), (1, 5, 25, 50))
        self.assertEqual(parse_steps("10,50"), (10, 50))

        # 1) 1% -> 5% -> 25% -> 50% -> 100% 전체 정상 전이
        run = FakeCloudRunBackend(
            {
                "media-orchestrator-gateway": ServiceRecord(
                    service="media-orchestrator-gateway",
                    url="https://gw.run.app",
                    latest_ready="media-orchestrator-gateway-00001",
                    traffic=[TrafficAllocation("media-orchestrator-gateway-00001", 100, tag="stable")],
                )
            }
        )
        healthy_metrics = FakeMetricsBackend(
            {
                "media-orchestrator-gateway-00001": RevisionMetrics("media-orchestrator-gateway-00001", 200, 0, 40, 90),
                "media-orchestrator-gateway-00002": RevisionMetrics("media-orchestrator-gateway-00002", 50, 0, 42, 95),
            }
        )
        ctrl = RolloutController(
            manifest=make_single_service_manifest(steps=(1, 5, 25, 50)),
            run_backend=run,
            metrics_backend=healthy_metrics,
            probe_runner=FakeProbeRunner(),
        )
        r0 = ctrl.start(image=VALID_DIGEST_IMAGE)
        self.assertEqual(r0["status"], "CANARY_ACTIVE")
        self.assertEqual(r0["current_percent"], 1)
        for expected_pct in (5, 25, 50):
            r = ctrl.advance()
            self.assertEqual(r["status"], "CANARY_ADVANCED")
            self.assertEqual(r["current_percent"], expected_pct)
        r_final = ctrl.advance()
        self.assertEqual(r_final["status"], "PROMOTED_100")
        self.assertEqual(r_final["prev_stable_revision"], "media-orchestrator-gateway-00001")

        # 2) 카나리가 없을 때 워치독은 즉시 NO_ACTIVE_CANARY 반환
        idle_obs = ctrl.observe()
        self.assertTrue(idle_obs["passed"])
        self.assertEqual(idle_obs["results"][0]["status"], "NO_ACTIVE_CANARY")

        # 3) 장기 침지 중 25% 구간에서 메모리 누수/인스턴스 크래시 발생 -> 워치독이 즉시 stable=100 자동 롤백
        leaking_run = FakeCloudRunBackend(
            {
                "media-orchestrator-gateway": ServiceRecord(
                    service="media-orchestrator-gateway",
                    url="https://gw.run.app",
                    latest_ready="media-orchestrator-gateway-00002",
                    traffic=[
                        TrafficAllocation("media-orchestrator-gateway-00001", 75, tag="stable"),
                        TrafficAllocation(
                            "media-orchestrator-gateway-00002",
                            25,
                            tag="canary",
                            url="https://canary---gw.run.app",
                        ),
                    ],
                )
            }
        )
        leaking_metrics = FakeMetricsBackend(
            {
                "media-orchestrator-gateway-00001": RevisionMetrics("media-orchestrator-gateway-00001", 300, 0, 40, 90),
                "media-orchestrator-gateway-00002": RevisionMetrics(
                    "media-orchestrator-gateway-00002",
                    100,
                    0,
                    50,
                    110,
                    instance_crashes=2,
                ),
            }
        )
        wd_ctrl = RolloutController(
            manifest=make_single_service_manifest(),
            run_backend=leaking_run,
            metrics_backend=leaking_metrics,
            probe_runner=FakeProbeRunner(),
        )
        # 3-1) auto_rollback=False 관찰에서도 FAIL이면 passed=False를 정확히 반환해야 한다.
        obs_dry = wd_ctrl.observe(auto_rollback=False)
        self.assertFalse(obs_dry["passed"])
        self.assertEqual(obs_dry["results"][0]["status"], "OBSERVED_FAIL")
        self.assertFalse(obs_dry["results"][0]["rolled_back"])

        # 3-2) auto_rollback=True 관찰 시 즉시 stable=100 자동 롤백
        obs = wd_ctrl.observe(auto_rollback=True)
        self.assertFalse(obs["passed"])
        self.assertEqual(obs["results"][0]["status"], "AUTO_ROLLED_BACK")
        snap = leaking_run.describe_service("demo-proj", "asia-northeast3", "media-orchestrator-gateway")
        self.assertEqual(snap.canary_percent(), 0)
        self.assertEqual(snap.revision_percent("media-orchestrator-gateway-00001"), 100)

    def test_s03_scale_to_zero_isolated_cold_start_tail_suppressed_while_real_slowdown_fails(self) -> None:
        """S03 확장: 스케일-투-제로 소표본 단일 콜드 스타트 p95는 오탐 롤백을 억제하고, 실제 지연·오류는 즉시 롤백한다."""
        thresholds = AnalysisThresholds(min_canary_requests=15, max_p95_ms=4000.0)
        # 실측 재현: 표본 15건, 5xx 0, 크래시 0, p50 17.7ms, 합성 15/15 p95 142ms, 단일 콜드 스타트 p95 27809ms
        cold_start_only = evaluate_canary_health(
            baseline=RevisionMetrics("web-00002", requests=0, errors_5xx=0, latency_p50_ms=0.0, latency_p95_ms=0.0),
            canary=RevisionMetrics("web-00006", requests=15, errors_5xx=0, latency_p50_ms=17.72, latency_p95_ms=27809.49),
            synthetic=ProbeSummary(total=15, passed=15, failed=0, p95_ms=142.45),
            thresholds=thresholds,
        )
        self.assertEqual(cold_start_only.verdict, "PASS")
        self.assertFalse(cold_start_only.should_rollback)
        self.assertTrue(cold_start_only.can_advance)
        self.assertTrue(any("콜드 스타트" in reason for reason in cold_start_only.reasons))

        # 실측 재현 2(유휴 기준선 0건 + pre_check 워밍업/프로브 겹침 표본 30건): 오탐 롤백 억제
        idle_overlap_cold_start = evaluate_canary_health(
            baseline=RevisionMetrics("web-00002", requests=0, errors_5xx=0, latency_p50_ms=0.0, latency_p95_ms=0.0),
            canary=RevisionMetrics("web-00008", requests=30, errors_5xx=0, latency_p50_ms=18.6, latency_p95_ms=8292.0),
            synthetic=ProbeSummary(total=15, passed=15, failed=0, p95_ms=369.95),
            thresholds=thresholds,
        )
        self.assertEqual(idle_overlap_cold_start.verdict, "PASS")
        self.assertFalse(idle_overlap_cold_start.should_rollback)
        self.assertTrue(idle_overlap_cold_start.can_advance)
        self.assertTrue(any("콜드 스타트" in reason for reason in idle_overlap_cold_start.reasons))

        # 반례 1a: 실트래픽 활성 기준선(>= min_baseline_requests)에서는 표본 20건 이상 p95 초과 시 즉시 FAIL 롤백
        active_baseline_slow = evaluate_canary_health(
            baseline=RevisionMetrics("web-00002", requests=50, errors_5xx=0, latency_p50_ms=25.0, latency_p95_ms=180.0),
            canary=RevisionMetrics("web-00006", requests=20, errors_5xx=0, latency_p50_ms=20.0, latency_p95_ms=5000.0),
            synthetic=ProbeSummary(total=15, passed=15, failed=0, p95_ms=140.0),
            thresholds=thresholds,
        )
        self.assertEqual(active_baseline_slow.verdict, "FAIL")
        self.assertTrue(active_baseline_slow.should_rollback)

        # 반례 1b: 유휴 기준선이라도 표본 50건 이상 구간에서의 p95 초과는 즉시 FAIL 롤백
        large_idle_sample_slow = evaluate_canary_health(
            baseline=RevisionMetrics("web-00002", requests=0, errors_5xx=0, latency_p50_ms=0.0, latency_p95_ms=0.0),
            canary=RevisionMetrics("web-00006", requests=50, errors_5xx=0, latency_p50_ms=20.0, latency_p95_ms=5000.0),
            synthetic=ProbeSummary(total=15, passed=15, failed=0, p95_ms=140.0),
            thresholds=thresholds,
        )
        self.assertEqual(large_idle_sample_slow.verdict, "FAIL")
        self.assertTrue(large_idle_sample_slow.should_rollback)

        # 반례 5(적대적 검증 C2): 소표본 실트래픽(14/14 100% 5xx)이 합성 프로브 15/15 성공 뒤에 숨어 PASS 되지 않아야 함
        sub_threshold_5xx = evaluate_canary_health(
            baseline=RevisionMetrics("web-00002", requests=0, errors_5xx=0, latency_p50_ms=0.0, latency_p95_ms=0.0),
            canary=RevisionMetrics("web-00009", requests=14, errors_5xx=14, latency_p50_ms=50.0, latency_p95_ms=120.0),
            synthetic=ProbeSummary(total=15, passed=15, failed=0, p95_ms=140.0),
            thresholds=thresholds,
        )
        self.assertEqual(sub_threshold_5xx.verdict, "FAIL")
        self.assertTrue(sub_threshold_5xx.should_rollback)
        self.assertFalse(sub_threshold_5xx.can_advance)

        # 반례 6(이중 계상 차단): canary=8 + synthetic=8이 합산 16으로 오판되지 않고 max(8, 8)=8 < 15로 INCONCLUSIVE
        double_count_attempt = evaluate_canary_health(
            baseline=RevisionMetrics("web-00002", requests=0, errors_5xx=0, latency_p50_ms=0.0, latency_p95_ms=0.0),
            canary=RevisionMetrics("web-00009", requests=8, errors_5xx=0, latency_p50_ms=20.0, latency_p95_ms=80.0),
            synthetic=ProbeSummary(total=8, passed=8, failed=0, p95_ms=80.0),
            thresholds=thresholds,
        )
        self.assertEqual(double_count_attempt.verdict, "INCONCLUSIVE")
        self.assertFalse(double_count_attempt.can_advance)

        # 반례 2: p50 자체가 느린(> max_p95_ms * 0.25) 전반적 지연 회귀는 즉시 FAIL 롤백
        systemic_slow = evaluate_canary_health(
            baseline=RevisionMetrics("web-00002", requests=0, errors_5xx=0, latency_p50_ms=0.0, latency_p95_ms=0.0),
            canary=RevisionMetrics("web-00006", requests=15, errors_5xx=0, latency_p50_ms=1500.0, latency_p95_ms=5000.0),
            synthetic=ProbeSummary(total=15, passed=15, failed=0, p95_ms=140.0),
            thresholds=thresholds,
        )
        self.assertEqual(systemic_slow.verdict, "FAIL")
        self.assertTrue(systemic_slow.should_rollback)

        # 반례 3: 웜 합성 프로브 자체가 느린 경우 즉시 FAIL 롤백
        slow_synthetic = evaluate_canary_health(
            baseline=RevisionMetrics("web-00002", requests=0, errors_5xx=0, latency_p50_ms=0.0, latency_p95_ms=0.0),
            canary=RevisionMetrics("web-00006", requests=15, errors_5xx=0, latency_p50_ms=18.0, latency_p95_ms=5000.0),
            synthetic=ProbeSummary(total=15, passed=15, failed=0, p95_ms=4500.0),
            thresholds=thresholds,
        )
        self.assertEqual(slow_synthetic.verdict, "FAIL")
        self.assertTrue(slow_synthetic.should_rollback)

        # 반례 4: 합성 프로브 근거가 0건(내부 서비스 등)이면 콜드 스타트 예외 미적용 -> FAIL 롤백
        no_synthetic = evaluate_canary_health(
            baseline=RevisionMetrics("web-00002", requests=0, errors_5xx=0, latency_p50_ms=0.0, latency_p95_ms=0.0),
            canary=RevisionMetrics("web-00006", requests=15, errors_5xx=0, latency_p50_ms=18.0, latency_p95_ms=5000.0),
            synthetic=ProbeSummary(total=0, passed=0, failed=0, p95_ms=0.0),
            thresholds=thresholds,
        )
        self.assertEqual(no_synthetic.verdict, "FAIL")
        self.assertTrue(no_synthetic.should_rollback)

    def test_gcloud_update_traffic_uses_update_tags_with_remove_tags_and_skips_missing_tags(self) -> None:
        """GcloudRunBackend.update_traffic는 --set-tags 대신 --update-tags를 쓰고 존재 태그만 --remove-tags로 제거한다."""
        recorded_cmds: list[list[str]] = []

        class RecordingGcloudBackend(GcloudRunBackend):
            def __init__(self, current_tags: tuple[str, ...]) -> None:
                self._current_tags = current_tags

            def describe_service(self, project: str, region: str, service: str) -> ServiceSnapshot:
                allocs = tuple(
                    TrafficAllocation(revision="svc-00001", percent=100 if idx == 0 else 0, tag=tag)
                    for idx, tag in enumerate(self._current_tags)
                )
                return ServiceSnapshot(
                    service=service,
                    region=region,
                    url="https://svc.run.app",
                    latest_ready_revision="svc-00002",
                    traffic=allocs,
                )

            def _run_gcloud(self, args: list[str], *, timeout: int = 120) -> str:
                recorded_cmds.append(list(args))
                return "{}"

        # 1) canary 태그 존재 시: --remove-tags=canary와 --update-tags가 공존(--set-tags 절대 금지)
        with_canary = RecordingGcloudBackend(current_tags=("stable", "canary"))
        with_canary.update_traffic(
            project="demo-proj",
            region="asia-northeast3",
            service="settlebook-web",
            revisions_percent={"svc-00002": 100},
            set_tags={"stable": "svc-00002", "prev-stable": "svc-00001"},
            remove_tags=("canary",),
        )
        self.assertEqual(len(recorded_cmds), 1)
        cmd_promote = recorded_cmds[0]
        self.assertIn("--remove-tags=canary", cmd_promote)
        self.assertIn("--update-tags=stable=svc-00002,prev-stable=svc-00001", cmd_promote)
        self.assertFalse(any(arg.startswith("--set-tags=") for arg in cmd_promote))

        # 2) 이미 100% 승격 후 canary 태그가 없을 때(비상 롤백): 없는 canary 태그의 --remove-tags 생략
        without_canary = RecordingGcloudBackend(current_tags=("stable", "prev-stable"))
        without_canary.update_traffic(
            project="demo-proj",
            region="asia-northeast3",
            service="settlebook-web",
            revisions_percent={"svc-00001": 100},
            set_tags={"stable": "svc-00001", "prev-stable": "svc-00002"},
            remove_tags=("canary",),
        )
        self.assertEqual(len(recorded_cmds), 2)
        cmd_emergency = recorded_cmds[1]
        self.assertFalse(any(arg.startswith("--remove-tags=") for arg in cmd_emergency))
        self.assertIn("--update-tags=stable=svc-00001,prev-stable=svc-00002", cmd_emergency)
        self.assertFalse(any(arg.startswith("--set-tags=") for arg in cmd_emergency))


if __name__ == "__main__":
    unittest.main()
