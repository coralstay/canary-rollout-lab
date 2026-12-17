---
title: canary-rollout-scenarios-index
description: 카나리·단계적 롤아웃 14대 실전 배포·실험 시나리오 마스터 인덱스 및 도서·공식 문서·테스트 매핑
authors: [coralstay]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-17'
updated_date: '2026-12-17'
---
<!--
[왜] 카나리·롤아웃 배포에서 실제로 장애를 일으키는 14가지 시나리오를 이론이 아닌 도서·공식 문서·실행 테스트·실제 서비스(media-orchestrator, settlebook) 코드와 1:1 연결한다.
[동작] S01~S14 전체 시나리오의 위험, 해법, 근거 출처(freeride 도서·공식 문서·오픈소스), 검증 테스트 경로를 표로 정리한다.
[확인] python3 -m unittest discover -s tests -v 실행으로 S01~S14 전 시나리오 시뮬레이션 통과 여부를 확인한다.
[한계] Google Cloud Run v2 서버리스(월 $10 예산 경계) 기준이며, 별도 로드밸런서 기반 HTTP 헤더 라우팅이나 Istio 서비스 메시는 범위 외 확장 경로로만 기술한다.
-->

# 14대 카나리·롤아웃 배포 시나리오 마스터 인덱스

각 시나리오는 `references/MANIFEST.md`에 연결된 **보유 도서(`freeride`)·공식 문서·오픈소스 구현(`argo-rollouts`, `flagger`, `kayenta`, `flyway`)**을 근거로 설계되었으며, `tests/scenarios/`에 1:1 실행 가능한 시뮬레이션 테스트를 갖추고 있습니다.

## 전체 매트릭스 (`S01 ~ S14`)

| ID | 분류 | 시나리오 | 상세 문서 | 핵심 제어 구현 | 1:1 시뮬레이션 테스트 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **S01** | 판정·통계 | 저트래픽 표본 부족(0건 거짓 성공 / 1건 오탐 롤백) | [S01~S04](./S01_S04_STATISTICAL_AND_SOAK.md#s01) | `evaluate_canary_health()` `INCONCLUSIVE` 차단 | `tests/scenarios/test_s01_s04_statistical_and_soak.py` |
| **S02** | 판정·통계 | 외부 장애·시간대 변동에 의한 절대 임계치 오탐/미탐 | [S01~S04](./S01_S04_STATISTICAL_AND_SOAK.md#s02) | `stable` vs `canary` 동일 시간창 상대 대조 | `tests/scenarios/test_s01_s04_statistical_and_soak.py` |
| **S03** | 판정·통계 | 콜드 스타트 지연 왜곡 (`settlebook-api` 최대 28초) | [S01~S04](./S01_S04_STATISTICAL_AND_SOAK.md#s03) | `0%` 태그 주소 워밍업·사전 검수 후 계측 분리 | `tests/scenarios/test_s01_s04_statistical_and_soak.py` |
| **S04** | 판정·통계 | 장기 침지 관찰(Soak Time) 중 메모리·연결 풀 누수 | [S01~S04](./S01_S04_STATISTICAL_AND_SOAK.md#s04) | `30초` 즉시 관찰 + `30분` 워치독 자동 롤백 | `tests/scenarios/test_s01_s04_statistical_and_soak.py` |
| **S05** | 데이터·상태 | `Flyway` 파괴적 스키마 변경으로 구 리비전 90%+ 장애 | [S05~S09](./S05_S09_STATE_DATA_AND_TIERS.md#s05) | `engine/sql_migration_guard.py` 정적 차단 | `tests/scenarios/test_s05_s09_state_data_and_tiers.py` |
| **S06** | 데이터·상태 | 롤백 후 구 리비전 재기동 시 `Flyway` 미래 버전 검증 실패 | [S05~S09](./S05_S09_STATE_DATA_AND_TIERS.md#s06) | `ignore-migration-patterns=*:future` 강제 검사 | `tests/scenarios/test_s05_s09_state_data_and_tiers.py` |
| **S07** | 데이터·상태 | 다중 서비스(`web→api→simulator`) 동시 분할 시 버전 엇갈림 | [S05~S09](./S05_S09_STATE_DATA_AND_TIERS.md#s07) | `_verify_prior_tiers_clean()` 계층 순차 강제 | `tests/scenarios/test_s05_s09_state_data_and_tiers.py` |
| **S08** | 데이터·상태 | 컨테이너 로컬 `/tmp` SQLite 상태 분열 (`media-orchestrator` 404) | [S05~S09](./S05_S09_STATE_DATA_AND_TIERS.md#s08) | Google Cloud Storage 작업 상태 공유 + `--session-affinity` | `tests/scenarios/test_s05_s09_state_data_and_tiers.py` |
| **S09** | 데이터·상태 | `Next.js` 정적 청크 404 및 직렬화·토큰 역직렬화 불일치 | [S05~S09](./S05_S09_STATE_DATA_AND_TIERS.md#s09) | `--session-affinity` + 하위 호환 계약 + 기능 플래그 분리 | `tests/scenarios/test_s05_s09_state_data_and_tiers.py` |
| **S10** | 파이프라인 | 카나리 진행 중 중복 배포로 `stable` 롤백 기준점 오염 | [S10~S14](./S10_S14_PIPELINE_INFRA_AND_RECOVERY.md#s10) | `stable` 태그 고정 + 잔여 카나리 `0%` 강제 | `tests/scenarios/test_s10_s14_pipeline_infra_recovery.py` |
| **S11** | 파이프라인 | 워크플로 강제 취소·타임아웃으로 반쪽 트래픽 좀비 방치 | [S10~S14](./S10_S14_PIPELINE_INFRA_AND_RECOVERY.md#s11) | `BaseException` 종료 자동 복구 + 워치독 만료 감지 | `tests/scenarios/test_s10_s14_pipeline_infra_recovery.py` |
| **S12** | 인프라 | `terraform apply`가 카나리/롤백 트래픽을 100%로 덮어씀 | [S10~S14](./S10_S14_PIPELINE_INFRA_AND_RECOVERY.md#s12) | `lifecycle.ignore_changes` `traffic` 보호 계약 | `tests/scenarios/test_s10_s14_pipeline_infra_recovery.py` |
| **S13** | 운영 격리 | 합성 프로브의 금융 원장 오염 & 비동기 스케줄러 카나리 유출 | [S10~S14](./S10_S14_PIPELINE_INFRA_AND_RECOVERY.md#s13) | `ProbeTarget.validate()` 읽기 전용 강제 + 스케줄러 `stable` 고정 | `tests/scenarios/test_s10_s14_pipeline_infra_recovery.py` |
| **S14** | 사후 복구 | 100% 승격 후 논리·화면 장애 및 이미지 태그 변조 위험 | [S10~S14](./S10_S14_PIPELINE_INFRA_AND_RECOVERY.md#s14) | `@sha256:` 강제 + 10~20초 비상 수동 롤백(`prev-stable=100`) | `tests/scenarios/test_s10_s14_pipeline_infra_recovery.py` |

## 기본 단계 및 임의 비율 확장
- 기본 카나리 단계: **`1% → 5% → 25% → 50% → 100%`** (`default_steps = [1, 5, 25, 50]`)
- 실행 시 `--steps 10,50` 또는 `--steps 5,25,50`처럼 임의 오름차순 정수 배열(`1~99`)로 즉시 변경할 수 있습니다.
