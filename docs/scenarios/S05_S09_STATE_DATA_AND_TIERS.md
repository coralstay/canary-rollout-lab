---
title: scenarios-s05-s09-state-data-and-tiers
description: S05~S09 데이터베이스 마이그레이션 호환성·다중 서비스 계층 순서·상태 공유·프론트엔드 버전 정합성 시나리오 정본
authors: [coralstay]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-17'
updated_date: '2026-12-17'
---
<!--
[왜] 카나리 진행 중에는 반드시 구 리비전(N)과 신 리비전(N+1)이 동시에 같은 데이터베이스·스토리지·프론트엔드 자산을 공유하므로, 상태·계약 불일치는 1% 카나리라도 100% 전체 장애로 번진다.
[동작] S05~S09 각 시나리오의 실제 발생 경로(settlebook PostgreSQL/Flyway/3계층, media-orchestrator SQLite/GCS)와 정적·런타임 방어 수단을 정의한다.
[확인] tests/scenarios/test_s05_s09_state_data_and_tiers.py와 각 서비스 저장소 지속적 통합 게이트로 검증한다.
[한계] SQL 정적 검사는 일반 DDL 구문을 차단하며, 동적 EXECUTE 문자열 내부 구문은 코드 리뷰로 보완한다.
-->

# S05 ~ S09: 데이터 · 스키마 · 상태 공유 · 다중 서비스 계층 정합성

---

## S05. `Flyway` 파괴적 스키마 변경으로 구 리비전 90%+ 전면 장애 {#s05}

- **근거 출처**:
  - 도서: `데이터-중심-어플리케이션-설계`(롤링 업그레이드·스키마 진화), `소프트웨어-아키텍처-The-Hard-Parts`, `SQL-안티패턴`
  - 공식 문서: `patterns/fowler-parallel-change.html`, `patterns/fowler-evolutionary-database-design.html`
- **문제 상황**:
  - `settlebook-api` 카나리 리비전이 기동하며 `DROP COLUMN`, `DROP TABLE`, `RENAME COLUMN`, `ALTER COLUMN ... TYPE`, `DEFAULT` 없는 `NOT NULL` 컬럼 추가를 실행하면, 트래픽 99%를 처리 중인 `stable` 구 리비전이 즉시 SQL 오류를 일으킵니다.
- **해법 (`engine/sql_migration_guard.py`)**:
  - 모든 스키마 변경은 **확장(Expand) → 전환(Migrate/100% 승격) → 축소(Contract)** 3단계로 나눕니다.
  - 지속적 통합 단계에서 `sql_migration_guard.py`가 파괴적 구문 6종을 정적으로 차단합니다.
  - 구 리비전이 100% 사라진 뒤 실행하는 3단계 축소 릴리스에만 `-- canary-rollout:allow-contract-ddl reason="..."` 명시적 주석과 코드 리뷰로 예외를 허용합니다.

---

## S06. 롤백 후 구 리비전 재기동 시 `Flyway` 미래 버전 검증 실패 {#s06}

- **근거 출처**:
  - 도서: `데이터-중심-어플리케이션-설계`(후방 호환성)
  - 공식 문서·오픈소스: `platform/flyway-ignore-migration-patterns.html`, `oss-src/flyway`
- **문제 상황**:
  - 카나리가 `V6` 확장 마이그레이션을 적용한 뒤 장애로 인해 구 리비전(`V5`까지 보유)으로 롤백했습니다. 이후 Cloud Run이 스케일-투-제로에서 구 리비전을 콜드 스타트하면, Flyway 기본 검증기가 `Detected applied migration not resolved locally: 6` 오류를 던져 **롤백한 구 리비전마저 부팅 실패**에 빠집니다.
- **해법**:
  - `settlebook-api`의 `application.yml`에 `spring.flyway.ignore-migration-patterns: "*:future"`를 필수 적용합니다.
  - `engine/sql_migration_guard.py --spring-config`가 지속적 통합에서 이 설정의 누락을 자동 차단합니다.

---

## S07. 다중 서비스(`web → api → simulator`) 동시 분할 시 버전 엇갈림 {#s07}

- **근거 출처**:
  - 도서: `소프트웨어-아키텍처-The-Hard-Parts`, `모던-API-아키텍처-설계-전략`, `서비스-디자인-패턴`
  - 공식 문서: `sre/sre-workbook-canarying-releases.html`
- **문제 상황**:
  - `settlebook`은 `settlebook-web` → `settlebook-api` → `external-simulator` 3개 Cloud Run 서비스가 연쇄 호출됩니다.
  - 세 서비스를 동시에 10% 분할하면 `신 web → 구 api` 호출이 발생해 신규 엔드포인트 404/계약 오류가 나고, 실제 `신 web → 신 api` 검증 비율은 `1%`로 쪼그라듭니다.
- **해법 (`RolloutController._verify_prior_tiers_clean()`)**:
  - `deploy/rollout.json`에 `tiers`를 하위 의존성부터 상위 게이트웨이 순서로 선언합니다(`external-simulator` → `settlebook-api` → `settlebook-web`).
  - 선행 계층에 미완료 카나리(`canary_percent > 0`)가 남아 있으면 상위 계층의 `start` 실행을 코드 레벨에서 차단합니다.
  - 하위 호환 백엔드를 먼저 `1% → 5% → 25% → 50% → 100%` 승격한 뒤 프론트엔드를 롤아웃합니다.

---

## S08. 컨테이너 로컬 임시 저장소(`/tmp/media_orch.db`) 상태 분열 {#s08}

- **근거 출처**:
  - 도서: `웹-개발자를-위한-대규모-서비스를-지탱하는-기술`, `System-Design-Interview`, `HTTP-완벽-가이드`
  - 공식 문서: `gcp/cloud-run-session-affinity.html`, `gcp/cloud-run-best-practices.html`
- **문제 상황**:
  - `media-orchestrator` 운영 Cloud Run은 월 `$10` 예산 경계 때문에 `MEDIA_ORCH_DATABASE_URL=sqlite:////tmp/media_orch.db`를 사용합니다.
  - 카나리 1%~50% 구간에서는 구·신 컨테이너가 동시에 뜨므로, 신 리비전에 제출한 작업 번호를 다음 폴링 요청이 구 리비전으로 보내면 로컬 `/tmp`에 행이 없어 즉시 `404 Not Found`가 발생합니다.
- **해법**:
  1. `media-orchestrator`가 이미 영구 보관용으로 사용 중인 **Google Cloud Storage 버킷(`MEDIA_ORCH_GCS_BUCKET`)**에 작업 메타데이터 스냅샷(`jobs/{job_id}/job_record.json`)을 함께 기록·조회하는 공유 상태 폴백을 추가합니다(추가 고정 비용 `$0`).
  2. Cloud Run 배포 시 `--session-affinity`를 함께 활성화해 동일 클라이언트 요청의 리비전 일관성을 높입니다.

---

## S09. `Next.js` 정적 청크 404 · JSON/토큰 직렬화 불일치 · 기능 분기 혼재 {#s09}

- **근거 출처**:
  - 도서: `데이터-중심-어플리케이션-설계`, `HTTP-완벽-가이드`, `리팩터링-2판`
  - 공식 문서: `platform/nextjs-self-hosting.html`, `patterns/fowler-feature-toggles.html`, `gcp/cloud-run-session-affinity.html`
- **문제 상황**:
  - 신 리비전 `Next.js` HTML을 받은 브라우저가 다음 정적 JS 청크나 Server Action을 구 리비전으로 요청하면 빌드 해시 불일치로 404가 납니다.
  - 또한 신 리비전이 추가한 JSON 응답 필드나 JWT 클레임을 구 리비전이 거부하면 카나리 도중 오류가 전파됩니다.
- **해법**:
  1. `settlebook-web` 배포 시 `--session-affinity`를 기본 활성화합니다.
  2. 백엔드·프론트엔드 간 직렬화는 알 수 없는 필드를 무시하도록 하위 호환 계약을 유지합니다.
  3. 특정 사용자·화면별 기능 노출 제어는 인프라 트래픽 분할과 혼합하지 않고 기존 **서버 주도 기능 플래그(`/v1/capabilities`, `FeatureGate`)**로 분리합니다.
