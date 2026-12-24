---
title: canary-rollout-lab
description: Google Cloud Run v2용 순수 Python 3 산술·휴리스틱 카나리·단계적 롤아웃 제어 엔진 및 14대 배포·실험 시나리오 정본 저장소
authors: [coralstay]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-17'
updated_date: '2026-12-24'
---
<!--
[왜] 서비스 저장소(media-orchestrator, settlebook)마다 카나리·롤아웃 로직을 중복 복붙하는 드리프트를 없애고, 보유 도서·공식 문서·표준 오픈소스에 근거한 14대 배포 시나리오와 실행 검증 엔진을 단일 정본 저장소로 운영한다.
[동작] 순수 Python 3 표준 라이브러리 기반 산술·휴리스틱 카나리 제어 엔진(engine/canary_rollout.py), 파괴적 SQL 차단기(engine/sql_migration_guard.py), 14대 시나리오 문서(docs/scenarios/) 및 1:1 시뮬레이션 테스트(tests/scenarios/)를 제공한다.
[확인] make test(S01~S14 전체 시나리오 시뮬레이션 15건 + 가드 3건 + 워크플로·참조 계약 5건, 총 23건), make lint(ruff·mypy·actionlint·source-header), docsync check --strict 및 GitHub Actions 지속적 통합으로 검증한다.
[한계] 산술·휴리스틱 판정기(최소 표본·기준선 대비 오류율 차이·p95 배수·콜드 스타트 필터)만 구현하며 비모수 통계 가설 검정(Mann-Whitney U)은 대규모 트래픽 확장 경계로 분리한다. Google Cloud Run v2와 월 $10 서버리스 예산 경계를 기준으로 설계되었으며, HTTP 헤더 단위 프록시 라우팅은 앱의 서버 주도 기능 플래그와 역할 분리한다.
-->

# canary-rollout-lab

- **소개**: 근거 기반 프롬프팅(`freeride` 도서 35종 · 공식 문서 40건 · 오픈소스 참조 17종)으로 설계하고, 14대 실전 배포 · 장애 시나리오(`S01~S14`)를 결정적 Python 시뮬레이션으로 검증하는 Google Cloud Run v2용 순수 Python 3 카나리 · 단계적 롤아웃 제어 엔진 저장소입니다. 적용 대상은 [`coralstay/media-orchestrator`](https://github.com/coralstay/media-orchestrator)(단일 Cloud Run 게이트웨이 + Google Cloud Storage 작업 상태 공유)와 [`coralstay/settlebook`](https://github.com/coralstay/settlebook)(3계층 Cloud Run `external-simulator -> settlebook-api -> settlebook-web` + Cloud SQL PostgreSQL 18 + Flyway)입니다.
- **실측 · 특징**: 외부 Python 패키지 의존성 `0개`(표준 라이브러리 전용), 추가 클라우드 고정 비용 `$0.00/월`(Cloud Run v2 네이티브 트래픽 분할 + Cloud Monitoring v3 무료 할당량 + GitHub Actions 3분할 워크플로), 단위 · 계약 테스트 `23/23` 통과(`S01~S14` 시뮬레이션 15건 + 푸시 · 에이전트 가드 3건 + 워크플로 · 참조 계약 5건). 판정기는 통계 가설 검정이 아닌 **산술 · 휴리스틱(arithmetic-heuristic) 규칙 엔진**(`min_canary_requests`, 기준선 대비 5xx 차이, `p95` 배수, 콜드 스타트 5대 불변식, 읽기 전용 합성 프로브)으로 동작합니다.
- **쇼케이스 · 실행**: `make test` · `make lint` · `make refs-verify` · `python3 engine/canary_rollout.py --manifest <rollout.json> status|advance|rollback` · [14대 배포 시나리오 쇼케이스 (`docs/scenarios/README.md`)](docs/scenarios/README.md)
- **설계 · 시나리오 문서**: [2계층 OpenFeature 객체지향 아키텍처 (`OPENFEATURE_OOP_ARCHITECTURE.md`)](docs/OPENFEATURE_OOP_ARCHITECTURE.md) · [14대 시나리오 인덱스 (`scenarios/README.md`)](docs/scenarios/README.md) · [4경계 푸시 · 지속적 통합 · 배포 거버넌스 (`AGENTIC_PUSH_CI_CD_GOVERNANCE.md`)](docs/AGENTIC_PUSH_CI_CD_GOVERNANCE.md) · [전체 문서 (`docs/`)](docs/) · [기술 스택 8종 추적 허브](docs/tech-stack/README.md)
- **실측 · 근거**: [표준 검증 리포트 (`VERIFICATION.md`)](docs/docsync/VERIFICATION.md) · [참조 근거 매니페스트 (`references/MANIFEST.md`)](references/MANIFEST.md) · [지속적 통합 워크플로 (`ci.yml`)](.github/workflows/ci.yml)

---

## 1. 핵심 구조

```mermaid
flowchart LR
    Svc["서비스 저장소<br/>media-orchestrator · settlebook<br/>deploy/rollout.json"] -->|"40자리 불변 커밋 해시 고정 호출"| Engine["canary_rollout.py<br/>start · observe · advance · rollback · status"]
    Svc -->|"풀 리퀘스트 정적 게이트 (S05 · S06)"| Guard["sql_migration_guard.py<br/>파괴적 데이터 정의어 차단 · Flyway *:future 검사"]
    Engine -->|"트래픽 분할 1% -> 5% -> 25% -> 50% -> 100%<br/>30분 감시 자동 롤백"| Run["Google Cloud Run v2<br/>추가 고정비 $0.00/월"]
```

| 영역 | 구성 및 역할 |
| :--- | :--- |
| **런타임 · 의존성** | `Python 3` 표준 라이브러리 전용 (외부 패키지 `0개`, 로컬 · GitHub Actions 동일 실행) |
| **카나리 제어 엔진** | `engine/canary_rollout.py` — `start · observe · advance · rollback · status` 상태 머신 및 `evaluate_canary_health()` 산술 · 휴리스틱 판정기(`PASS` / `FAIL` / `INCONCLUSIVE`) |
| **SQL 정적 가드** | `engine/sql_migration_guard.py` — 파괴적 데이터 정의어(DDL) 6종 정적 차단(`S05`) 및 Spring Boot `Flyway *:future` 설정 검사(`S06`) |
| **서비스 3분할 워크플로 연동** | 서비스 저장소의 `deploy/rollout.json`(단계 `1,5,25,50`, 계층 순서, 읽기 전용 프로브, 임계치 선언)을 기준으로 `deploy-release.yml`(빌드 · Trivy · CycloneDX · SLSA v1.0 -> `dev 0%` 또는 `canary start 1%`), `rollout-control.yml`(빌드 없이 10~20초 실행: `advance` / `promote` / `rollback` / `status`), `canary-watchdog.yml`(카나리 활성 중에만 30분 간격 자동 감시 -> 이상 시 `stable=100` 자동 롤백)이 40자리 불변 커밋 해시로 본 엔진을 호출 |
| **시나리오 · 품질 게이트** | 단위 · 계약 테스트 `23/23`(`S01~S14` 시뮬레이션 15건 + 푸시 · 에이전트 가드 3건 + 워크플로 · 참조 계약 5건) · `ruff` · `mypy --strict` · `actionlint` · `source-header --strict` · `docsync check --strict` |

---

## 2. 저장소 구조

```text
canary-rollout-lab/
├── engine/                 # 순수 Python 3 카나리 제어 엔진(canary_rollout.py) · SQL 가드(sql_migration_guard.py)
├── docs/                   # 14대 시나리오 정본(scenarios/) · 거버넌스·OpenFeature 명세 · docsync 원장(docsync/)
├── tests/                  # 시나리오 시뮬레이션(scenarios/ 15건) · 푸시/에이전트 가드(3건) · 워크플로/참조 계약(5건)
├── references/             # 도서 35종 링크·공식 문서 40건·오픈소스 17종(argo-rollouts/flagger/kayenta/flyway) 매니페스트 및 동기화 도구(sync_references.py)
├── scripts/                # 에이전트 PreToolUse 가드(guard_source_header_edit.py) · 브랜치 보호 감사(check_branch_protection.py)
├── .github/workflows/      # 지속적 통합(ci.yml: Gitleaks·actionlint·source-header·ruff·mypy·unittest·docsync)
└── Makefile                # make hooks · test · lint · refs-sync · refs-verify · branch-protection-check 실행 진입점
```

---

## 3. 빠른 시작

```bash
# 14대 시나리오 전체 시뮬레이션 및 단위 · 계약 테스트(23건) 실행
make test

# 정적 검사(ruff, mypy --strict, actionlint, source-header --strict) 및 문서일치 검증
make lint
docsync check --strict .

# 로컬 참조 자료(도서 링크 · 공식 문서 · 오픈소스) 동기화 및 검증
make refs-sync
make refs-verify

# 서비스 저장소 매니페스트 기준 상태 조회 · 단계 전진 · 비상 수동 롤백 예시
python3 engine/canary_rollout.py --manifest ../media-orchestrator/deploy/rollout.json status
python3 engine/canary_rollout.py --manifest ../media-orchestrator/deploy/rollout.json --steps 1,5,25,50 advance
python3 engine/canary_rollout.py --manifest ../media-orchestrator/deploy/rollout.json rollback
```

---

## 4. 문서 지도

| 문서 | 경로 | 내용 |
| :--- | :--- | :--- |
| **14대 배포 시나리오 마스터 인덱스** | [시나리오 마스터 (`docs/scenarios/README.md`)](docs/scenarios/README.md) | `S01~S14` 전체 위험 · 해법 · 근거 출처 · 1:1 시뮬레이션 테스트 매핑 및 임의 단계(`--steps`) 규격 |
| **시나리오 S01~S04** | [판정 · 대조 · 콜드 스타트 · 침지 (`docs/scenarios/S01_S04_STATISTICAL_AND_SOAK.md`)](docs/scenarios/S01_S04_STATISTICAL_AND_SOAK.md) | 저트래픽 표본 부족(`INCONCLUSIVE`), `stable` 대 `canary` 상대 대조, 콜드 스타트 분리, 30분 워치독 장기 관찰 |
| **시나리오 S05~S09** | [데이터 · 다중 계층 · 상태 · 프론트엔드 (`docs/scenarios/S05_S09_STATE_DATA_AND_TIERS.md`)](docs/scenarios/S05_S09_STATE_DATA_AND_TIERS.md) | `Flyway` 파괴적 데이터 정의어 차단, `*:future` 롤백 부팅 보호, 3계층 순차 롤아웃, Google Cloud Storage 상태 공유, `Next.js` 청크 정합성 |
| **시나리오 S10~S14** | [파이프라인 · 인프라 · 복구 (`docs/scenarios/S10_S14_PIPELINE_INFRA_AND_RECOVERY.md`)](docs/scenarios/S10_S14_PIPELINE_INFRA_AND_RECOVERY.md) | 중복 배포 `stable` 보호, 좀비 복구, `Terraform` `traffic` 보호, 읽기 전용 프로브 원장 격리, `@sha256:` 및 10~20초 비상 롤백 |
| **2계층 OpenFeature 객체지향 아키텍처** | [아키텍처 정본 (`docs/OPENFEATURE_OOP_ARCHITECTURE.md`)](docs/OPENFEATURE_OOP_ARCHITECTURE.md) | 인프라 카나리 + 애플리케이션 계층 클라우드 네이티브 컴퓨팅 재단(CNCF) `OpenFeature` 객체지향 피처 플래그 2계층 설계 |
| **에이전틱 프로그래밍 4경계 거버넌스** | [푸시 · 지속적 통합 · 배포 거버넌스 (`docs/AGENTIC_PUSH_CI_CD_GOVERNANCE.md`)](docs/AGENTIC_PUSH_CI_CD_GOVERNANCE.md) | 모델 C + SSH `git push` 클릭 잠금 + `production` GitHub Environments 사람 승인 게이트 및 3겹 강제 장치 |
| **표준 검증 리포트** | [검증 리포트 (`docs/docsync/VERIFICATION.md`)](docs/docsync/VERIFICATION.md) | `docsync v2` 단일 사실 원장(`facts.v1.json`) 기반 오프라인 문서일치 · 포맷 검증 요약 |
| **참조 근거 매니페스트** | [참조 매니페스트 (`references/MANIFEST.md`)](references/MANIFEST.md) | `freeride` 도서 35종 · 공식 문서 40건 · 오픈소스 17종 목록 (`python3 references/sync_references.py --all --render` 재현) |
| **지속적 통합 워크플로** | [지속적 통합 워크플로 (`.github/workflows/ci.yml`)](.github/workflows/ci.yml) | Gitleaks · actionlint · source-header · ruff · mypy · unittest · docsync v2.1 자동 검증 파이프라인 |
| **전체 문서 디렉터리** | [문서 디렉터리 (`docs/`)](docs/) | 아키텍처 · 14대 시나리오 · 거버넌스 · docsync 원장 전체 |
| **기술 스택 추적 허브** | [`docs/tech-stack/README.md`](docs/tech-stack/README.md) | 8종 기술 스택·공식 문서·표준/오픈소스 추적 지도 |

---

## 5. 적용 경계 및 라이선스

- **산술 · 휴리스틱 판정 엔진 경계 (`CRL-01`)**: `engine/canary_rollout.py`의 `evaluate_canary_health()`는 최소 표본 하한, 동일 시간창 `stable` 대 `canary` 오류율 차이, 긴급 중단 상한, `p95` 지연 배수, 스케일-투-제로 콜드 스타트 5대 불변식 필터, 읽기 전용 합성 프로브 결과를 조합하는 결정적 **산술 · 휴리스틱 규칙 판정기**입니다. `Mann-Whitney U` 같은 비모수 통계 가설 검정(`scipy` · `kayenta` 방식)은 구현하지 않았으며, 초당 수백 건 이상 대규모 트래픽 모수가 확보되는 시점의 별도 플러그인 확장 경계로 분리합니다.
- **인프라 · 예산 · 정적 가드 경계**: Google Cloud Run v2 네이티브 정수 트래픽 분할(`1~100%`)과 월 `$10` 서버리스 예산(카나리 추가 고정비 `$0.00/월`)을 전제로 합니다. HTTP 헤더 · 테넌트 ID 단위 코호트 라우팅은 별도 응용 계층(Layer 7) 프록시 대신 애플리케이션 계층 `OpenFeature` 기능 플래그와 역할을 분리하며, `engine/sql_migration_guard.py`는 정규식 기반 정적 검사이므로 동적 `EXECUTE` 문자열과 3단계 축소(`Contract`) 예외는 코드 리뷰로 보완합니다.
- **라이선스**: 본 저장소는 `AGPL-3.0-only` 라이선스를 따릅니다([라이선스 전문 (`LICENSE`)](LICENSE)).
