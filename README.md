---
title: canary-rollout-lab
description: Google Cloud Run v2용 순수 Python 3 카나리·단계적 롤아웃 제어 엔진 및 14대 배포·실험 시나리오 정본 저장소
authors: [coralstay]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-17'
updated_date: '2026-12-19'
---
<!--
[왜] 서비스 저장소(media-orchestrator, settlebook)마다 카나리·롤아웃 로직을 중복 복붙하는 드리프트를 없애고, 보유 도서·공식 문서·표준 오픈소스에 근거한 14대 배포 시나리오와 실행 검증 엔진을 단일 정본 저장소로 운영한다.
[동작] 순수 Python 3 표준 라이브러리 제어 엔진(engine/canary_rollout.py), 파괴적 SQL 차단기(engine/sql_migration_guard.py), 14대 시나리오 문서(docs/scenarios/) 및 1:1 시뮬레이션 테스트(tests/scenarios/)를 제공한다.
[확인] make test(S01~S14 전체 시나리오 시뮬레이션 + 단위 테스트), make lint(ruff·mypy·actionlint·source-header), GitHub Actions 지속적 통합으로 검증한다.
[한계] Google Cloud Run v2와 월 $10 서버리스 예산 경계를 기준으로 설계되었으며, HTTP 헤더 단위 프록시 라우팅은 앱의 서버 주도 기능 플래그와 역할 분리한다.
-->

# canary-rollout-lab

**근거 기반 프롬프팅(`freeride` 도서 35종 · 공식 문서 40건 · 오픈소스 참조 17종)으로 설계하고, 14대 실전 배포·장애 시나리오(`S01~S14`)를 결정적 Python 시뮬레이션으로 검증하는 순수 Python 3 카나리·단계적 롤아웃 제어 엔진 저장소입니다.**

- **적용 대상 서비스**:
  - [`coralstay/media-orchestrator`](https://github.com/coralstay/media-orchestrator) (단일 Cloud Run 게이트웨이 + Google Cloud Storage 작업 상태 공유)
  - [`coralstay/settlebook`](https://github.com/coralstay/settlebook) (3계층 Cloud Run `external-simulator → settlebook-api → settlebook-web` + Cloud SQL PostgreSQL 18 + Flyway)
- **추가 클라우드 고정 비용**: **`$0.00/월`** (Cloud Run v2 네이티브 트래픽 분할 + Cloud Monitoring v3 무료 할당량 + GitHub Actions 3분할 워크플로)
- **외부 Python 패키지 의존성**: **`0개`** (Python 3 표준 라이브러리만으로 로컬·GitHub Actions 동일 실행)

---

## 아키텍처 및 제어 흐름

```mermaid
flowchart LR
    Svc["서비스 저장소<br/>media-orchestrator · settlebook<br/>deploy/rollout.json"] -->|"40자리 불변 커밋 해시 고정 호출"| Engine["canary_rollout.py<br/>start · observe · advance · rollback · status"]
    Svc -->|"PR 정적 게이트 (S05 · S06)"| Guard["sql_migration_guard.py<br/>파괴적 DDL 차단 · Flyway *:future 검사"]
    Engine -->|"트래픽 분할 1% → 5% → 25% → 50%<br/>30분 감시 자동 롤백"| Run["Google Cloud Run v2<br/>추가 고정비 $0.00/월"]
```

## 확정 기술 스택 및 검증 게이트

| 영역 | 구성 |
| :--- | :--- |
| **런타임 · 의존성** | `Python 3` 표준 라이브러리 전용 (외부 패키지 `0개`, 로컬·GitHub Actions 동일 실행) |
| **제어 엔진 · 가드** | `engine/canary_rollout.py`(상태 머신) · `engine/sql_migration_guard.py`(파괴적 DDL 차단) |
| **시나리오 · 품질 게이트** | 단위·계약 테스트 **`23/23 OK`**(`S01~S14` 시나리오 시뮬레이션 15건 + 가드 3건 + 워크플로·참조 계약 5건) · `ruff` · `mypy --strict` · `actionlint` · `source-header --strict` · `docsync check --strict` |

```text
[서비스 저장소: media-orchestrator / settlebook]
  ├── deploy/rollout.json            ← 단계(기본 1,5,25,50), 계층 순서, 읽기 전용 프로브, 임계치 선언
  ├── deploy-release.yml             ← 빌드·Trivy·CycloneDX·SLSA v1.0 → dev 0% 또는 canary start(1%)
  ├── rollout-control.yml            ← 빌드 없이 10~20초 실행: advance / promote / rollback / status
  └── canary-watchdog.yml            ← 카나리 활성 중에만 30분 간격 자동 감시 → 이상 시 stable=100 자동 롤백
          │  (40자리 불변 커밋 해시 고정 호출)
          ▼
[canary-rollout-lab]
  ├── engine/canary_rollout.py       ← start · observe · advance · rollback · status 상태 머신
  ├── engine/sql_migration_guard.py  ← 파괴적 DDL 정적 차단(S05) · Flyway *:future 검사(S06)
  ├── docs/scenarios/                ← 14대 실전 배포 시나리오 정본 (S01 ~ S14)
  ├── tests/scenarios/               ← S01 ~ S14 1:1 실행 가능 장애 주입·자동 롤백 시뮬레이션
  └── references/                    ← 도서 35종 링크 · 공식 문서 40건 · argo-rollouts/flagger/kayenta/flyway
```

## 저장소 구조

```text
canary-rollout-lab/
├── engine/                 # 순수 Python 3 제어 엔진(canary_rollout.py) · SQL 가드(sql_migration_guard.py)
├── docs/                   # 14대 시나리오 정본(scenarios/) · 거버넌스·OpenFeature 명세 · docsync 원장(docsync/)
├── tests/                  # 시나리오 시뮬레이션(scenarios/ 15건) · 푸시/에이전트 가드(3건) · 워크플로/참조 계약(5건)
├── references/             # 도서·공식 문서·오픈소스 매니페스트 및 동기화 도구(sync_references.py)
├── scripts/                # 에이전트·훅 보조 스크립트
├── .github/workflows/      # 지속적 통합(ci.yml: ruff·mypy·actionlint·source-header·docsync·unittest)
└── Makefile                # make test · lint · refs-sync · refs-verify 실행 진입점
```

---

## 주요 문서

- **14대 배포 시나리오 마스터 인덱스**: [`docs/scenarios/README.md`](./docs/scenarios/README.md)
  - [`S01~S04`: 통계 판정 · 베이스라인 대조 · 콜드 스타트 · 장기 관찰](./docs/scenarios/S01_S04_STATISTICAL_AND_SOAK.md)
  - [`S05~S09`: 데이터베이스 마이그레이션 · 다중 계층 · 상태 공유 · 프론트엔드 정합성](./docs/scenarios/S05_S09_STATE_DATA_AND_TIERS.md)
  - [`S10~S14`: 파이프라인 동시성 · 좀비 복구 · Terraform 보호 · 원장 비오염 · 10초 비상 롤백](./docs/scenarios/S10_S14_PIPELINE_INFRA_AND_RECOVERY.md)
- **참조 근거 매니페스트**: [`references/MANIFEST.md`](./references/MANIFEST.md) (`python3 references/sync_references.py --all --render`로 전체 재현)
- **에이전틱 프로그래밍 4경계 거버넌스**: [`docs/AGENTIC_PUSH_CI_CD_GOVERNANCE.md`](./docs/AGENTIC_PUSH_CI_CD_GOVERNANCE.md) (모델 C + SSH `git push` 클릭 잠금 + `production` GitHub Environments 사람 승인 게이트)
- **CNCF OpenFeature 객체지향 피처 플래그**: [`docs/OPENFEATURE_OOP_ARCHITECTURE.md`](./docs/OPENFEATURE_OOP_ARCHITECTURE.md) (인프라 카나리 + 애플리케이션 계층 OpenFeature 표준 2계층 설계)

---

## 빠른 실행

```bash
# 14대 시나리오 전체 시뮬레이션 및 단위 테스트 실행
make test

# 정적 검사(ruff, mypy, actionlint, source-header) 일괄 실행
make lint

# 로컬 참조 자료(도서 링크·공식 문서·오픈소스) 동기화 및 검증
make refs-sync
make refs-verify

# 서비스 저장소 매니페스트 기준 상태 조회 / 단계 전진 / 비상 롤백 예시
python3 engine/canary_rollout.py --manifest ../media-orchestrator/deploy/rollout.json status
python3 engine/canary_rollout.py --manifest ../media-orchestrator/deploy/rollout.json --steps 1,5,25,50 advance
python3 engine/canary_rollout.py --manifest ../media-orchestrator/deploy/rollout.json rollback
```
