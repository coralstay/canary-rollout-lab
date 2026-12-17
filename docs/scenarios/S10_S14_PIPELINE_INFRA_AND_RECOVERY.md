---
title: scenarios-s10-s14-pipeline-infra-and-recovery
description: S10~S14 중복 배포·좀비 카나리·Terraform 트래픽 보호·원장 비오염·불변 다이제스트 및 10초 비상 수동 롤백 시나리오 정본
authors: [coralstay]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-17'
updated_date: '2026-12-17'
---
<!--
[왜] 통계 판정과 데이터베이스가 완벽해도 파이프라인 동시성 충돌, 워크플로 취소, Terraform 트래픽 덮어쓰기, 사후 복구 지연이 뚫리면 실제 운영에서 롤백 불능 사고가 발생한다.
[동작] S10~S14 각 운영·인프라 사고 시나리오의 방어 규칙과 적용 경계·향후 대규모 트래픽 확장 경로를 정의한다.
[확인] tests/scenarios/test_s10_s14_pipeline_infra_recovery.py와 각 서비스 저장소 워크플로·Terraform 계약 테스트로 검증한다.
[한계] 월 $10 예산 경계 밖의 상시 L7 프록시·Cloud Load Balancer 기반 HTTP 헤더 라우팅은 확장 경로로만 남긴다.
-->

# S10 ~ S14: 파이프라인 · 인프라 · 운영 격리 · 비상 복구

---

## S10. 카나리 진행 중 중복 배포로 `stable` 롤백 기준점 오염 {#s10}

- **근거 출처**:
  - 도서: `Building-Secuire-And-Reliable-System`, `이펙티브-데브옵스-2nd`, `실용주의-프로그래머`
  - 공식 문서: `gcp/cloud-run-managing-revisions.html`, `platform/github-actions-environments.html`
- **문제 상황**:
  - `5%` 카나리가 열려 있는 상태에서 두 번째 배포를 실행하고 직전 리비전을 단순히 `latestReadyRevision`으로 잡으면, 검증 안 된 깨진 1차 카나리가 롤백 기준점으로 덮어씌워집니다.
- **해법**:
  1. GitHub Actions에서 서비스 단위 `concurrency` 잠금을 공유합니다(`deploy-release.yml`과 `rollout-control.yml`이 동일 그룹 `rollout-<app>` 사용).
  2. 현재 100% 운영 리비전에 명시적 `stable` 태그를 고정합니다.
  3. `start` 진입 시 `snap.canary_percent() > 0`이면 신규 카나리 시작을 즉시 거부합니다.

---

## S11. 워크플로 강제 취소 · 타임아웃으로 반쪽 트래픽 좀비 방치 {#s11}

- **근거 출처**:
  - 도서: `Building-Secuire-And-Reliable-System`, `이펙티브-데브옵스-2nd`
  - 공식 문서: `gcp/cloud-run-rollouts-rollbacks-traffic-migration.html`
- **문제 상황**:
  - 관찰 창 도중 GitHub Actions 작업이 취소되거나 네트워크 오류로 종료되면 서비스가 `5%/95%` 반쪽 상태로 무기한 방치됩니다.
- **해법**:
  1. `RolloutController.start()`·`advance()` 내부 `try ... except BaseException:`에서 예외·취소 발생 시 즉시 `_abort_to_stable()`로 `stable=100` 복구합니다.
  2. GitHub Actions 워크플로에 `if: failure() || cancelled()` 종료 안전망을 두고, 워치독(`observe`)에서 `max_canary_age_hours`(기본 24시간) 초과 장기 방치 카나리를 탐지·경고 또는 자동 롤백합니다.

---

## S12. `terraform apply` 실행 시 카나리 · 롤백 트래픽 100% 강제 덮어쓰기 {#s12}

- **근거 출처**:
  - 도서: `Fundermentals-of-Software-Architecture`, `The-Kubernetes-book-2023-Edition`
  - 공식 문서·오픈소스: `gcp/cloud-run-best-practices.html`, `oss-src/terraform`
- **문제 상황**:
  - 기존 `media-orchestrator/deploy/gcp/main.tf`와 `settlebook/infra/terraform/cloudrun.tf`는 `lifecycle.ignore_changes`에 `image`와 `scaling`만 있고 **`traffic`이 빠져 있었습니다**. 카나리 `5%` 진행 중이나 비상 롤백 직후 `terraform apply`를 실행하면 Cloud Run 트래픽이 즉시 `100% latest`로 되돌아가 장애 리비전이 재노출됩니다.
- **해법**:
  - 모든 Cloud Run v2 Terraform 리소스의 `lifecycle.ignore_changes`에 `traffic`을 필수 추가하고, 지속적 통합 계약 테스트에서 이를 강제 검증합니다.

---

## S13. 합성 프로브의 금융 원장 오염 & 비동기 스케줄러 카나리 유출 {#s13}

- **근거 출처**:
  - 도서: `소프트웨어-아키텍처-The-Hard-Parts`, `Design-Patterns-for-Cloud-Native-Application`, `HTTP-완벽-가이드`
  - 공식 문서: `gcp/cloud-deploy-verify.html`
- **문제 상황**:
  - `settlebook`처럼 복식부기 금융 원장이 있는 서비스에 합성 프로브가 쓰기(`POST`/`PUT`/`DELETE`) 요청을 보내면 운영 원장 데이터가 오염됩니다.
  - 또한 Cloud Scheduler(`settlebook-outbox-relay` 등)가 기본 서비스 주소를 호출하면 HTTP 카나리 비율과 무관하게 비동기 배치가 카나리로 유출될 수 있습니다.
- **해법**:
  1. `ProbeTarget.validate()`가 합성 프로브 메서드를 **읽기 전용(`GET`/`HEAD`)으로만 강제**해 쓰기 프로브 설정 자체를 차단합니다.
  2. 비동기 스케줄러 호출 대상은 기본 주소 대신 명시적 **`https://stable---...` 태그 주소**에 고정해 100% 승격 전까지 비동기 작업이 카나리로 새지 않도록 격리합니다.

---

## S14. 100% 승격 완료 후 사후 장애 & 이미지 태그 변조 위험 {#s14}

- **근거 출처**:
  - 도서: `Docker-Deep-Dive`, `Building-Secuire-And-Reliable-System`, `실용주의-프로그래머`
  - 공식 문서: `sre/sre-book-release-engineering.html`, `patterns/fowler-canary-release.html`, `patterns/fowler-feature-toggles.html`
- **문제 상황**:
  - `:commit-sha` 태그 기반 배포는 레지스트리 재푸시 시 이미지 변조 여지가 남습니다.
  - 또한 `100%` 승격이 끝난 뒤 1시간 뒤에 화면 깨짐·정산 로직 오류 같은 비기계적 장애가 발견되면, `git revert` → 지속적 통합 → 재빌드까지 15~25분 동안 서비스 장애가 이어집니다.
- **해법**:
  1. `validate_image_reference()`가 운영 배포에서 **불변 다이제스트(`@sha256:64자리`)**를 필수 강제합니다.
  2. `100%` 승격 시 직전 정상 리비전에 **`prev-stable` 태그를 원자적으로 보존**합니다.
  3. 승격 직후 사후 프로브가 실패하면 즉시 `prev-stable`로 자동 복구합니다(기존 `settlebook` `deploy-cloudrun.yml` 누락 결함 해소).
  4. 승격 완료 후 사후 장애 발생 시에는 빌드 파이프라인과 분리된 `rollout-control.yml`에서 `action=rollback` 1번 클릭으로 **빌드 없이 10~20초 만에 `prev-stable=100`으로 즉시 복구**합니다.

---

## 적용 경계와 향후 대규모 확장 경로

- **현재 경계 (`$0/월` 추가 비용)**: Google Cloud Run v2 네이티브 정수 분할(`1~100%`), Cloud Monitoring v3 무료 할당량, GitHub Actions 3분할 워크플로(`deploy-release` / `rollout-control` / `canary-watchdog`), 서버 주도 기능 플래그 조합.
- **트래픽이 초당 수백 건 이상으로 커질 때의 확장 경로**:
  1. Cloud Load Balancer + Envoy / Gateway API 앞단 도입 시 HTTP 헤더(`X-Canary`)·테넌트 ID 일관 해싱 기반 결정적 코호트 라우팅 추가.
  2. 트래픽 모수가 충분해지면 `evaluate_canary_health()`에 Mann-Whitney U 비모수 검정(`scipy`/`oss-src/kayenta` 참고) 플러그인 연결.
