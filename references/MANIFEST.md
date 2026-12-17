---
title: references-manifest
description: canary-rollout-lab 14대 배포 시나리오와 카나리·롤아웃 엔진 구현에 참조하는 freeride 도서·공식 문서·오픈소스 목록
authors: [coralstay]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-17'
updated_date: '2026-12-18'
---
<!--
[왜] 카나리·롤아웃 배포 시나리오와 통계 판정·데이터베이스 호환성 규칙의 출처를 도서·공식 문서·표준 오픈소스에 1:1 근거로 연결한다.
[동작] references/manifest.json과 로컬 동기화 상태를 바탕으로 books/·official-docs/·oss-src/ 전체 목록과 재현 명령을 안내한다.
[확인] python3 references/sync_references.py --all --render 실행으로 로컬 심볼릭 링크·다운로드 파일 무결성과 이 문서의 일치 여부를 검증한다.
[한계] 저작권 도서 심볼릭 링크(books/)와 대용량 다운로드·클론(official-docs/, oss-src/)은 공개 저장소 보호를 위해 .gitignore로 제외한다.
-->

# References Manifest (`canary-rollout-lab`)

이 디렉터리(`references/`)의 실데이터(`books/`, `official-docs/`, `oss-src/`)는 공개(`PUBLIC`) GitHub 저장소 보호를 위해 `.gitignore`와 `.source-header.json`에서 제외되어 있으며, 메타데이터([`manifest.json`](./manifest.json))·동기화 스크립트([`sync_references.py`](./sync_references.py))·이 문서(`MANIFEST.md`)만 Git으로 추적합니다.

- **참조 도서·논문 (`books/`)**: 총 **35종** (`~/githubs/freeride/*/contents` 상대 심볼릭 링크)
- **공식 문서 (`official-docs/`)**: 총 **40건** (인터넷 공식 문서 다운로드 30건 + 로컬·오픈소스 문서 심볼릭 링크 10건)
- **오픈소스 참조 엔진 (`oss-src/`)**: 총 **17종** (프로그레시브 딜리버리 얕은 복제 4종 + `freeride/.opensource` 로컬 심볼릭 링크 13종)

## 재현 및 갱신 명령

```bash
# 전체 동기화 (freeride 도서 심볼릭 링크 + 공식 문서 다운로드 + 오픈소스 클론/심볼릭 링크 + MANIFEST 갱신)
python3 references/sync_references.py --all --render

# 오프라인 검증 (로컬 링크·파일 존재 확인만 수행)
python3 references/sync_references.py --verify
```

---

## 1. 보유 도서·논문 심볼릭 링크 (`references/books/`)

### `cloud-devops` (9종)

| 도서 / 논문 | 매핑 시나리오 | 핵심 참고 범위 |
| :--- | :--- | :--- |
| `Building-Secuire-And-Reliable-System` | `S02, S04, S10, S11, S14` | Google SRE 신뢰성·보안 릴리스·롤백·변화 관리 |
| `Cloud-Native` | `S01, S03, S07, S14` | 클라우드 네이티브 배포 패턴·회복 탄력성 |
| `데브옵스-엔지니어를-위한-실전-관찰-가능성-엔지니어링` | `S01, S02, S04` | 관찰 가능성·SLO/SLI·리비전별 고카디널리티 비교 |
| `이펙티브-데브옵스-2nd` | `S10, S11, S14` | 지속적 배포 파이프라인·장애 회고·운영 자동화 |
| `프로메테우스-오픈소스-모니터링-시스템` | `S01, S02, S03, S04` | 에러율·지연시간 백분위수(p95/p99)·경보 설계 |
| `The-Kubernetes-book-2023-Edition` | `S03, S07, S12` | 선언형 롤아웃·헬스 프로브·무중단 전환 |
| `Docker-Deep-Dive` | `S14` | 불변 컨테이너 이미지·다이제스트(@sha256) |
| `aws-비용-최적화` | `S01, S04` | 서버리스 비용 가드레일·스케일-투-제로 통제 |
| `배워서-바로-쓰는-aws-14가지-패턴` | `S07, S10, S14` | 클라우드 트래픽 전환·격리·롤백 아키텍처 패턴 |

### `software-architecture` (8종)

| 도서 / 논문 | 매핑 시나리오 | 핵심 참고 범위 |
| :--- | :--- | :--- |
| `데이터-중심-어플리케이션-설계` | `S05, S06, S08, S09` | 롤링 업그레이드·전방/후방 호환 스키마 진화·직렬화 호환성 |
| `소프트웨어-아키텍처-The-Hard-Parts` | `S05, S07, S13` | 분산 트랜잭션·서비스 간 계약·무중단 진화 |
| `Design-Patterns-for-Cloud-Native-Application` | `S03, S07, S08, S13` | 클라우드 네이티브 서비스 복원력·아웃박스·관측 패턴 |
| `The-Art-Of-Scalability` | `S01, S04, S07` | 확장성 큐브·장애 격리·점진적 릴리스 |
| `Fundermentals-of-Software-Architecture` | `S05, S12` | 아키텍처 피트니스 함수·지속적 거버넌스 |
| `모던-API-아키텍처-설계-전략` | `S07, S09` | API 하위 호환 버전 전략·계약 진화 |
| `웹-개발자를-위한-대규모-서비스를-지탱하는-기술` | `S03, S04, S08` | 부하 급증·상태 공유·캐시 및 트래픽 전환 |
| `System-Design-Interview` | `S01, S07, S08` | 대규모 트래픽 분할·상태 저장소 설계 |

### `handcrafted-python` (3종)

| 도서 / 논문 | 매핑 시나리오 | 핵심 참고 범위 |
| :--- | :--- | :--- |
| `A_B-테스트` | `S01, S02, S04` | 온라인 통제 실험: 1->5->25->50% 램프업, 검정력·최소 표본, 표본 비율 불일치, 가드레일 지표 |
| `통계와-머신러닝-파이썬-코드북` | `S01, S02` | 비모수 통계 검정·분포 비교 및 신뢰구간 |
| `flunt-python` | `S10, S11` | Python 3 표준 라이브러리 프로토콜·안전한 제어기 설계 |

### `databases` (4종)

| 도서 / 논문 | 매핑 시나리오 | 핵심 참고 범위 |
| :--- | :--- | :--- |
| `SQL-안티패턴` | `S05, S06` | 파괴적 스키마 변경 방지·안전한 마이그레이션 |
| `오라클-성능-고도화-원리와-해법-아키텍처-및-트랜잭션-동시성제어` | `S04, S05, S13` | 락 경합·트랜잭션 격리·50% 부하 구간 병목 |
| `실용-SQL` | `S05, S06` | PostgreSQL 데이터 정의어·제약조건 동작 |
| `친절한-SQL-튜닝` | `S04` | 커넥션 풀·인덱스·지연시간 진단 |

### `coding-style-refactoring-principles` (6종)

| 도서 / 논문 | 매핑 시나리오 | 핵심 참고 범위 |
| :--- | :--- | :--- |
| `리팩터링-2판` | `S05, S09` | 브랜치 바이 추상화(Branch by Abstraction)·점진 전환 |
| `레거시코드활용전략` | `S09, S14` | 안전한 변경 이음매(Seam)·특성화 검증 |
| `유닛-테스팅-단위-테스트` | `S01, S10, S11` | 결정적 상태 머신 단위·시뮬레이션 테스트 |
| `서비스-디자인-패턴` | `S07, S09` | 웹 서비스 진화·하위 호환 계약 |
| `Apache-Jmenter-오픈소스로-대용량-웹-서비스-성능-테스트하기` | `S03, S04` | 부하 테스트·p95/p99 꼬리 지연시간 실측 |
| `실용주의-프로그래머` | `S10, S14` | 가역성·방어적 설계·자동화 |

### `networking` (1종)

| 도서 / 논문 | 매핑 시나리오 | 핵심 참고 범위 |
| :--- | :--- | :--- |
| `HTTP-완벽-가이드` | `S08, S09, S13` | HTTP 상태 코드·프록시·세션 어피니티·캐시 및 ETag |

### `research` (2종)

| 도서 / 논문 | 매핑 시나리오 | 핵심 참고 범위 |
| :--- | :--- | :--- |
| `Time, clocks, and the ordering of events in a distributed system` | `S02, S10` | 분산 시스템 이벤트 순서·관찰 창 정합성 |
| `Microsoft Word - sosp067-decandia1` | `S02, S04` | Amazon Dynamo — 99.9 백분위수 서비스 수준 협약 기반 운영 |

### `learning` (2종)

| 도서 / 논문 | 매핑 시나리오 | 핵심 참고 범위 |
| :--- | :--- | :--- |
| `Docs-for-Developers` | `S14` | 실전 런북·시나리오 문서 구조 |
| `개발자를-위한-글쓰기-가이드` | `S14` | 사실·근거 중심 기술 문서 작성 기준 |

---

## 2. 인터넷 공식 문서 스냅샷 (`references/official-docs/`)

| 로컬 경로 | 분류 | 매핑 시나리오 | 원본 URL | 로컬 상태 |
| :--- | :--- | :--- | :--- | :--- |
| `gcp/cloud-run-rollouts-rollbacks-traffic-migration.html` | Google Cloud Run | `S01, S03, S10, S14` | https://cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration | `31,065 B` |
| `gcp/cloud-run-managing-revisions.html` | Google Cloud Run | `S10, S11, S14` | https://cloud.google.com/run/docs/managing/revisions | `16,801 B` |
| `gcp/cloud-run-session-affinity.html` | Google Cloud Run | `S08, S09` | https://cloud.google.com/run/docs/configuring/session-affinity | `7,965 B` |
| `gcp/cloud-run-healthchecks.html` | Google Cloud Run | `S03` | https://cloud.google.com/run/docs/configuring/healthchecks | `62,170 B` |
| `gcp/cloud-run-monitoring.html` | Google Cloud Run | `S01, S02, S04` | https://cloud.google.com/run/docs/monitoring | `6,856 B` |
| `gcp/cloud-run-best-practices.html` | Google Cloud Run | `S03, S08, S12` | https://cloud.google.com/run/docs/tips/general | `23,092 B` |
| `gcp/cloud-monitoring-timeseries-list.html` | Google Cloud Monitoring | `S01, S02, S04` | https://cloud.google.com/monitoring/api/ref_v3/rest/v3/projects.timeSeries/list | `4,163 B` |
| `gcp/cloud-deploy-canary.html` | Google Cloud Deploy | `S01, S02, S10` | https://cloud.google.com/deploy/docs/deployment-strategies/canary | `10,982 B` |
| `gcp/cloud-deploy-verify.html` | Google Cloud Deploy | `S03, S13` | https://cloud.google.com/deploy/docs/verify-deployment | `11,264 B` |
| `sre/sre-book-release-engineering.html` | Google SRE | `S10, S14` | https://sre.google/sre-book/release-engineering/ | `64,388 B` |
| `sre/sre-workbook-canarying-releases.html` | Google SRE | `S01, S02, S03, S04, S07, S14` | https://sre.google/workbook/canarying-releases/ | `80,800 B` |
| `sre/sre-workbook-alerting-on-slos.html` | Google SRE | `S02, S04` | https://sre.google/workbook/alerting-on-slos/ | `88,545 B` |
| `sre/sre-workbook-implementing-slos.html` | Google SRE | `S01, S02` | https://sre.google/workbook/implementing-slos/ | `104,090 B` |
| `patterns/fowler-canary-release.html` | Continuous Delivery Patterns | `S01, S02, S14` | https://martinfowler.com/bliki/CanaryRelease.html | `21,078 B` |
| `patterns/fowler-blue-green-deployment.html` | Continuous Delivery Patterns | `S14` | https://martinfowler.com/bliki/BlueGreenDeployment.html | `17,985 B` |
| `patterns/fowler-parallel-change.html` | Continuous Delivery Patterns | `S05, S06, S07` | https://martinfowler.com/bliki/ParallelChange.html | `22,616 B` |
| `patterns/fowler-feature-toggles.html` | Continuous Delivery Patterns | `S09, S14` | https://martinfowler.com/articles/feature-toggles.html | `79,854 B` |
| `patterns/fowler-evolutionary-database-design.html` | Continuous Delivery Patterns | `S05, S06` | https://martinfowler.com/articles/evodb.html | `87,421 B` |
| `patterns/dora-deployment-automation.html` | DORA | `S10, S14` | https://dora.dev/capabilities/deployment-automation/ | `19,797 B` |
| `patterns/dora-trunk-based-development.html` | DORA | `S10` | https://dora.dev/capabilities/trunk-based-development/ | `20,763 B` |
| `patterns/trunk-based-development.html` | DORA | `S10` | https://trunkbaseddevelopment.com/ | `23,192 B` |
| `platform/flyway-ignore-migration-patterns.html` | Flyway | `S05, S06` | https://documentation.red-gate.com/fd/ignore-migration-patterns-277578916.html | `25,414 B` |
| `platform/github-actions-environments.html` | GitHub Actions | `S10, S11` | https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments | `367,481 B` |
| `platform/nextjs-self-hosting.html` | Next.js | `S09` | https://nextjs.org/docs/app/guides/self-hosting | `701,671 B` |
| `openfeature/specification.html` | CNCF OpenFeature | `S09, S14` | https://openfeature.dev/specification/ | `33,535 B` |
| `openfeature/concepts-provider.html` | CNCF OpenFeature | `S09, S14` | https://openfeature.dev/docs/reference/concepts/provider | `145,498 B` |
| `openfeature/concepts-hooks.html` | CNCF OpenFeature | `S01, S09` | https://openfeature.dev/docs/reference/concepts/hooks | `95,368 B` |
| `openfeature/concepts-evaluation-context.html` | CNCF OpenFeature | `S09` | https://openfeature.dev/docs/reference/concepts/evaluation-context | `72,086 B` |
| `openfeature/sdk-python.html` | CNCF OpenFeature | `S09, S14` | https://openfeature.dev/docs/reference/sdks/server/python | `174,262 B` |
| `openfeature/sdk-java.html` | CNCF OpenFeature | `S09, S14` | https://openfeature.dev/docs/reference/sdks/server/java | `97,792 B` |

### 공식 문서 로컬 심볼릭 링크 (`references/official-docs/`)

| 항목 | 대상 상대 경로 |
| :--- | :--- |
| `freeride-official-docs-index.md` | `../../../freeride/references/OFFICIAL_DOCS_AND_SOURCES.md` |
| `docker-docs` | `../../../freeride/.opensource/docker-docs` |
| `docker-docs-md` | `../../../freeride/cloud-devops/contents/Docker - docs.docker.com.md` |
| `kubernetes-docs-md` | `../../../freeride/cloud-devops/contents/Kubernetes - kubernetes.io.md` |
| `kubernetes-website` | `../../../freeride/.opensource/kubernetes-website` |
| `opentelemetry-specification` | `../../../freeride/.opensource/opentelemetry-specification` |
| `sqlite-doc` | `../../../freeride/.opensource/sqlite-doc` |
| `argo-rollouts-docs` | `../oss-src/argo-rollouts/docs` |
| `flagger-docs` | `../oss-src/flagger/docs` |
| `kayenta-docs` | `../oss-src/kayenta/docs` |

---

## 3. 오픈소스 프로그레시브 딜리버리 · 인프라 참조 (`references/oss-src/`)

### 3-1. 프로그레시브 딜리버리 신규 얕은 복제 (`--depth 1`)

| 저장소 | 원격 URL | 핵심 참고 범위 |
| :--- | :--- | :--- |
| `argo-rollouts` | https://github.com/argoproj/argo-rollouts.git | 카나리 단계·AnalysisRun·자동 롤백 표준 구현 |
| `flagger` | https://github.com/fluxcd/flagger.git | 점진적 트래픽 전환·메트릭 템플릿·웹훅 게이트 |
| `kayenta` | https://github.com/spinnaker/kayenta.git | Google+Netflix 자동 카나리 분석(Mann-Whitney U 통계 판정) |
| `flyway` | https://github.com/flyway/flyway.git | 데이터베이스 마이그레이션 검증 및 ignoreMigrationPatterns 구현 |

### 3-2. `~/githubs/freeride/.opensource` 로컬 심볼릭 링크

`prometheus`, `opentelemetry-specification`, `terraform`, `postgres`, `sqlite`, `next.js`, `spring-boot`, `spring-framework`, `sqlfluff`, `kubernetes`, `cpython`, `scipy`, `statsmodels`
