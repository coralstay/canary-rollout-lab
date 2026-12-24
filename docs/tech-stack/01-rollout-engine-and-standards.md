---
title: canary-rollout-lab 기술 스택 — 01. 카나리 롤아웃 엔진 · SQL 가드 · OpenFeature · 시나리오 시뮬레이션
description: '외부 패키지 0개 Python 3 카나리 제어·SQL 차단 엔진, Google Cloud Run v2 점진적 배포 모델, CNCF OpenFeature 2계층 분리, unittest S01~S14 시뮬레이션'
authors: [coralstay, ai-antigravity]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-24'
updated_date: '2026-12-24'
---
<!--
[왜] 01. 카나리 롤아웃 엔진 · SQL 가드 · OpenFeature · 시나리오 시뮬레이션 영역의 기술 근거·코드·공식 문서 참조를 고정한다.
[동작] docs/tech-stack/catalog.json에서 영역별 기술 카드를 렌더링한다.
[확인] python3 scripts/generate_tech_stack_docs.py --check 실행으로 1:1 일치를 검증한다.
[한계] 외부 문서 URL 도달 가능성은 오프라인 --check 범위 밖이다.
-->

# 01. 카나리 롤아웃 엔진 · SQL 가드 · OpenFeature · 시나리오 시뮬레이션

> 상위 허브: [canary-rollout-lab 기술 스택 추적 허브](README.md) · 단일 정본: [`catalog.json`](catalog.json)

외부 패키지 0개 Python 3 카나리 제어·SQL 차단 엔진, Google Cloud Run v2 점진적 배포 모델, CNCF OpenFeature 2계층 분리, unittest S01~S14 시뮬레이션

---

## Python 3 Standard Library (Canary Engine & SQL Guard) (`Python 3.12 (외부 런타임 의존성 0개)`)

- **분류**: 점진적 배포 제어 · 정적 SQL 차단
- **역할**: 최소 표본·오류율 차분·p95 배수·콜드 스타트 필터 기반 카나리 승격/롤백과 파괴적 SQL 마이그레이션 정적 차단 구현
- **공식 문서 루트**: [https://docs.python.org/3/library/index.html](https://docs.python.org/3/library/index.html)
- **오픈소스 · 표준 저장소**: [https://github.com/python/cpython](https://github.com/python/cpython) (`v3.12.8`)

### 1. 우리 코드 적용 지점

| 경로 | 적용 내용 |
| :--- | :--- |
| [`engine/canary_rollout.py`](../../engine/canary_rollout.py) | 1→5→25→50→100% 카나리 판정·자동 롤백 순수 Python 엔진 |
| [`engine/sql_migration_guard.py`](../../engine/sql_migration_guard.py) | S05/S06 파괴적 DDL(DROP/ALTER) 정적 차단기 |

### 2. 공식 문서 세부 절 · 동작 원리

| 주제 | 공식 문서 | 동작 원리 |
| :--- | :--- | :--- |
| Python Standard Library | [링크](https://docs.python.org/3/library/index.html) | CI 러너에서 추가 의존성 없이 즉시 실행 가능한 결정론적 제어 엔진 |

### 3. 표준 · 오픈소스 고정 참조

| 항목 | 고정 참조 | 근거 |
| :--- | :--- | :--- |
| python/cpython v3.12.8 태그 | [참조](https://github.com/python/cpython/releases/tag/v3.12.8) | CI 실행 기준 Python 3.12 런타임 |

---

## Google Cloud Run v2 Progressive Delivery (`Cloud Run v2 Traffic Split (1→5→25→50→100%)`)

- **분류**: 서버리스 트래픽 분할 타깃
- **역할**: 무트래픽 사전 검수(0%), 점진적 카나리 분할, 30분 감시 자동 롤백 및 10초 수동 비상 롤백 대상 플랫폼
- **공식 문서 루트**: [https://cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration](https://cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration)
- **소스 공개 경계**: `standard` (공식 표준·규격 또는 플랫폼 내장 — 공식 문서 참조)

### 1. 우리 코드 적용 지점

| 경로 | 적용 내용 |
| :--- | :--- |
| [`engine/canary_rollout.py`](../../engine/canary_rollout.py) | Cloud Run 리비전 트래픽 분할 상태 전이 모델 |
| [`docs/scenarios/README.md`](../../docs/scenarios/README.md) | S01~S14 Cloud Run 배포·장애 시나리오 마스터 색인 |

### 2. 공식 문서 세부 절 · 동작 원리

| 주제 | 공식 문서 | 동작 원리 |
| :--- | :--- | :--- |
| Cloud Run Traffic Migration & Rollbacks | [링크](https://cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration) | 리비전별 백분율 트래픽 분할과 즉시 이전 리비전 복구 |

---

## CNCF OpenFeature Specification (`OpenFeature 2-Layer Architecture`)

- **분류**: 피처 플래그 표준
- **역할**: 인프라 리비전 카나리와 애플리케이션 기능 개방을 분리하는 벤더 중립 피처 플래그 계층 설계 정본
- **공식 문서 루트**: [https://openfeature.dev/specification/](https://openfeature.dev/specification/)
- **오픈소스 · 표준 저장소**: [https://github.com/open-feature/spec](https://github.com/open-feature/spec) (`v0.8.0`)

### 1. 우리 코드 적용 지점

| 경로 | 적용 내용 |
| :--- | :--- |
| [`docs/OPENFEATURE_OOP_ARCHITECTURE.md`](../../docs/OPENFEATURE_OOP_ARCHITECTURE.md) | 인프라 카나리 + 애플리케이션 OpenFeature 2계층 아키텍처 정본 |

### 2. 공식 문서 세부 절 · 동작 원리

| 주제 | 공식 문서 | 동작 원리 |
| :--- | :--- | :--- |
| OpenFeature Evaluation API Specification | [링크](https://openfeature.dev/specification/) | 평가 컨텍스트·프로바이더·생명주기 훅 분리로 배포와 기능 릴리스 디커플링 |

### 3. 표준 · 오픈소스 고정 참조

| 항목 | 고정 참조 | 근거 |
| :--- | :--- | :--- |
| open-feature/spec v0.8.0 태그 | [참조](https://github.com/open-feature/spec/releases/tag/v0.8.0) | CNCF OpenFeature 표준 규격 릴리스 |

---

## Python unittest (S01~S14 Scenario Simulations) (`14 Scenarios · 23/23 Deterministic Tests`)

- **분류**: 시나리오 결정론 시뮬레이션
- **역할**: 표본 부족·콜드 스타트·파괴적 SQL·중복 배포·장애 복구 14대 시나리오를 가상 메트릭 어댑터로 1:1 검증
- **공식 문서 루트**: [https://docs.python.org/3/library/unittest.html](https://docs.python.org/3/library/unittest.html)
- **소스 공개 경계**: `standard` (공식 표준·규격 또는 플랫폼 내장 — 공식 문서 참조)

### 1. 우리 코드 적용 지점

| 경로 | 적용 내용 |
| :--- | :--- |
| [`tests/scenarios/test_s01_s04_statistical_and_soak.py`](../../tests/scenarios/test_s01_s04_statistical_and_soak.py) | S01~S04 표본·대조·콜드 스타트·침지 시나리오 테스트 |
| [`tests/scenarios/test_s05_s09_state_data_and_tiers.py`](../../tests/scenarios/test_s05_s09_state_data_and_tiers.py) | S05~S09 파괴적 DDL·상태·다중 계층 시나리오 테스트 |
| [`tests/scenarios/test_s10_s14_pipeline_infra_recovery.py`](../../tests/scenarios/test_s10_s14_pipeline_infra_recovery.py) | S10~S14 중복 배포·인프라·비상 복구 시나리오 테스트 |

### 2. 공식 문서 세부 절 · 동작 원리

| 주제 | 공식 문서 | 동작 원리 |
| :--- | :--- | :--- |
| unittest Framework | [링크](https://docs.python.org/3/library/unittest.html) | 포트/어댑터 대역(fakes.py)으로 시간·지표 시나리오를 결정론적 검증 |
