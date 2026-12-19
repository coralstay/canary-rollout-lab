---
title: scenarios-s01-s04-statistical-and-soak
description: S01~S04 트래픽 통계 판정·베이스라인 대조·콜드 스타트 분리·장기 침지 관찰(워치독) 시나리오 정본
authors: [coralstay]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-17'
updated_date: '2026-12-19'
---
<!--
[왜] 단순 고정 임계치(예: 5xx > 1%)나 짧은 관찰 창만으로는 저트래픽 거짓 성공, 외부 장애 오탐 롤백, 콜드 스타트 왜곡, 장기 누수를 막을 수 없다.
[동작] S01~S04 각 시나리오의 재현 조건, 근거 출처(A/B 테스트·SRE Workbook·Kayenta·Prometheus), 엔진 구현 규칙, 실험 검증 기준을 정의한다.
[확인] tests/scenarios/test_s01_s04_statistical_and_soak.py 단위·시뮬레이션 테스트로 4개 시나리오를 결정적으로 재현한다.
[한계] Cloud Monitoring 지표 전파 지연(통상 30~60초) 때문에 초 단위 이상 감지는 합성 프로브와 병행해 보완한다.
-->

# S01 ~ S04: 통계 판정 · 베이스라인 대조 · 콜드 스타트 · 장기 관찰

---

## S01. 저트래픽 표본 부족 — 0건 거짓 성공 & 1건 오탐 롤백 {#s01}

- **근거 출처**:
  - 도서: `A_B-테스트`(검정력·최소 표본 크기·단계별 램프업), `데브옵스-엔지니어를-위한-실전-관찰-가능성-엔지니어링`
  - 공식 문서: `sre/sre-workbook-canarying-releases.html`, `gcp/cloud-run-monitoring.html`
- **문제 상황**:
  - `min_instance_count = 0` 서버리스 환경에서 `1%` 카나리를 5분 열어 두었을 때 실제 사용자 요청이 `0건`이면 오류율이 `0.0%`로 계산되어 깨진 리비전이 그대로 승격됩니다.
  - 반대로 요청이 1건만 들어왔는데 일시적 네트워크 끊김이 나면 오류율 `100%`로 거짓 롤백이 발생합니다.
- **해법 (`engine/canary_rollout.py`)**:
  1. `total_canary_samples = canary.requests + synthetic.total < min_canary_requests`이면 **`INCONCLUSIVE`**를 반환합니다.
  2. `INCONCLUSIVE` 상태에서는 `should_rollback = False`(오탐 롤백 방지)이면서 **`can_advance = False`(맹목 승격 차단)**로 동작합니다.
  3. 저트래픽 구간에서는 읽기 전용 합성 프로브(`synthetic_probe_rounds`)가 최소 표본을 채우도록 보강합니다.

---

## S02. 외부 장애 · 시간대 변동에 의한 절대 임계치 오탐/미탐 {#s02}

- **근거 출처**:
  - 도서: `A_B-테스트`(대조군 동시 비교), `Building-Secuire-And-Reliable-System`, `프로메테우스-오픈소스-모니터링-시스템`
  - 공식 문서·오픈소스: `sre/sre-workbook-canarying-releases.html`, `oss-src/kayenta` (Google + Netflix 자동 카나리 분석)
- **문제 상황**:
  - **오탐(False Positive)**: 외부 결제 시뮬레이터나 클라우드 네트워크가 잠깐 느려져 `stable`도 `5xx 4%`, `canary`도 `5xx 4%`일 때, 절대 임계치(`5xx > 2%`)만 보면 카나리 잘못이 아닌데도 롤백합니다.
  - **미탐(False Negative)**: `stable`의 `p95` 지연이 `80ms`인데 `canary`가 `400ms`(5배 악화)로 느려졌을 때, 절대 상한(`3000ms`)만 보면 심각한 성능 퇴행을 통과시킵니다.
- **해법 (`evaluate_canary_health()`)**:
  - **동일 시간창 `stable` vs `canary` 상대 대조**를 기본 판정으로 사용합니다.
  - 베이스라인 표본이 충분할 때(`baseline.requests >= min_baseline_requests`):
    - **오탐 억제**: `canary.error_rate > max_error_rate`라도 `canary.error_rate - baseline.error_rate <= max_error_rate_delta`이고 긴급 중단 상한(`hard_abort_error_rate`) 이내면 동반 외부 장애로 판정해 오탐 롤백을 억제합니다.
    - **상대 퇴행 탐지**: `canary.error_rate - baseline.error_rate > max_error_rate_delta` 또는 `canary.p95 / baseline.p95 > max_p95_ratio_vs_baseline`(최소 절대 기준 `min_regression_p95_ms` 이상)이면 즉시 `FAIL` 및 자동 롤백합니다.

---

## S03. 콜드 스타트 지연 왜곡 (`settlebook-api` Java 25 최대 28초) {#s03}

- **근거 출처**:
  - 도서: `Cloud-Native`, `Apache-Jmenter-오픈소스로-대용량-웹-서비스-성능-테스트하기`
  - 공식 문서: `gcp/cloud-run-healthchecks.html`, `gcp/cloud-run-best-practices.html`
- **문제 상황**:
  - `settlebook-api`(Java 25 Spring Boot + Flyway + Cloud SQL)는 실측 콜드 스타트가 최대 `27.6초`까지 소요됩니다.
  - 카나리 `1%`를 열자마자 첫 요청의 콜드 스타트 지연이 관찰 창 `p95`에 섞이면 정상 리비전도 지연 임계치 초과로 오탐 롤백됩니다.
- **해법 (`RolloutController.start()`)**:
  - 트래픽을 `1%`라도 열기 전에 `--no-traffic --tag=canary` 리비전의 태그 전용 주소(`https://canary---...`)에 `warmup_requests`회 사전 워밍업 + `acceptance_command` 검수를 먼저 실행합니다.
  - 워밍업에서 실패하면 외부 트래픽 0% 상태에서 `canary` 태그만 제거하고 종료합니다.
  - Cloud Monitoring 관찰 창(`window_start`)은 트래픽 전환 직후부터 별도로 시작해 콜드 스타트 구간과 분리합니다.
  - `observe()` / `advance()`에서 스케일-투-제로 단일 콜드 스타트 1~2건이 Cloud Monitoring 60초 버킷에 겹쳐 `p95`만 튀는 경우, 5가지 안전 불변식(`5xx == 0`, `instance_crashes == 0`, 웜 합성 프로브 `total > 0 · failed == 0 · p95 <= max_p95_ms`, `0 < p50 <= max_p95_ms * 0.25`, 표본 상한: 활성 기준선 `< 30` / 유휴 기준선 `< 100`)이 모두 참일 때만 오탐 롤백을 억제합니다.

---

## S04. 장기 침지 관찰(Soak Time) 중 메모리 · 연결 풀 누수 {#s04}

- **근거 출처**:
  - 도서: `Building-Secuire-And-Reliable-System`, `The-Art-Of-Scalability`, `오라클-성능-고도화-원리와-해법-아키텍처-및-트랜잭션-동시성제어`
  - 공식 문서·오픈소스: `sre/sre-workbook-alerting-on-slos.html`, `oss-src/flagger`
- **문제 상황**:
  - HikariCP 연결 풀 누수, `1Gi` 힙 메모리 점진 증가, 특정 시간대 배치 충돌은 배포 직후 2분 안에 드러나지 않고 30분~수 시간 뒤에 `5xx`·인스턴스 크래시로 터집니다.
  - 그렇다고 단일 GitHub Actions 작업을 6시간 `sleep`으로 잡아 두면 실행 시간 제한과 좀비 리스크가 발생합니다.
- **해법 (2중 감시 구조)**:
  1. **즉시 집중 관찰**: `start` 및 `advance` 직후 `soak_seconds`(기본 120초) 동안 `30초` 간격으로 폴링해 초기 결함을 30초 내 차단.
  2. **분리형 워치독 (`canary-watchdog.yml`)**: `observe` 명령을 30분 주기로 실행합니다. 활성 카나리가 없으면 Cloud Run 트래픽만 1회 조회하고 3초 만에 종료하며, 활성 카나리가 있으면 최근 15분 `stable` vs `canary` 지표를 판정해 이상 시 사람 개입 없이 즉시 `stable=100`으로 자동 롤백합니다.
