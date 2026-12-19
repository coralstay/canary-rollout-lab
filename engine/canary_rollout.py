#!/usr/bin/env python3
# ---
# title: canary_rollout
# description: Google Cloud Run v2용 순수 Python 3 표준 라이브러리 카나리·단계적 롤아웃·자동/비상 롤백 제어 엔진
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-19'
# ---
# [왜] 0%->100% 일괄 배포의 장애 반경·저트래픽 오탐·다중 서비스 버전 엇갈림·좀비 카나리·사후 복구 지연을 단일 표준 라이브러리 Python 상태 머신으로 해결하기 위함이다.
# [동작] deploy/rollout.json 매니페스트와 Cloud Run 리비전 태그(stable·canary·prev-stable)를 단일 정본으로 삼아 start·observe·advance·rollback·status 5개 명령을 실행하고, 동일 시간창 stable 대 canary 지표(Cloud Monitoring v3)와 읽기 전용 합성 프로브를 대조 판정해 이상 시 즉시 stable=100으로 자동 롤백한다.
# [확인] python3 -m unittest discover -s tests -v 실행으로 S01~S14 전 시나리오 시뮬레이션과 상태 전이·자동/수동 롤백을 검증한다.
# [한계] Google Cloud Run v2 네이티브 트래픽 분할(1~100% 정수)을 전제로 하며, HTTP 헤더/사용자 ID 단위 코호트 라우팅은 별도 프록시 대신 앱의 서버 주도 기능 플래그와 조합한다.
"""순수 Python 3 카나리·단계적 롤아웃·자동/비상 수동 롤백 제어 엔진."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol

TAG_STABLE = "stable"
TAG_CANARY = "canary"
TAG_PREV_STABLE = "prev-stable"
TAG_DEV = "dev"
DIGEST_PATTERN = re.compile(r"@sha256:[0-9a-f]{64}$")
SAFE_GCP_IDENT = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
SAFE_ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SAFE_PROBE_METHODS = frozenset({"GET", "HEAD"})
DEFAULT_STEPS: tuple[int, ...] = (1, 5, 25, 50)
VerdictCode = Literal["PASS", "FAIL", "INCONCLUSIVE"]


@dataclass(frozen=True)
class ProbeTarget:
    path: str
    method: str = "GET"
    expected_status: int = 200
    timeout_seconds: int = 45
    headers: dict[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        method = self.method.upper()
        if method not in SAFE_PROBE_METHODS:
            raise ValueError(
                f"합성 프로브는 운영 데이터 오염 방지를 위해 읽기 전용(GET/HEAD)만 허용합니다(S13): {self.method} {self.path}"
            )
        if not self.path.startswith("/"):
            raise ValueError(f"프로브 경로는 '/'로 시작해야 합니다: {self.path}")
        if self.expected_status < 100 or self.expected_status > 599:
            raise ValueError(f"유효하지 않은 HTTP 기대 상태 코드입니다: {self.expected_status}")


@dataclass(frozen=True)
class AnalysisThresholds:
    min_canary_requests: int = 15
    min_baseline_requests: int = 10
    max_error_rate: float = 0.02
    max_error_rate_delta: float = 0.015
    hard_abort_error_rate: float = 0.25
    max_p95_ms: float = 3000.0
    max_p95_ratio_vs_baseline: float = 2.0
    min_regression_p95_ms: float = 250.0
    max_instance_crashes: int = 0
    max_synthetic_failures: int = 0
    max_canary_age_hours: float = 24.0


@dataclass(frozen=True)
class ServiceTier:
    name: str
    service: str
    ingress: Literal["all", "internal"] = "all"
    session_affinity: bool = True
    probes: tuple[ProbeTarget, ...] = ()
    warmup_requests: int = 3
    synthetic_probe_rounds: int = 5
    acceptance_command: tuple[str, ...] = ()
    extra_env_vars: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RolloutManifest:
    schema_version: int
    app_name: str
    project_id: str
    region: str
    default_steps: tuple[int, ...]
    tiers: tuple[ServiceTier, ...]
    thresholds: AnalysisThresholds
    require_immutable_digest: bool = True
    soak_seconds: int = 120
    poll_interval_seconds: int = 30


@dataclass(frozen=True)
class RevisionMetrics:
    revision: str
    requests: int
    errors_5xx: int
    latency_p50_ms: float
    latency_p95_ms: float
    instance_crashes: int = 0

    @property
    def error_rate(self) -> float:
        if self.requests <= 0:
            return 0.0
        return self.errors_5xx / self.requests


@dataclass(frozen=True)
class ProbeSummary:
    total: int
    passed: int
    failed: int
    p95_ms: float
    failures: tuple[str, ...] = ()


@dataclass(frozen=True)
class JudgeVerdict:
    verdict: VerdictCode
    should_rollback: bool
    can_advance: bool
    reasons: tuple[str, ...]
    baseline: RevisionMetrics
    canary: RevisionMetrics
    synthetic: ProbeSummary


@dataclass(frozen=True)
class TrafficAllocation:
    revision: str
    percent: int
    tag: str = ""
    url: str = ""


@dataclass(frozen=True)
class ServiceSnapshot:
    service: str
    region: str
    url: str
    latest_ready_revision: str
    traffic: tuple[TrafficAllocation, ...]
    annotations: dict[str, str] = field(default_factory=dict)

    def tag_entry(self, tag: str) -> TrafficAllocation | None:
        for item in self.traffic:
            if item.tag == tag:
                return item
        return None

    def primary_revision(self) -> str:
        tagged = self.tag_entry(TAG_STABLE)
        if tagged and tagged.revision:
            return tagged.revision
        serving = sorted(
            [item for item in self.traffic if item.percent > 0 and item.revision],
            key=lambda item: item.percent,
            reverse=True,
        )
        if serving:
            return serving[0].revision
        return self.latest_ready_revision

    def revision_percent(self, revision: str) -> int:
        return sum(item.percent for item in self.traffic if item.revision == revision)

    def canary_revision(self) -> str:
        tagged = self.tag_entry(TAG_CANARY)
        return tagged.revision if tagged else ""

    def canary_percent(self) -> int:
        rev = self.canary_revision()
        if not rev:
            return 0
        return self.revision_percent(rev)

    def prev_stable_revision(self) -> str:
        tagged = self.tag_entry(TAG_PREV_STABLE)
        return tagged.revision if tagged else ""


class CloudRunBackend(Protocol):
    def describe_service(self, project: str, region: str, service: str) -> ServiceSnapshot: ...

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
    ) -> ServiceSnapshot: ...

    def update_traffic(
        self,
        *,
        project: str,
        region: str,
        service: str,
        revisions_percent: dict[str, int],
        set_tags: dict[str, str] | None = None,
        remove_tags: tuple[str, ...] = (),
    ) -> ServiceSnapshot: ...


class MetricsBackend(Protocol):
    def query_revision_metrics(
        self,
        *,
        project: str,
        region: str,
        service: str,
        revision: str,
        start_utc: datetime,
        end_utc: datetime,
    ) -> RevisionMetrics: ...


class ProbeRunner(Protocol):
    def run_http_probes(
        self,
        *,
        base_url: str,
        probes: tuple[ProbeTarget, ...],
        rounds: int,
        warmup_rounds: int = 0,
    ) -> ProbeSummary: ...

    def run_acceptance_command(
        self,
        *,
        command: tuple[str, ...],
        target_url: str,
    ) -> tuple[bool, str]: ...


def parse_steps(raw: str | list[int] | tuple[int, ...]) -> tuple[int, ...]:
    """임의 카나리 비율 목록(예: '1,5,25,50' 또는 '10,50')을 엄격 검증해 오름차순 튜플로 반환한다."""
    values: list[int]
    if isinstance(raw, str):
        tokens = [tok.strip() for tok in raw.split(",") if tok.strip()]
        if not tokens:
            raise ValueError("canary_steps는 최소 1개 이상의 정수가 필요합니다.")
        values = [int(tok) for tok in tokens]
    else:
        values = [int(item) for item in raw]
    if not values:
        raise ValueError("canary_steps가 비어 있습니다.")
    for idx, step in enumerate(values):
        if step < 1 or step >= 100:
            raise ValueError(f"카나리 비율은 1~99 사이 정수여야 합니다: {step}")
        if idx > 0 and step <= values[idx - 1]:
            raise ValueError(f"카나리 비율은 엄격한 오름차순이어야 합니다: {values}")
    return tuple(values)


def validate_image_reference(image: str, *, require_digest: bool) -> None:
    if not image or " " in image:
        raise ValueError(f"유효하지 않은 컨테이너 이미지 참조입니다: {image!r}")
    if require_digest and not DIGEST_PATTERN.search(image):
        raise ValueError(
            f"운영 배포는 불변 다이제스트(@sha256:64자리) 이미지가 필수입니다(S14): {image}"
        )


def _extract_bracket_list(text: str, start_idx: int) -> str:
    """'[' 위치부터 중첩 대괄호(예: template[0])를 고려해 대응하는 ']'까지 내용을 추출한다."""
    depth = 0
    for idx in range(start_idx, len(text)):
        ch = text[idx]
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return text[start_idx + 1 : idx]
    return ""


def check_terraform_cloudrun_traffic_protected(tf_text: str) -> tuple[bool, list[str]]:
    """Terraform google_cloud_run_v2_service 블록마다 lifecycle.ignore_changes에 traffic이 포함되었는지 검증한다(S12)."""
    resource_re = re.compile(
        r'resource\s+"google_cloud_run_v2_service"\s+"([^"]+)"\s*\{',
        re.MULTILINE,
    )
    matches = list(resource_re.finditer(tf_text))
    missing: list[str] = []
    for idx, match in enumerate(matches):
        res_name = match.group(1)
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(tf_text)
        block = tf_text[start:end]
        ic_match = re.search(r"ignore_changes\s*=\s*\[", block)
        if not ic_match:
            missing.append(res_name)
            continue
        inner = _extract_bracket_list(block, ic_match.end() - 1)
        if not re.search(r"\btraffic\b", inner):
            missing.append(res_name)
    return len(missing) == 0, missing


def load_manifest(path: Path, *, project_override: str = "", region_override: str = "") -> RolloutManifest:
    raw = dict(json.loads(path.read_text(encoding="utf-8")))
    steps = parse_steps(raw.get("default_steps", list(DEFAULT_STEPS)))
    th_raw = dict(raw.get("thresholds", {}))
    thresholds = AnalysisThresholds(**th_raw)
    tiers: list[ServiceTier] = []
    for item in raw.get("tiers", []):
        probes = tuple(ProbeTarget(**p) for p in item.get("probes", []))
        for probe in probes:
            probe.validate()
        tiers.append(
            ServiceTier(
                name=str(item["name"]),
                service=str(item["service"]),
                ingress=item.get("ingress", "all"),
                session_affinity=bool(item.get("session_affinity", True)),
                probes=probes,
                warmup_requests=int(item.get("warmup_requests", 3)),
                synthetic_probe_rounds=int(item.get("synthetic_probe_rounds", 5)),
                acceptance_command=tuple(str(x) for x in item.get("acceptance_command", [])),
                extra_env_vars={str(k): str(v) for k, v in item.get("extra_env_vars", {}).items()},
            )
        )
    if not tiers:
        raise ValueError("rollout manifest에는 최소 1개 이상의 tiers가 정의되어야 합니다.")

    project_id = project_override or os.environ.get("GCP_PROJECT_ID", "") or str(raw.get("project_id", ""))
    region = region_override or os.environ.get("GCP_REGION", "") or str(raw.get("region", "asia-northeast3"))
    return RolloutManifest(
        schema_version=int(raw.get("schema_version", 1)),
        app_name=str(raw["app_name"]),
        project_id=project_id,
        region=region,
        default_steps=steps,
        tiers=tuple(tiers),
        thresholds=thresholds,
        require_immutable_digest=bool(raw.get("require_immutable_digest", True)),
        soak_seconds=int(raw.get("soak_seconds", 120)),
        poll_interval_seconds=int(raw.get("poll_interval_seconds", 30)),
    )


def compute_next_step(current_percent: int, steps: tuple[int, ...]) -> int:
    """현재 카나리 비율 다음 단계를 계산한다. 마지막 단계 도달 후에는 100(전면 승격)을 반환한다."""
    for step in steps:
        if step > current_percent:
            return step
    return 100


def _is_isolated_cold_start_tail(
    *,
    baseline: RevisionMetrics,
    canary: RevisionMetrics,
    synthetic: ProbeSummary,
    thresholds: AnalysisThresholds,
) -> bool:
    """스케일-투-제로 소표본·유휴 기준선 구간에서 콜드 스타트 1~2건이 p95만 오염시킨 오탐 여부를 판별한다(S03)."""
    idle_baseline = baseline.requests < thresholds.min_baseline_requests
    max_cold_start_sample_budget = 50 if idle_baseline else 20
    max_warm_p50_ms = min(500.0, thresholds.max_p95_ms * 0.25)
    max_warm_synthetic_p95_ms = thresholds.max_p95_ms * 0.5
    return (
        canary.requests < max_cold_start_sample_budget
        and canary.errors_5xx == 0
        and canary.instance_crashes == 0
        and synthetic.total > 0
        and synthetic.failed == 0
        and synthetic.p95_ms <= max_warm_synthetic_p95_ms
        and 0.0 < canary.latency_p50_ms <= max_warm_p50_ms
    )


def evaluate_canary_health(
    *,
    baseline: RevisionMetrics,
    canary: RevisionMetrics,
    synthetic: ProbeSummary,
    thresholds: AnalysisThresholds,
) -> JudgeVerdict:
    """동일 시간창 stable 대 canary 상대 지표와 읽기 전용 합성 프로브로 PASS / FAIL / INCONCLUSIVE를 판정한다."""
    fail_reasons: list[str] = []
    info_reasons: list[str] = []

    if synthetic.failed > thresholds.max_synthetic_failures:
        fail_reasons.append(
            f"합성 프로브 실패 초과: {synthetic.failed}/{synthetic.total} (허용 {thresholds.max_synthetic_failures})"
        )

    if canary.instance_crashes > thresholds.max_instance_crashes:
        fail_reasons.append(
            f"카나리 인스턴스 크래시/메모리 초과 감지: {canary.instance_crashes}건"
        )

    # 동일 합성 프로브가 Cloud Monitoring에 재집계될 때 이중 계상을 막기 위해 max 사용
    total_canary_samples = max(canary.requests, synthetic.total)
    baseline_has_power = baseline.requests >= thresholds.min_baseline_requests
    canary_has_real_power = canary.requests >= thresholds.min_canary_requests

    # 소표본 실트래픽이라도 명백한 5xx 다건 장애(예: 14/14 100% 5xx)가 합성 프로브 성공에 가려져 통과하지 못하도록 차단
    if canary.requests > 0 and not canary_has_real_power:
        err_delta = canary.error_rate - baseline.error_rate
        if canary.errors_5xx >= 3 and canary.error_rate > thresholds.hard_abort_error_rate:
            fail_reasons.append(
                f"카나리 소표본 5xx 긴급 중단: {canary.errors_5xx}/{canary.requests} "
                f"({canary.error_rate:.2%} > {thresholds.hard_abort_error_rate:.2%})"
            )
        elif (
            canary.errors_5xx >= 2
            and canary.error_rate > thresholds.max_error_rate
            and (not baseline_has_power or err_delta > thresholds.max_error_rate_delta)
        ):
            fail_reasons.append(
                f"카나리 소표본 5xx 오류율 초과: {canary.errors_5xx}/{canary.requests} "
                f"({canary.error_rate:.2%} > {thresholds.max_error_rate:.2%})"
            )

    if canary_has_real_power:
        err_delta = canary.error_rate - baseline.error_rate
        if canary.error_rate > thresholds.hard_abort_error_rate:
            fail_reasons.append(
                f"카나리 5xx 오류율 긴급 상한 초과: {canary.error_rate:.2%} > {thresholds.hard_abort_error_rate:.2%}"
            )
        elif baseline_has_power:
            if err_delta > thresholds.max_error_rate_delta:
                fail_reasons.append(
                    f"베이스라인 대비 5xx 오류율 악화: canary {canary.error_rate:.2%} vs stable {baseline.error_rate:.2%} "
                    f"(차이 +{err_delta:.2%} > +{thresholds.max_error_rate_delta:.2%})"
                )
            elif canary.error_rate > thresholds.max_error_rate:
                info_reasons.append(
                    f"외부 요인 동반 상승 감지(stable {baseline.error_rate:.2%}, canary {canary.error_rate:.2%}) — 오탐 롤백 억제(S02)"
                )
        elif canary.error_rate > thresholds.max_error_rate:
            fail_reasons.append(
                f"카나리 5xx 오류율 상한 초과: {canary.error_rate:.2%} > {thresholds.max_error_rate:.2%}"
            )

        isolated_cold_start = _is_isolated_cold_start_tail(
            baseline=baseline,
            canary=canary,
            synthetic=synthetic,
            thresholds=thresholds,
        )
        if baseline_has_power and baseline.latency_p95_ms > 0:
            ratio = canary.latency_p95_ms / baseline.latency_p95_ms
            if ratio > thresholds.max_p95_ratio_vs_baseline and canary.latency_p95_ms >= thresholds.min_regression_p95_ms:
                if isolated_cold_start:
                    info_reasons.append(
                        f"스케일-투-제로 콜드 스타트 꼬리 지연 제외(S03: 표본 {canary.requests}건, "
                        f"p50 {canary.latency_p50_ms:.0f}ms, 합성 p95 {synthetic.p95_ms:.0f}ms, 5xx 0)"
                    )
                else:
                    fail_reasons.append(
                        f"베이스라인 대비 p95 지연 악화: canary {canary.latency_p95_ms:.0f}ms vs stable {baseline.latency_p95_ms:.0f}ms "
                        f"({ratio:.2f}x > {thresholds.max_p95_ratio_vs_baseline:.2f}x)"
                    )
            elif canary.latency_p95_ms > thresholds.max_p95_ms and baseline.latency_p95_ms <= thresholds.max_p95_ms:
                if isolated_cold_start:
                    info_reasons.append(
                        f"스케일-투-제로 콜드 스타트 꼬리 지연 제외(S03: 표본 {canary.requests}건, "
                        f"p50 {canary.latency_p50_ms:.0f}ms, 합성 p95 {synthetic.p95_ms:.0f}ms, 5xx 0)"
                    )
                else:
                    fail_reasons.append(
                        f"카나리 p95 지연 절대 상한 초과: {canary.latency_p95_ms:.0f}ms > {thresholds.max_p95_ms:.0f}ms"
                    )
        elif canary.latency_p95_ms > thresholds.max_p95_ms:
            if isolated_cold_start:
                info_reasons.append(
                    f"스케일-투-제로 콜드 스타트 꼬리 지연 제외(S03: 표본 {canary.requests}건, "
                    f"p50 {canary.latency_p50_ms:.0f}ms, 합성 p95 {synthetic.p95_ms:.0f}ms, 5xx 0)"
                )
            else:
                fail_reasons.append(
                    f"카나리 p95 지연 절대 상한 초과: {canary.latency_p95_ms:.0f}ms > {thresholds.max_p95_ms:.0f}ms"
                )

    if synthetic.total > 0 and synthetic.p95_ms > thresholds.max_p95_ms:
        fail_reasons.append(
            f"합성 프로브 p95 지연 상한 초과: {synthetic.p95_ms:.0f}ms > {thresholds.max_p95_ms:.0f}ms"
        )

    if fail_reasons:
        return JudgeVerdict(
            verdict="FAIL",
            should_rollback=True,
            can_advance=False,
            reasons=tuple(fail_reasons),
            baseline=baseline,
            canary=canary,
            synthetic=synthetic,
        )

    if total_canary_samples < thresholds.min_canary_requests:
        return JudgeVerdict(
            verdict="INCONCLUSIVE",
            should_rollback=False,
            can_advance=False,
            reasons=(
                f"최소 표본 부족({total_canary_samples} < {thresholds.min_canary_requests}) — 맹목 승격 차단(S01)",
            ),
            baseline=baseline,
            canary=canary,
            synthetic=synthetic,
        )

    reasons = tuple(info_reasons) if info_reasons else (
        f"정상 통과(표본 {total_canary_samples}건, canary 5xx {canary.error_rate:.2%}, p95 {canary.latency_p95_ms:.0f}ms)",
    )
    return JudgeVerdict(
        verdict="PASS",
        should_rollback=False,
        can_advance=True,
        reasons=reasons,
        baseline=baseline,
        canary=canary,
        synthetic=synthetic,
    )


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return sorted_values[low]
    weight = rank - low
    return sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight


class DefaultProbeRunner:
    """urllib 기반 읽기 전용 합성 프로브 및 선택적 검수 스크립트 실행기."""

    def run_http_probes(
        self,
        *,
        base_url: str,
        probes: tuple[ProbeTarget, ...],
        rounds: int,
        warmup_rounds: int = 0,
    ) -> ProbeSummary:
        if not probes or rounds <= 0 or not base_url:
            return ProbeSummary(total=0, passed=0, failed=0, p95_ms=0.0)
        latencies: list[float] = []
        failures: list[str] = []
        passed = 0
        total = 0
        base = base_url.rstrip("/")
        for _ in range(max(0, warmup_rounds)):
            for probe in probes:
                probe.validate()
                url = f"{base}{probe.path}"
                if not url.startswith(("https://", "http://")):
                    continue
                req = urllib.request.Request(url, method=probe.method.upper(), headers=probe.headers)  # noqa: S310
                try:
                    with urllib.request.urlopen(req, timeout=probe.timeout_seconds):  # noqa: S310
                        pass
                except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
                    pass
        for _ in range(rounds):
            for probe in probes:
                probe.validate()
                total += 1
                url = f"{base}{probe.path}"
                if not url.startswith(("https://", "http://")):
                    failures.append(f"허용되지 않은 URL 스킴: {url}")
                    continue
                req = urllib.request.Request(url, method=probe.method.upper(), headers=probe.headers)  # noqa: S310
                started = time.monotonic()
                try:
                    with urllib.request.urlopen(req, timeout=probe.timeout_seconds) as resp:  # noqa: S310
                        status = int(resp.status)
                    elapsed_ms = (time.monotonic() - started) * 1000.0
                    latencies.append(elapsed_ms)
                    if status == probe.expected_status:
                        passed += 1
                    else:
                        failures.append(f"{probe.path}: HTTP {status} != {probe.expected_status}")
                except urllib.error.HTTPError as exc:
                    elapsed_ms = (time.monotonic() - started) * 1000.0
                    latencies.append(elapsed_ms)
                    if int(exc.code) == probe.expected_status:
                        passed += 1
                    else:
                        failures.append(f"{probe.path}: HTTP {exc.code} != {probe.expected_status}")
                except (urllib.error.URLError, TimeoutError, OSError) as exc:
                    latencies.append((time.monotonic() - started) * 1000.0)
                    failures.append(f"{probe.path}: {type(exc).__name__}: {str(exc)[:100]}")
        latencies.sort()
        return ProbeSummary(
            total=total,
            passed=passed,
            failed=total - passed,
            p95_ms=round(_percentile(latencies, 95.0), 2),
            failures=tuple(failures[:10]),
        )

    def run_acceptance_command(
        self,
        *,
        command: tuple[str, ...],
        target_url: str,
    ) -> tuple[bool, str]:
        if not command:
            return True, "no acceptance command configured"
        rendered = [arg.replace("{url}", target_url) for arg in command]
        proc = subprocess.run(  # noqa: S603
            rendered,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=180,
            check=False,
        )
        detail = (proc.stdout or proc.stderr or "").strip()[-400:]
        return proc.returncode == 0, detail


class GcloudRunBackend:
    """gcloud run 명령을 비대화형(--quiet, DEVNULL)으로 감싼 Cloud Run v2 백엔드."""

    def _run_gcloud(self, args: list[str], *, timeout: int = 180) -> str:
        gcloud_bin = shutil.which("gcloud") or "gcloud"
        proc = subprocess.run(  # noqa: S603
            [gcloud_bin, *args],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"gcloud 실행 실패 ({' '.join(args[:5])}): {proc.stderr.strip()[:300]}")
        return proc.stdout

    @staticmethod
    def _parse_snapshot(raw: dict[str, Any], service: str, region: str) -> ServiceSnapshot:
        status = raw.get("status", {}) or {}
        metadata = raw.get("metadata", {}) or {}
        traffic_items: list[TrafficAllocation] = []
        for entry in status.get("traffic", []) or []:
            traffic_items.append(
                TrafficAllocation(
                    revision=str(entry.get("revisionName") or ""),
                    percent=int(entry.get("percent") or 0),
                    tag=str(entry.get("tag") or ""),
                    url=str(entry.get("url") or ""),
                )
            )
        return ServiceSnapshot(
            service=service,
            region=region,
            url=str(status.get("url") or ""),
            latest_ready_revision=str(status.get("latestReadyRevisionName") or ""),
            traffic=tuple(traffic_items),
            annotations={str(k): str(v) for k, v in (metadata.get("annotations") or {}).items()},
        )

    def describe_service(self, project: str, region: str, service: str) -> ServiceSnapshot:
        out = self._run_gcloud(
            [
                "run",
                "services",
                "describe",
                service,
                f"--project={project}",
                f"--region={region}",
                "--format=json",
                "--quiet",
            ]
        )
        return self._parse_snapshot(json.loads(out), service, region)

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
        snap = self.describe_service(project, region, service)
        if snap.tag_entry(tag) is not None:
            self._run_gcloud(
                [
                    "run",
                    "services",
                    "update-traffic",
                    service,
                    f"--project={project}",
                    f"--region={region}",
                    f"--remove-tags={tag}",
                    "--quiet",
                ]
            )
        cmd = [
            "run",
            "deploy",
            service,
            f"--project={project}",
            f"--region={region}",
            f"--image={image}",
            "--platform=managed",
            "--no-traffic",
            f"--tag={tag}",
            "--quiet",
        ]
        if session_affinity:
            cmd.append("--session-affinity")
        if env_vars:
            for k, v in env_vars.items():
                if not SAFE_ENV_KEY.match(k):
                    raise ValueError(f"허용되지 않는 환경 변수 키 형식입니다: {k}")
                if "|" in v or "\n" in v or "\r" in v:
                    raise ValueError(f"환경 변수 값에 구분자(|) 또는 개행 문자를 포함할 수 없습니다: {k}")
            pairs = "|".join(f"{k}={v}" for k, v in env_vars.items())
            cmd.append(f"--update-env-vars=^|^{pairs}")
        self._run_gcloud(cmd, timeout=300)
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
            raise ValueError(f"트래픽 비율 합계는 100이어야 합니다: {revisions_percent}")
        rev_spec = ",".join(f"{rev}={pct}" for rev, pct in revisions_percent.items())
        cmd = [
            "run",
            "services",
            "update-traffic",
            service,
            f"--project={project}",
            f"--region={region}",
            f"--to-revisions={rev_spec}",
            "--quiet",
        ]
        effective_remove: tuple[str, ...] = ()
        if remove_tags:
            snap = self.describe_service(project, region, service)
            effective_remove = tuple(tag for tag in remove_tags if snap.tag_entry(tag) is not None)
        if effective_remove:
            cmd.append(f"--remove-tags={','.join(effective_remove)}")
        if set_tags:
            tag_spec = ",".join(f"{tag}={rev}" for tag, rev in set_tags.items())
            cmd.append(f"--update-tags={tag_spec}")
        self._run_gcloud(cmd)
        return self.describe_service(project, region, service)


class CloudMonitoringBackend:
    """Google Cloud Monitoring v3 REST API로 Cloud Run 리비전별 요청 수·5xx·지연 백분위수를 실측 조회한다."""

    def __init__(self, access_token: str = "") -> None:
        self._access_token = access_token

    def _token(self) -> str:
        if self._access_token:
            return self._access_token
        env_tok = os.environ.get("GCP_ACCESS_TOKEN", "").strip()
        if env_tok:
            return env_tok
        gcloud_bin = shutil.which("gcloud") or "gcloud"
        proc = subprocess.run(  # noqa: S603
            [gcloud_bin, "auth", "print-access-token"],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=20,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            raise RuntimeError("Cloud Monitoring 조회용 액세스 토큰을 확보하지 못했습니다.")
        return proc.stdout.strip()

    def _list_timeseries(
        self,
        *,
        project: str,
        metric_filter: str,
        start_utc: datetime,
        end_utc: datetime,
        aligner: str,
    ) -> list[dict[str, Any]]:
        window_sec = max(60, int((end_utc - start_utc).total_seconds()))
        params = urllib.parse.urlencode(
            {
                "filter": metric_filter,
                "interval.startTime": start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "interval.endTime": end_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "aggregation.alignmentPeriod": f"{window_sec}s",
                "aggregation.perSeriesAligner": aligner,
            }
        )
        url = f"https://monitoring.googleapis.com/v3/projects/{project}/timeSeries?{params}"
        req = urllib.request.Request(  # noqa: S310
            url,
            headers={"Authorization": f"Bearer {self._token()}"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="ignore")[:200]
            raise RuntimeError(f"Cloud Monitoring 조회 실패 (HTTP {exc.code}): {body}") from exc
        return list(payload.get("timeSeries") or [])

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
        for label, value in (("project", project), ("region", region), ("service", service), ("revision", revision)):
            if not SAFE_GCP_IDENT.match(value):
                raise ValueError(f"유효하지 않은 GCP 식별자({label}): {value}")
        base_filter = (
            f'resource.type="cloud_run_revision" '
            f'AND resource.labels.location="{region}" '
            f'AND resource.labels.service_name="{service}" '
            f'AND resource.labels.revision_name="{revision}"'
        )
        count_series = self._list_timeseries(
            project=project,
            metric_filter=f'metric.type="run.googleapis.com/request_count" AND {base_filter}',
            start_utc=start_utc,
            end_utc=end_utc,
            aligner="ALIGN_SUM",
        )
        total_req = 0
        errors_5xx = 0
        for series in count_series:
            code_class = str((series.get("metric", {}).get("labels") or {}).get("response_code_class") or "")
            val = sum(int((pt.get("value") or {}).get("int64Value") or 0) for pt in series.get("points") or [])
            total_req += val
            if code_class == "5xx":
                errors_5xx += val

        def _query_latency(aligner: str) -> float:
            series_list = self._list_timeseries(
                project=project,
                metric_filter=f'metric.type="run.googleapis.com/request_latencies" AND {base_filter}',
                start_utc=start_utc,
                end_utc=end_utc,
                aligner=aligner,
            )
            values = [
                float((pt.get("value") or {}).get("doubleValue") or 0.0)
                for s in series_list
                for pt in (s.get("points") or [])
            ]
            return round(max(values), 2) if values else 0.0

        p50 = _query_latency("ALIGN_PERCENTILE_50")
        p95 = _query_latency("ALIGN_PERCENTILE_95")
        return RevisionMetrics(
            revision=revision,
            requests=total_req,
            errors_5xx=errors_5xx,
            latency_p50_ms=p50,
            latency_p95_ms=p95,
            instance_crashes=0,
        )


class RolloutController:
    """카나리·단계적 롤아웃·자동 감시·비상 수동 롤백 상태 머신 제어기."""

    def __init__(
        self,
        *,
        manifest: RolloutManifest,
        run_backend: CloudRunBackend,
        metrics_backend: MetricsBackend,
        probe_runner: ProbeRunner | None = None,
        clock: Callable[[], datetime] | None = None,
        sleeper: Callable[[float], None] | None = None,
    ) -> None:
        self.manifest = manifest
        self.run = run_backend
        self.metrics = metrics_backend
        self.probes = probe_runner or DefaultProbeRunner()
        self.clock = clock or (lambda: datetime.now(UTC))
        self.sleep = sleeper or time.sleep

    def _find_tier(self, tier_name: str) -> ServiceTier:
        if not tier_name:
            return self.manifest.tiers[0]
        for tier in self.manifest.tiers:
            if tier.name == tier_name or tier.service == tier_name:
                return tier
        available = ", ".join(t.name for t in self.manifest.tiers)
        raise ValueError(f"알 수 없는 tier입니다: {tier_name} (가능 목록: {available})")

    def _verify_prior_tiers_clean(self, target_tier: ServiceTier) -> None:
        """다중 서비스 계층 순서 강제(S07): 앞선 백엔드 계층에 미완료 카나리가 남아 있으면 상위 계층 시작을 차단한다."""
        for tier in self.manifest.tiers:
            if tier.name == target_tier.name:
                break
            snap = self.run.describe_service(self.manifest.project_id, self.manifest.region, tier.service)
            if snap.canary_percent() > 0:
                raise RuntimeError(
                    f"계층 순차 롤아웃 위반(S07): 선행 계층 '{tier.name}'({tier.service})의 카나리({snap.canary_percent()}%)가 "
                    f"아직 100% 승격되지 않았습니다. 먼저 '{tier.name}'을 완료하세요."
                )

    def _ensure_stable_tag(self, snap: ServiceSnapshot) -> str:
        stable_rev = snap.primary_revision()
        if not stable_rev:
            raise RuntimeError(f"서비스 {snap.service}에서 stable 기준 리비전을 찾지 못했습니다.")
        existing_stable = snap.tag_entry(TAG_STABLE)
        if existing_stable is None or existing_stable.revision != stable_rev:
            self.run.update_traffic(
                project=self.manifest.project_id,
                region=self.manifest.region,
                service=snap.service,
                revisions_percent={stable_rev: 100},
                set_tags={TAG_STABLE: stable_rev},
            )
        return stable_rev

    def _abort_to_stable(self, service: str, stable_rev: str) -> ServiceSnapshot:
        return self.run.update_traffic(
            project=self.manifest.project_id,
            region=self.manifest.region,
            service=service,
            revisions_percent={stable_rev: 100},
            set_tags={TAG_STABLE: stable_rev},
            remove_tags=(TAG_CANARY,),
        )

    def _observe_window(
        self,
        *,
        tier: ServiceTier,
        stable_rev: str,
        canary_rev: str,
        canary_url: str,
        soak_seconds: int,
        poll_interval_seconds: int,
    ) -> JudgeVerdict:
        window_start = self.clock()
        polls = max(1, math.ceil(soak_seconds / max(1, poll_interval_seconds))) if soak_seconds > 0 else 1
        last_verdict: JudgeVerdict | None = None
        for idx in range(polls):
            if soak_seconds > 0 and idx > 0:
                self.sleep(poll_interval_seconds)
            probe_summary = self.probes.run_http_probes(
                base_url=canary_url,
                probes=tier.probes,
                rounds=tier.synthetic_probe_rounds,
                warmup_rounds=1 if (canary_url and tier.warmup_requests > 0) else 0,
            )
            now = self.clock()
            query_end = now if now > window_start else window_start + timedelta(seconds=60)
            baseline_metrics = self.metrics.query_revision_metrics(
                project=self.manifest.project_id,
                region=self.manifest.region,
                service=tier.service,
                revision=stable_rev,
                start_utc=window_start,
                end_utc=query_end,
            )
            canary_metrics = self.metrics.query_revision_metrics(
                project=self.manifest.project_id,
                region=self.manifest.region,
                service=tier.service,
                revision=canary_rev,
                start_utc=window_start,
                end_utc=query_end,
            )
            verdict = evaluate_canary_health(
                baseline=baseline_metrics,
                canary=canary_metrics,
                synthetic=probe_summary,
                thresholds=self.manifest.thresholds,
            )
            last_verdict = verdict
            if verdict.should_rollback:
                return verdict
        if last_verdict is None:
            raise RuntimeError("관찰 창 판정 결과가 비어 있습니다.")
        return last_verdict

    def start(
        self,
        *,
        image: str,
        tier_name: str = "",
        steps: tuple[int, ...] | None = None,
        soak_seconds: int | None = None,
        poll_interval_seconds: int | None = None,
        extra_env_vars: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """0% 검수·워밍업 후 첫 카나리 단계(예: 1%)를 개방하고 즉시 집중 관찰한다."""
        active_steps = steps or self.manifest.default_steps
        tier = self._find_tier(tier_name)
        validate_image_reference(image, require_digest=self.manifest.require_immutable_digest)
        self._verify_prior_tiers_clean(tier)

        snap = self.run.describe_service(self.manifest.project_id, self.manifest.region, tier.service)
        if snap.canary_percent() > 0:
            raise RuntimeError(
                f"중복 카나리 차단(S10): {tier.service}에 이미 카나리({snap.canary_revision()} {snap.canary_percent()}%)가 "
                "활성화되어 있습니다. advance 또는 rollback을 먼저 수행하세요."
            )

        stable_rev = self._ensure_stable_tag(snap)
        merged_env = {**tier.extra_env_vars, **(extra_env_vars or {})}
        deployed = self.run.deploy_tagged_revision(
            project=self.manifest.project_id,
            region=self.manifest.region,
            service=tier.service,
            image=image,
            tag=TAG_CANARY,
            session_affinity=tier.session_affinity,
            env_vars=merged_env,
        )
        canary_entry = deployed.tag_entry(TAG_CANARY)
        if canary_entry is None or not canary_entry.revision:
            self._abort_to_stable(tier.service, stable_rev)
            raise RuntimeError(f"카나리 리비전 태그({TAG_CANARY}) 생성 확인 실패 — stable 100% 유지")

        canary_rev = canary_entry.revision
        if canary_rev == stable_rev:
            raise RuntimeError(
                f"카나리 리비전({canary_rev})이 기존 stable 리비전과 동일합니다 — 신규 리비전 생성 여부를 확인하세요."
            )
        canary_url = canary_entry.url or deployed.url

        # 0% 워밍업 및 사전 검수 (S03: 콜드 스타트 지연을 관찰 창에서 분리)
        if tier.probes and tier.ingress == "all":
            warmup = self.probes.run_http_probes(
                base_url=canary_url,
                probes=tier.probes,
                rounds=tier.warmup_requests,
            )
            if warmup.failed > 0:
                self._abort_to_stable(tier.service, stable_rev)
                return {
                    "action": "start",
                    "status": "ABORTED_PRE_TRAFFIC",
                    "tier": tier.name,
                    "service": tier.service,
                    "stable_revision": stable_rev,
                    "canary_revision": canary_rev,
                    "rolled_back": True,
                    "reason": f"0% 워밍업·사전 프로브 실패(S03): {warmup.failures}",
                }

        if tier.acceptance_command:
            acc_ok, acc_out = self.probes.run_acceptance_command(
                command=tier.acceptance_command,
                target_url=canary_url,
            )
            if not acc_ok:
                self._abort_to_stable(tier.service, stable_rev)
                return {
                    "action": "start",
                    "status": "ABORTED_ACCEPTANCE",
                    "tier": tier.name,
                    "service": tier.service,
                    "stable_revision": stable_rev,
                    "canary_revision": canary_rev,
                    "rolled_back": True,
                    "reason": f"0% 사전 검수 실패: {acc_out}",
                }

        first_pct = active_steps[0]
        try:
            self.run.update_traffic(
                project=self.manifest.project_id,
                region=self.manifest.region,
                service=tier.service,
                revisions_percent={stable_rev: 100 - first_pct, canary_rev: first_pct},
                set_tags={TAG_STABLE: stable_rev, TAG_CANARY: canary_rev},
            )
            verdict = self._observe_window(
                tier=tier,
                stable_rev=stable_rev,
                canary_rev=canary_rev,
                canary_url=canary_url if tier.ingress == "all" else "",
                soak_seconds=self.manifest.soak_seconds if soak_seconds is None else soak_seconds,
                poll_interval_seconds=(
                    self.manifest.poll_interval_seconds if poll_interval_seconds is None else poll_interval_seconds
                ),
            )
        except BaseException:
            # S11: 실행 중 중단·예외 발생 시 반쪽 카나리 방치 방지 자동 복구
            self._abort_to_stable(tier.service, stable_rev)
            raise

        if verdict.should_rollback:
            self._abort_to_stable(tier.service, stable_rev)
            return {
                "action": "start",
                "status": "AUTO_ROLLED_BACK",
                "tier": tier.name,
                "service": tier.service,
                "stable_revision": stable_rev,
                "canary_revision": canary_rev,
                "target_percent": first_pct,
                "rolled_back": True,
                "verdict": asdict(verdict),
            }

        return {
            "action": "start",
            "status": "CANARY_ACTIVE",
            "tier": tier.name,
            "service": tier.service,
            "stable_revision": stable_rev,
            "canary_revision": canary_rev,
            "canary_url": canary_url,
            "current_percent": first_pct,
            "steps": list(active_steps),
            "next_step": compute_next_step(first_pct, active_steps),
            "rolled_back": False,
            "verdict": asdict(verdict),
        }

    def observe(
        self,
        *,
        tier_name: str = "",
        lookback_minutes: int = 15,
        auto_rollback: bool = True,
        canary_age_hours: float | None = None,
        rollback_on_stale: bool = False,
    ) -> dict[str, Any]:
        """활성 카나리 상태를 관찰(워치독)하고 이상 감지 시 즉시 stable=100으로 자동 롤백한다."""
        tiers = (self._find_tier(tier_name),) if tier_name else self.manifest.tiers
        results: list[dict[str, Any]] = []
        any_failed = False

        for tier in tiers:
            snap = self.run.describe_service(self.manifest.project_id, self.manifest.region, tier.service)
            canary_pct = snap.canary_percent()
            if canary_pct == 0:
                results.append(
                    {
                        "tier": tier.name,
                        "service": tier.service,
                        "status": "NO_ACTIVE_CANARY",
                        "rolled_back": False,
                    }
                )
                continue

            stable_rev = snap.primary_revision()
            canary_entry = snap.tag_entry(TAG_CANARY)
            if canary_entry is None:
                raise RuntimeError(f"{tier.service}에서 canary 태그 엔트리를 찾지 못했습니다.")
            canary_rev = canary_entry.revision
            canary_url = canary_entry.url if tier.ingress == "all" else ""

            if (
                canary_age_hours is not None
                and canary_age_hours > self.manifest.thresholds.max_canary_age_hours
            ):
                if rollback_on_stale:
                    self._abort_to_stable(tier.service, stable_rev)
                    any_failed = True
                    results.append(
                        {
                            "tier": tier.name,
                            "service": tier.service,
                            "status": "STALE_CANARY_ROLLED_BACK",
                            "canary_age_hours": canary_age_hours,
                            "rolled_back": True,
                        }
                    )
                    continue
                results.append(
                    {
                        "tier": tier.name,
                        "service": tier.service,
                        "status": "STALE_CANARY_WARNING",
                        "canary_age_hours": canary_age_hours,
                        "rolled_back": False,
                    }
                )
                continue

            now = self.clock()
            start_utc = now - timedelta(minutes=max(1, lookback_minutes))
            probe_summary = self.probes.run_http_probes(
                base_url=canary_url,
                probes=tier.probes,
                rounds=tier.synthetic_probe_rounds,
                warmup_rounds=1 if (canary_url and tier.warmup_requests > 0) else 0,
            )
            baseline_metrics = self.metrics.query_revision_metrics(
                project=self.manifest.project_id,
                region=self.manifest.region,
                service=tier.service,
                revision=stable_rev,
                start_utc=start_utc,
                end_utc=now,
            )
            canary_metrics = self.metrics.query_revision_metrics(
                project=self.manifest.project_id,
                region=self.manifest.region,
                service=tier.service,
                revision=canary_rev,
                start_utc=start_utc,
                end_utc=now,
            )
            verdict = evaluate_canary_health(
                baseline=baseline_metrics,
                canary=canary_metrics,
                synthetic=probe_summary,
                thresholds=self.manifest.thresholds,
            )
            rolled_back = False
            status = f"OBSERVED_{verdict.verdict}"
            if verdict.should_rollback:
                any_failed = True
                if auto_rollback:
                    self._abort_to_stable(tier.service, stable_rev)
                    rolled_back = True
                    status = "AUTO_ROLLED_BACK"

            results.append(
                {
                    "tier": tier.name,
                    "service": tier.service,
                    "stable_revision": stable_rev,
                    "canary_revision": canary_rev,
                    "canary_percent": canary_pct,
                    "status": status,
                    "rolled_back": rolled_back,
                    "verdict": asdict(verdict),
                }
            )

        return {"action": "observe", "passed": not any_failed, "results": results}

    def advance(
        self,
        *,
        tier_name: str = "",
        steps: tuple[int, ...] | None = None,
        force_promote: bool = False,
        soak_seconds: int | None = None,
        poll_interval_seconds: int | None = None,
        lookback_minutes: int = 10,
    ) -> dict[str, Any]:
        """사람 승인 후 현재 카나리를 재검증하고 다음 단계(1->5->25->50->100%)로 1단계 전진한다."""
        active_steps = steps or self.manifest.default_steps
        tier = self._find_tier(tier_name)
        snap = self.run.describe_service(self.manifest.project_id, self.manifest.region, tier.service)
        current_pct = snap.canary_percent()
        if current_pct <= 0:
            raise RuntimeError(f"{tier.service}에 활성 카나리가 없어 advance를 실행할 수 없습니다.")

        stable_rev = snap.primary_revision()
        canary_entry = snap.tag_entry(TAG_CANARY)
        if canary_entry is None:
            raise RuntimeError(f"{tier.service}에서 canary 태그 엔트리를 찾지 못했습니다.")
        canary_rev = canary_entry.revision
        canary_url = canary_entry.url if tier.ingress == "all" else ""

        # 전진 직전 현재 단계 건전성 재검증 (S01: 표본 부족 INCONCLUSIVE면 승격 차단)
        pre_check = self.observe(
            tier_name=tier.name,
            lookback_minutes=lookback_minutes,
            auto_rollback=True,
        )
        tier_res = pre_check["results"][0]
        if tier_res["rolled_back"]:
            return {
                "action": "advance",
                "status": "AUTO_ROLLED_BACK_PRE_ADVANCE",
                "tier": tier.name,
                "service": tier.service,
                "rolled_back": True,
                "verdict": tier_res["verdict"],
            }
        if not tier_res["verdict"]["can_advance"]:
            return {
                "action": "advance",
                "status": "BLOCKED_INCONCLUSIVE",
                "tier": tier.name,
                "service": tier.service,
                "current_percent": current_pct,
                "rolled_back": False,
                "verdict": tier_res["verdict"],
            }

        target_pct = 100 if force_promote else compute_next_step(current_pct, active_steps)
        if target_pct < 100:
            try:
                self.run.update_traffic(
                    project=self.manifest.project_id,
                    region=self.manifest.region,
                    service=tier.service,
                    revisions_percent={stable_rev: 100 - target_pct, canary_rev: target_pct},
                    set_tags={TAG_STABLE: stable_rev, TAG_CANARY: canary_rev},
                )
                verdict = self._observe_window(
                    tier=tier,
                    stable_rev=stable_rev,
                    canary_rev=canary_rev,
                    canary_url=canary_url,
                    soak_seconds=self.manifest.soak_seconds if soak_seconds is None else soak_seconds,
                    poll_interval_seconds=(
                        self.manifest.poll_interval_seconds
                        if poll_interval_seconds is None
                        else poll_interval_seconds
                    ),
                )
            except BaseException:
                self._abort_to_stable(tier.service, stable_rev)
                raise

            if verdict.should_rollback:
                self._abort_to_stable(tier.service, stable_rev)
                return {
                    "action": "advance",
                    "status": "AUTO_ROLLED_BACK",
                    "tier": tier.name,
                    "service": tier.service,
                    "target_percent": target_pct,
                    "rolled_back": True,
                    "verdict": asdict(verdict),
                }
            return {
                "action": "advance",
                "status": "CANARY_ADVANCED",
                "tier": tier.name,
                "service": tier.service,
                "stable_revision": stable_rev,
                "canary_revision": canary_rev,
                "current_percent": target_pct,
                "next_step": compute_next_step(target_pct, active_steps),
                "rolled_back": False,
                "verdict": asdict(verdict),
            }

        # 100% 전면 승격: prev-stable 태그 보존 + stable 태그 원자 교체 + 사후 검증 실패 시 자동 복구 (S14)
        original_prev_stable = snap.prev_stable_revision()
        self.run.update_traffic(
            project=self.manifest.project_id,
            region=self.manifest.region,
            service=tier.service,
            revisions_percent={canary_rev: 100},
            set_tags={TAG_STABLE: canary_rev, TAG_PREV_STABLE: stable_rev},
            remove_tags=(TAG_CANARY,),
        )
        if tier.probes and tier.ingress == "all":
            post_probe = self.probes.run_http_probes(
                base_url=snap.url,
                probes=tier.probes,
                rounds=tier.warmup_requests,
            )
            if post_probe.failed > 0:
                restore_tags = {TAG_STABLE: stable_rev}
                restore_remove = [TAG_CANARY]
                if original_prev_stable and original_prev_stable != stable_rev:
                    restore_tags[TAG_PREV_STABLE] = original_prev_stable
                else:
                    restore_remove.append(TAG_PREV_STABLE)
                self.run.update_traffic(
                    project=self.manifest.project_id,
                    region=self.manifest.region,
                    service=tier.service,
                    revisions_percent={stable_rev: 100},
                    set_tags=restore_tags,
                    remove_tags=tuple(restore_remove),
                )
                return {
                    "action": "advance",
                    "status": "POST_PROMOTE_ROLLED_BACK",
                    "tier": tier.name,
                    "service": tier.service,
                    "restored_revision": stable_rev,
                    "failed_revision": canary_rev,
                    "rolled_back": True,
                    "post_probe": asdict(post_probe),
                }

        return {
            "action": "advance",
            "status": "PROMOTED_100",
            "tier": tier.name,
            "service": tier.service,
            "stable_revision": canary_rev,
            "prev_stable_revision": stable_rev,
            "current_percent": 100,
            "rolled_back": False,
        }

    def rollback(
        self,
        *,
        tier_name: str = "",
        target_revision: str = "",
        strict_prev_stable: bool = False,
        abort_canary_only: bool = False,
    ) -> dict[str, Any]:
        """카나리 중단(stable=100) 또는 100% 승격 후 비상 수동 롤백(prev-stable=100)을 10~20초 내 실행한다(S14)."""
        tier = self._find_tier(tier_name)
        snap = self.run.describe_service(self.manifest.project_id, self.manifest.region, tier.service)
        current_stable = snap.primary_revision()

        if snap.canary_percent() > 0:
            aborted_canary = snap.canary_revision()
            self._abort_to_stable(tier.service, current_stable)
            return {
                "action": "rollback",
                "mode": "CANARY_ABORT",
                "tier": tier.name,
                "service": tier.service,
                "restored_revision": current_stable,
                "aborted_canary_revision": aborted_canary,
                "rolled_back": True,
            }

        if abort_canary_only:
            return {
                "action": "rollback",
                "mode": "NOOP_NO_ACTIVE_CANARY",
                "tier": tier.name,
                "service": tier.service,
                "restored_revision": current_stable,
                "rolled_back": False,
            }

        prev_stable = snap.prev_stable_revision()
        if strict_prev_stable and target_revision and target_revision != prev_stable:
            raise RuntimeError(
                f"비승인 비상 롤백(--strict-prev-stable)은 prev-stable({prev_stable or '없음'})만 허용합니다: "
                f"요청 대상 '{target_revision}' 차단"
            )
        restore_rev = target_revision or prev_stable
        if not restore_rev:
            raise RuntimeError(
                f"{tier.service}에 활성 카나리도 없고 prev-stable 태그도 없어 자동 대상을 찾지 못했습니다. "
                "--target-revision으로 직전 정상 리비전을 명시하세요."
            )
        # dev 또는 canary 프리뷰 태그가 붙은 미승인 리비전을 롤백 경로로 운영 승격하는 우회 차단
        for forbidden_tag in (TAG_DEV, TAG_CANARY):
            tagged = snap.tag_entry(forbidden_tag)
            if tagged is not None and tagged.revision == restore_rev and restore_rev != prev_stable:
                raise RuntimeError(
                    f"'{forbidden_tag}' 태그 리비전({restore_rev})은 롤백 대상이 될 수 없습니다 — 승인 게이트 우회 차단"
                )
        if restore_rev == current_stable:
            return {
                "action": "rollback",
                "mode": "NOOP_ALREADY_TARGET",
                "tier": tier.name,
                "service": tier.service,
                "restored_revision": restore_rev,
                "rolled_back": False,
            }

        self.run.update_traffic(
            project=self.manifest.project_id,
            region=self.manifest.region,
            service=tier.service,
            revisions_percent={restore_rev: 100},
            set_tags={TAG_STABLE: restore_rev, TAG_PREV_STABLE: current_stable},
            remove_tags=(TAG_CANARY,),
        )
        probe_ok = True
        if tier.probes and tier.ingress == "all":
            post_probe = self.probes.run_http_probes(
                base_url=snap.url,
                probes=tier.probes,
                rounds=1,
            )
            probe_ok = post_probe.failed == 0
        return {
            "action": "rollback",
            "mode": "EMERGENCY_POST_PROMOTE",
            "tier": tier.name,
            "service": tier.service,
            "restored_revision": restore_rev,
            "replaced_revision": current_stable,
            "post_rollback_probe_ok": probe_ok,
            "rolled_back": True,
        }

    def status(self, *, steps: tuple[int, ...] | None = None) -> dict[str, Any]:
        active_steps = steps or self.manifest.default_steps
        tiers_report: list[dict[str, Any]] = []
        for tier in self.manifest.tiers:
            snap = self.run.describe_service(self.manifest.project_id, self.manifest.region, tier.service)
            canary_pct = snap.canary_percent()
            tiers_report.append(
                {
                    "tier": tier.name,
                    "service": tier.service,
                    "url": snap.url,
                    "stable_revision": snap.primary_revision(),
                    "canary_revision": snap.canary_revision(),
                    "canary_percent": canary_pct,
                    "prev_stable_revision": snap.prev_stable_revision(),
                    "next_step": compute_next_step(canary_pct, active_steps) if canary_pct > 0 else active_steps[0],
                    "traffic": [asdict(item) for item in snap.traffic],
                }
            )
        return {
            "app_name": self.manifest.app_name,
            "project_id": self.manifest.project_id,
            "region": self.manifest.region,
            "steps": list(active_steps),
            "tiers": tiers_report,
        }


def _parse_kv_env(items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"--env 형식은 KEY=VALUE여야 합니다: {item}")
        key, value = item.split("=", 1)
        out[key.strip()] = value
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Google Cloud Run v2 카나리·단계적 롤아웃·자동/비상 롤백 제어 엔진"
    )
    parser.add_argument("--manifest", required=True, help="deploy/rollout.json 매니페스트 경로")
    parser.add_argument("--project", default="", help="GCP 프로젝트 ID 덮어쓰기")
    parser.add_argument("--region", default="", help="GCP 리전 덮어쓰기")
    parser.add_argument("--steps", default="", help="카나리 비율 단계 덮어쓰기 (예: 1,5,25,50 또는 10,50)")

    sub = parser.add_subparsers(dest="command", required=True)

    p_start = sub.add_parser("start", help="0%% 사전 검수·워밍업 후 첫 카나리 단계 개방 및 집중 관찰")
    p_start.add_argument("--image", required=True, help="불변 다이제스트 컨테이너 이미지(image@sha256:...)")
    p_start.add_argument("--tier", default="", help="대상 서비스 tier 이름")
    p_start.add_argument("--soak-seconds", type=int, default=None, help="초기 집중 관찰 시간(초)")
    p_start.add_argument("--poll-interval", type=int, default=None, help="관찰 폴링 간격(초)")
    p_start.add_argument("--env", action="append", default=[], help="추가 환경 변수(KEY=VALUE)")

    p_obs = sub.add_parser("observe", help="활성 카나리 워치독 관찰 및 이상 시 자동 롤백")
    p_obs.add_argument("--tier", default="", help="특정 tier만 관찰(생략 시 전체 tier)")
    p_obs.add_argument("--lookback-minutes", type=int, default=15, help="Cloud Monitoring 조회 구간(분)")
    p_obs.add_argument("--no-auto-rollback", action="store_true", help="이상 감지 시 롤백 대신 판정만 출력")

    p_adv = sub.add_parser("advance", help="사람 승인 후 다음 단계(1->5->25->50->100%%)로 1단계 전진")
    p_adv.add_argument("--tier", default="", help="대상 서비스 tier 이름")
    p_adv.add_argument("--promote", action="store_true", help="남은 중간 단계를 건너뛰고 즉시 100%% 승격")
    p_adv.add_argument("--soak-seconds", type=int, default=None, help="단계 전환 후 집중 관찰 시간(초)")
    p_adv.add_argument("--poll-interval", type=int, default=None, help="관찰 폴링 간격(초)")
    p_adv.add_argument("--lookback-minutes", type=int, default=10, help="사전 재검증 조회 구간(분)")

    p_rb = sub.add_parser("rollback", help="카나리 중단(stable=100) 또는 승격 후 비상 수동 롤백(prev-stable=100)")
    p_rb.add_argument("--tier", default="", help="대상 서비스 tier 이름")
    p_rb.add_argument("--target-revision", default="", help="명시적 복구 대상 리비전 이름")
    p_rb.add_argument(
        "--strict-prev-stable",
        action="store_true",
        help="비승인 비상 롤백 시 임의 리비전 대신 prev-stable 태그만 허용",
    )
    p_rb.add_argument(
        "--abort-canary-only",
        action="store_true",
        help="활성 카나리가 없으면 prev-stable로 다운그레이드하지 않고 안전하게 무동작 종료",
    )

    sub.add_parser("status", help="현재 서비스별 리비전·트래픽·다음 카나리 단계 조회")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    manifest = load_manifest(Path(args.manifest), project_override=args.project, region_override=args.region)
    steps = parse_steps(args.steps) if args.steps else manifest.default_steps

    controller = RolloutController(
        manifest=manifest,
        run_backend=GcloudRunBackend(),
        metrics_backend=CloudMonitoringBackend(),
    )

    if args.command == "start":
        result = controller.start(
            image=args.image,
            tier_name=args.tier,
            steps=steps,
            soak_seconds=args.soak_seconds,
            poll_interval_seconds=args.poll_interval,
            extra_env_vars=_parse_kv_env(args.env),
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if not result.get("rolled_back") else 1

    if args.command == "observe":
        result = controller.observe(
            tier_name=args.tier,
            lookback_minutes=args.lookback_minutes,
            auto_rollback=not args.no_auto_rollback,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("passed") else 1

    if args.command == "advance":
        result = controller.advance(
            tier_name=args.tier,
            steps=steps,
            force_promote=args.promote,
            soak_seconds=args.soak_seconds,
            poll_interval_seconds=args.poll_interval,
            lookback_minutes=args.lookback_minutes,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        ok_statuses = {"CANARY_ADVANCED", "PROMOTED_100"}
        return 0 if result.get("status") in ok_statuses else 1

    if args.command == "rollback":
        result = controller.rollback(
            tier_name=args.tier,
            target_revision=args.target_revision,
            strict_prev_stable=args.strict_prev_stable,
            abort_canary_only=args.abort_canary_only,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.command == "status":
        result = controller.status(steps=steps)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
