---
title: CNCF OpenFeature 객체지향 피처 플래그 아키텍처
description: 인프라 카나리 트래픽 제어(canary-rollout-lab)와 애플리케이션 계층 CNCF OpenFeature 객체지향 피처 플래그(media-orchestrator · settlebook)의 2계층 점진적 전달 설계 정본
authors: [coralstay]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-17'
updated_date: '2026-12-18'
---
<!--
[왜] Cloud Run 리비전 단위 카나리(인프라 계층)만으로는 사용자·테넌트·역할·비율별 기능 노출과 다형성 전략 전환을 제어할 수 없다.
  클라우드 네이티브 컴퓨팅 재단(CNCF) OpenFeature 표준 위에서 객체지향 프로그래밍(OOP)으로 프로그래머블 피처 플래그를 설계해
  벤더 종속과 추가 비용($0/월) 없이 양 서비스(Python 3.14 · Java 25)를 통일한다.
[동작] 2계층 점진적 전달 구조, 5대 객체지향 구성요소(ActivationRule · FeatureFlagDefinition · ProgrammableOpenFeatureProvider ·
  AuditTelemetryHook · FeatureStrategyRouter · FlagLifecycleAuditor)와 양 저장소 구현 매핑을 정리한다.
[확인] media-orchestrator(tests/unit/test_openfeature_oop.py) 및 settlebook(OpenFeatureOopTest.java) 단위·슬라이스·아키텍처 테스트로 검증한다.
[한계] 현재는 $0/월 인프로세스 프로바이더를 사용하며, 분산 다중 인스턴스 실시간 핫리로드가 필요해지면 OpenFeature Provider 구현체만 flagd·Unleash로 교체한다.
-->

# CNCF OpenFeature 객체지향 피처 플래그 아키텍처

## 1. 2계층 점진적 전달 구조 (인프라 카나리 + 앱 피처 플래그)

```text
[1계층: 인프라 카나리 트래픽 제어 — canary-rollout-lab]
  Cloud Run v2 리비전 분할 (1% -> 5% -> 25% -> 50% -> 100%)
  - 대상: 바이너리/컨테이너 안정성 (5xx, p95 지연, 콜드 스타트, 메모리 누수)
  - 제어: deploy-release.yml / rollout-control.yml / canary-watchdog.yml ($0.00/월)
                        │
                        ▼  (단일 배포 산출물 내부)
[2계층: 애플리케이션 객체지향 피처 플래그 — CNCF OpenFeature 표준]
  OpenFeature API -> OpenFeature Client -> AuditTelemetryHook (before/after/error/finally)
                                                 │
                                                 ▼
                             ProgrammableOpenFeatureProvider ($0/월 인프로세스)
                               ├── FeatureFlagDefinition (소유자 · 수명 분류 · 만료일 · 변형)
                               ├── ActivationRule 합성 트리 (Specification / Composite 패턴)
                               │     ├── EnvironmentRule · RoleRule · AllowlistRule
                               │     ├── PercentageRolloutRule (SHA-256 결정론적 단조 버킷)
                               │     └── And / Or / Not 불 대수 합성
                               └── FeatureStrategyRouter<T> (Toggle Router + GoF Strategy 패턴)
```

---

## 2. 왜 CNCF OpenFeature + 객체지향 설계인가 (Why · How · Verify · Limit)

1. **왜 필요한가 (Why)**
   - 단순 `dict`/`Map` 문자열 조회와 비즈니스 로직 곳곳의 `if is_enabled(...)` 분기는 플래그가 늘어날수록 조합 폭발과 좀비 코드(만료 미정리)를 만든다.
   - 특정 상용 서비스 소프트웨어 개발 키트에 직접 묶이면 벤더 종속과 월 고정 비용이 발생한다.
   - 클라우드 네이티브 컴퓨팅 재단(CNCF) 인큐베이팅 표준인 `OpenFeature`는 `Client · EvaluationContext · FeatureProvider · Hook` 계약을 표준화해, 오늘은 `$0/월` 인프로세스 객체지향 프로바이더로 운영하고 향후 필요 시 `flagd`·`Unleash`·`LaunchDarkly`로 프로바이더 1개만 교체할 수 있게 한다.
2. **어떻게 동작하는가 (How)**
   - **규칙 합성 (`ActivationRule`)**: 불변 규칙 객체를 논리곱·논리합·논리부정으로 조합한다. 비율 롤아웃은 `SHA-256(flag_key + ":" + targeting_key) % 100`으로 결정론적 단조 버킷팅을 수행해 `1% -> 5% -> 25% -> 50% -> 100%` 확장 시 이미 활성화된 사용자가 비활성으로 뒤집히지 않는다.
   - **1급 도메인 정의 (`FeatureFlagDefinition`)**: 모든 플래그는 `ENTITLEMENT` · `RELEASE` · `EXPERIMENT` · `OPS_KILL_SWITCH` 4종 수명 분류, `owner`, 단기 플래그 만료일(`expires_at` / `expiresAt`), 기본 규칙, 변형(variant)을 선언한다.
   - **횡단 관측 (`AuditTelemetryHook`)**: 비즈니스 코드에 로그/메트릭을 섞지 않고 OpenFeature 공식 `Hook` 4단계(`before`/`after`/`error`/`finally`)에서 `structlog`(Python) 및 `SLF4J + Micrometer`(Java)로 감사 기록을 남긴다.
   - **다형성 전략 전환 (`FeatureStrategyRouter<T>`)**: 컨트롤러·도메인 코드가 원시 불리언 분기 대신 OpenFeature 기반 토글 라우터에서 전략 객체를 받아 다형성으로 실행한다.
   - **수명 부채 차단 (`FlagLifecycleAuditor`)**: 소유자 누락, 임시 플래그(`RELEASE`/`EXPERIMENT`) 만료일 누락, 만료일 경과를 지속적 통합 단위 테스트에서 즉시 실패시킨다.
3. **무엇으로 확인하는가 (Verify)**
   - `coralstay/media-orchestrator`: `tests/unit/test_openfeature_oop.py` + `tests/unit/test_feature_capabilities.py` + `tests/architecture/test_architecture_fitness.py` + `ruff` + `mypy 2.5.0`.
   - `coralstay/settlebook`: `OpenFeatureOopTest.java` + `FeatureFlagServiceTest.java` + `ArchitectureBoundaryTest.java` + `JaCoCo >= 80%`.
4. **어디까지이고 한계는 무엇인가 (Limit & Trade-off)**
   - 인프로세스 프로바이더는 추가 인프라 비용 `$0.00/월`을 지키는 대신 다중 컨테이너 인스턴스 간 초 단위 실시간 콘솔 토글을 제공하지 않는다.
   - 실시간 핫리로드가 필요해지는 시점에 `ProgrammableOpenFeatureProvider`를 `OpenFeature` 표준 외부 프로바이더(`flagd` 등)로 교체하는 것으로 확장 경계를 둔다.

---

## 3. 양 서비스 구현 매핑

| 구성요소 | `coralstay/media-orchestrator` (Python 3.14) | `coralstay/settlebook` (Java 25 / Spring Boot 4.2) |
| :--- | :--- | :--- |
| 공식 SDK | `openfeature-sdk==0.11.0` | `dev.openfeature:sdk:1.23.0` |
| 규칙 계층 | `platform/src/media_platform/feature_flags/rules.py` (`ActivationRule`, `&`/`\|`/`~`) | `com.settlebook.api.feature.ActivationRule` (Java 25 `sealed interface`) |
| 1급 정의 | `feature_flags/definitions.py` (`FeatureFlagDefinition`) | `com.settlebook.api.feature.FeatureFlagDefinition` (`record`) |
| 프로바이더 | `feature_flags/provider.py` (`ProgrammableOpenFeatureProvider`) | `com.settlebook.api.feature.ProgrammableOpenFeatureProvider` |
| 감사 훅 | `feature_flags/hooks.py` (`AuditTelemetryHook` + `structlog`) | `com.settlebook.api.feature.AuditTelemetryHook` (`SLF4J` + `Micrometer`) |
| 전략 라우터 | `feature_flags/router.py` (`FeatureStrategyRouter[T]`, `DiagnosticsPayloadStrategy`) | `com.settlebook.api.feature.FeatureStrategyRouter<T>` (`PreviewProbePayloadStrategy`) |
| 수명 감사기 | `feature_flags/lifecycle.py` (`FlagLifecycleAuditor`) | `com.settlebook.api.feature.FlagLifecycleAuditor` |
| 도메인 격리 조립 | `feature_flags/engine.py` (`FeatureFlagEngine`) | `com.settlebook.api.feature.OpenFeatureConfig` + `FeatureFlagService` |
