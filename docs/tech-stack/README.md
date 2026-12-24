---
title: canary-rollout-lab 기술 스택 · 공식 문서 · 표준·오픈소스 추적 허브
description: 'canary-rollout-lab의 순수 Python 카나리 롤아웃 엔진, 파괴적 SQL 차단기, OpenFeature 2계층 설계, 14대 시나리오 시뮬레이션 및 CI 정적 게이트 전 기술 스택 추적 지도'
authors: [coralstay, ai-antigravity]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-24'
updated_date: '2026-12-24'
---
<!--
[왜] canary-rollout-lab 기술 스택을 코드·공식 문서·표준/오픈소스로 1:1 추적한다.
[동작] catalog.json에서 영역별 문서와 전체 기술 표를 결정론적으로 렌더링한다.
[확인] python3 scripts/generate_tech_stack_docs.py --check 및 python3 -m unittest scripts/test_tech_stack_docs.py -v 실행으로 검증한다.
[한계] 오프라인 정합성만 검증하며 외부 URL 응답 코드는 별도 점검 대상이다.
-->

# canary-rollout-lab 기술 스택 · 공식 문서 · 표준·오픈소스 추적 허브

이 디렉터리는 `canary-rollout-lab` 저장소에 적용된 전체 기술 스택을 **우리 코드 → 공식 문서 루트 → 공식 문서 세부 절 → 표준·오픈소스 고정 참조** 4단계로 추적하는 단일 정본 허브입니다.

- **단일 정본 데이터**: [`catalog.json`](catalog.json) (총 **8종 기술** · 공식 문서 세부 절 **8건** · 표준/오픈소스 고정 참조 **6건**)
- **자동 무결성 검증**: `python3 scripts/generate_tech_stack_docs.py --check` (로컬 경로 실존 · 움직이는 브랜치 금지 · 워크플로 커버리지 · 마크다운 일치)
- **연계 문서**: [14대 배포 시나리오 마스터 (docs/scenarios/README.md)](../scenarios/README.md)
- **연계 문서**: [2계층 OpenFeature 객체지향 아키텍처](../OPENFEATURE_OOP_ARCHITECTURE.md)
- **연계 문서**: [에이전틱 푸시·CI/CD 거버넌스](../AGENTIC_PUSH_CI_CD_GOVERNANCE.md)
- **연계 문서**: [표준 검증 리포트 (VERIFICATION.md)](../docsync/VERIFICATION.md)

---

## 1. 영역별 상세 추적 문서

| 영역 문서 | 포함 기술 수 | 다루는 범위 |
| :--- | ---: | :--- |
| [01. 카나리 롤아웃 엔진 · SQL 가드 · OpenFeature · 시나리오 시뮬레이션](01-rollout-engine-and-standards.md) | 4 | 외부 패키지 0개 Python 3 카나리 제어·SQL 차단 엔진, Google Cloud Run v2 점진적 배포 모델, CNCF OpenFeature 2계층 분리, unittest S01~S14 시뮬레이션 |
| [02. 지속적 통합(CI) · 정적 타입·보안 게이트 · 문서 일관성](02-ci-static-gates-and-governance.md) | 4 | GitHub Actions·uv, Ruff·mypy --strict, Gitleaks·actionlint, docsync v2.1·source-header 엄격 검증 계층 |

---

## 2. 전체 기술 스택 한눈에 보기

| 영역 | 기술 | 버전 / 고정 기준 | 역할 요약 | 공식 문서 | 상세 추적 카드 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 01. 카나리 롤아웃 엔진 · SQL 가드 · OpenFeature · 시나리오 시뮬레이션 | **Python 3 Standard Library (Canary Engine & SQL Guard)** | `Python 3.12 (외부 런타임 의존성 0개)` | 최소 표본·오류율 차분·p95 배수·콜드 스타트 필터 기반 카나리 승격/롤백과 파괴적 SQL 마이그레이션 정적 차단 구현 | [공식 문서](https://docs.python.org/3/library/index.html) | [상세 추적](01-rollout-engine-and-standards.md#python-3-standard-library-canary-engine--sql-guard-python-312-외부-런타임-의존성-0개) |
| 01. 카나리 롤아웃 엔진 · SQL 가드 · OpenFeature · 시나리오 시뮬레이션 | **Google Cloud Run v2 Progressive Delivery** | `Cloud Run v2 Traffic Split (1→5→25→50→100%)` | 무트래픽 사전 검수(0%), 점진적 카나리 분할, 30분 감시 자동 롤백 및 10초 수동 비상 롤백 대상 플랫폼 | [공식 문서](https://cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration) | [상세 추적](01-rollout-engine-and-standards.md#google-cloud-run-v2-progressive-delivery-cloud-run-v2-traffic-split-152550100) |
| 01. 카나리 롤아웃 엔진 · SQL 가드 · OpenFeature · 시나리오 시뮬레이션 | **CNCF OpenFeature Specification** | `OpenFeature 2-Layer Architecture` | 인프라 리비전 카나리와 애플리케이션 기능 개방을 분리하는 벤더 중립 피처 플래그 계층 설계 정본 | [공식 문서](https://openfeature.dev/specification/) | [상세 추적](01-rollout-engine-and-standards.md#cncf-openfeature-specification-openfeature-2-layer-architecture) |
| 01. 카나리 롤아웃 엔진 · SQL 가드 · OpenFeature · 시나리오 시뮬레이션 | **Python unittest (S01~S14 Scenario Simulations)** | `14 Scenarios · 23/23 Deterministic Tests` | 표본 부족·콜드 스타트·파괴적 SQL·중복 배포·장애 복구 14대 시나리오를 가상 메트릭 어댑터로 1:1 검증 | [공식 문서](https://docs.python.org/3/library/unittest.html) | [상세 추적](01-rollout-engine-and-standards.md#python-unittest-s01s14-scenario-simulations-14-scenarios--2323-deterministic-tests) |
| 02. 지속적 통합(CI) · 정적 타입·보안 게이트 · 문서 일관성 | **GitHub Actions & uv (Astral)** | `ubuntu-24.04 · setup-uv 0.12.9 (SHA pinned)` | SHA 고정 uv 환경에서 정적 린트·엄격 타입 검사·14대 시나리오 테스트를 자동 실행 | [공식 문서](https://docs.astral.sh/uv/) | [상세 추적](02-ci-static-gates-and-governance.md#github-actions--uv-astral-ubuntu-2404--setup-uv-0129-sha-pinned) |
| 02. 지속적 통합(CI) · 정적 타입·보안 게이트 · 문서 일관성 | **Ruff (Bandit S 포함) & mypy --strict** | `ruff 0.14.10 · mypy 2.5.0 --strict` | engine·scripts·tests 전 영역에 Ruff 보안 규칙(S)과 mypy --strict 무결성 게이트 강제 | [공식 문서](https://mypy.readthedocs.io/en/stable/command_line.html) | [상세 추적](02-ci-static-gates-and-governance.md#ruff-bandit-s-포함--mypy---strict-ruff-01410--mypy-250---strict) |
| 02. 지속적 통합(CI) · 정적 타입·보안 게이트 · 문서 일관성 | **Gitleaks & actionlint** | `gitleaks v3.0.0 · actionlint v1.7.12` | 전체 커밋 이력 비밀 유출 검사와 GitHub Actions 워크플로 구문·권한 검증을 CI 선행 게이트로 강제 | [공식 문서](https://github.com/rhysd/actionlint/blob/main/docs/usage.md) | [상세 추적](02-ci-static-gates-and-governance.md#gitleaks--actionlint-gitleaks-v300--actionlint-v1712) |
| 02. 지속적 통합(CI) · 정적 타입·보안 게이트 · 문서 일관성 | **docsync v2.1 & source-header** | `docsync v2.1.0 · source-header e3b8c121` | verification_lab 문서 매트릭스·원시 테스트/보안 재파싱 및 전 파일 YAML 4절 주석 강제 | [공식 문서](https://github.com/coralstay/docsync) | [상세 추적](02-ci-static-gates-and-governance.md#docsync-v21--source-header-docsync-v210--source-header-e3b8c121) |
