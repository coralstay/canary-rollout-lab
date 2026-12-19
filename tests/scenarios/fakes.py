# ---
# title: scenario-test-fakes
# description: S01~S14 결정적 카나리·롤아웃 시뮬레이션을 위한 가짜 Cloud Run·Cloud Monitoring·합성 프로브 백엔드
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-19'
# ---
# [왜] 실제 Google Cloud API 호출이나 대기 시간(sleep) 없이도 14대 배포·장애 시나리오를 밀리초 단위로 결정적 재현하기 위함이다.
# [동작] FakeCloudRunBackend, FakeMetricsBackend, FakeProbeRunner가 트래픽 전이 이력, 태그 상태, 리비전별 지표, 프로브 결과를 메모리에서 추적한다.
# [확인] tests/scenarios/test_s01_s04_*.py ~ test_s10_s14_*.py 실행으로 검증한다.
# [한계] 실제 gcloud CLI 인자 직렬화 형식은 별도 통합·리허설에서 확인한다.
"""S01~S14 시나리오 시뮬레이션용 결정적 테스트 더블."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from engine.canary_rollout import (
    AnalysisThresholds,
    ProbeSummary,
    ProbeTarget,
    RevisionMetrics,
    RolloutManifest,
    ServiceSnapshot,
    ServiceTier,
    TrafficAllocation,
)

VALID_DIGEST_IMAGE = (
    "asia-northeast3-docker.pkg.dev/demo-proj/app/svc"
    "@sha256:" + ("a" * 64)
)
VALID_DIGEST_IMAGE_2 = (
    "asia-northeast3-docker.pkg.dev/demo-proj/app/svc"
    "@sha256:" + ("b" * 64)
)


@dataclass
class ServiceRecord:
    service: str
    url: str
    latest_ready: str
    traffic: list[TrafficAllocation]
    revision_seq: int = 1
    session_affinity_calls: list[bool] = field(default_factory=list)
    history: list[dict[str, int]] = field(default_factory=list)


class FakeCloudRunBackend:
    def __init__(self, services: dict[str, ServiceRecord]) -> None:
        self.services = services

    def describe_service(self, project: str, region: str, service: str) -> ServiceSnapshot:
        rec = self.services[service]
        return ServiceSnapshot(
            service=service,
            region=region,
            url=rec.url,
            latest_ready_revision=rec.latest_ready,
            traffic=tuple(rec.traffic),
        )

    def deploy_tagged_revision(
        self,
        *,
        project: str,
        region: str,
        service: str,
        image: str,
        tag: str,
        session_affinity: bool,
        env_vars: dict[str, str],
    ) -> ServiceSnapshot:
        rec = self.services[service]
        rec.revision_seq += 1
        rec.session_affinity_calls.append(session_affinity)
        new_rev = f"{service}-0000{rec.revision_seq}"
        rec.latest_ready = new_rev
        rec.traffic = [t for t in rec.traffic if t.tag != tag]
        rec.traffic.append(
            TrafficAllocation(
                revision=new_rev,
                percent=0,
                tag=tag,
                url=f"https://{tag}---{service}.run.app",
            )
        )
        return self.describe_service(project, region, service)

    def update_traffic(
        self,
        *,
        project: str,
        region: str,
        service: str,
        revisions_percent: dict[str, int],
        set_tags: dict[str, str] | None = None,
        remove_tags: tuple[str, ...] = (),
    ) -> ServiceSnapshot:
        if sum(revisions_percent.values()) != 100:
            raise ValueError(f"트래픽 합계가 100이 아닙니다: {revisions_percent}")
        rec = self.services[service]
        rec.history.append(dict(revisions_percent))

        existing_tags: dict[str, str] = {
            t.tag: t.revision for t in rec.traffic if t.tag and t.tag not in remove_tags
        }
        if set_tags:
            for tag, rev in set_tags.items():
                if tag not in remove_tags:
                    existing_tags[tag] = rev

        new_traffic: list[TrafficAllocation] = []
        used_revs: set[str] = set()
        for rev, pct in revisions_percent.items():
            matched_tags = [tag for tag, trev in existing_tags.items() if trev == rev]
            if not matched_tags:
                new_traffic.append(TrafficAllocation(revision=rev, percent=pct))
            else:
                first = True
                for tag in matched_tags:
                    new_traffic.append(
                        TrafficAllocation(
                            revision=rev,
                            percent=pct if first else 0,
                            tag=tag,
                            url=f"https://{tag}---{service}.run.app",
                        )
                    )
                    first = False
            used_revs.add(rev)

        for tag, trev in existing_tags.items():
            if trev not in used_revs:
                new_traffic.append(
                    TrafficAllocation(
                        revision=trev,
                        percent=0,
                        tag=tag,
                        url=f"https://{tag}---{service}.run.app",
                    )
                )

        rec.traffic = new_traffic
        return self.describe_service(project, region, service)


class FakeMetricsBackend:
    def __init__(self, by_revision: dict[str, RevisionMetrics]) -> None:
        self.by_revision = by_revision
        self.query_windows: list[tuple[str, datetime, datetime]] = []

    def query_revision_metrics(
        self,
        *,
        project: str,
        region: str,
        service: str,
        revision: str,
        start_utc: datetime,
        end_utc: datetime,
    ) -> RevisionMetrics:
        self.query_windows.append((revision, start_utc, end_utc))
        if revision in self.by_revision:
            return self.by_revision[revision]
        return RevisionMetrics(
            revision=revision,
            requests=0,
            errors_5xx=0,
            latency_p50_ms=0.0,
            latency_p95_ms=0.0,
        )


class FakeProbeRunner:
    def __init__(
        self,
        *,
        summary: ProbeSummary | None = None,
        summary_sequence: list[ProbeSummary] | None = None,
        acceptance_ok: bool = True,
        raise_on_call: BaseException | None = None,
        raise_on_call_index: int | None = None,
    ) -> None:
        self.summary = summary or ProbeSummary(total=20, passed=20, failed=0, p95_ms=80.0)
        self.summary_sequence = list(summary_sequence or [])
        self.acceptance_ok = acceptance_ok
        self.raise_on_call = raise_on_call
        self.raise_on_call_index = raise_on_call_index
        self.calls: list[tuple[str, int]] = []

    def run_http_probes(
        self,
        *,
        base_url: str,
        probes: tuple[ProbeTarget, ...],
        rounds: int,
        warmup_rounds: int = 0,
    ) -> ProbeSummary:
        idx = len(self.calls)
        self.calls.append((base_url, rounds))
        if self.raise_on_call is not None and (
            self.raise_on_call_index is None or self.raise_on_call_index == idx
        ):
            raise self.raise_on_call
        if self.summary_sequence:
            return self.summary_sequence.pop(0)
        return self.summary

    def run_acceptance_command(
        self,
        *,
        command: tuple[str, ...],
        target_url: str,
    ) -> tuple[bool, str]:
        return self.acceptance_ok, "ok" if self.acceptance_ok else "acceptance failed"


def make_single_service_manifest(
    *,
    steps: tuple[int, ...] = (1, 5, 25, 50),
    thresholds: AnalysisThresholds | None = None,
    acceptance_command: tuple[str, ...] = (),
) -> RolloutManifest:
    return RolloutManifest(
        schema_version=1,
        app_name="media-orchestrator",
        project_id="demo-proj",
        region="asia-northeast3",
        default_steps=steps,
        tiers=(
            ServiceTier(
                name="gateway",
                service="media-orchestrator-gateway",
                ingress="all",
                session_affinity=True,
                probes=(ProbeTarget(path="/v1/health"), ProbeTarget(path="/readyz")),
                warmup_requests=2,
                synthetic_probe_rounds=5,
                acceptance_command=acceptance_command,
            ),
        ),
        thresholds=thresholds or AnalysisThresholds(),
        require_immutable_digest=True,
        soak_seconds=0,
        poll_interval_seconds=1,
    )
