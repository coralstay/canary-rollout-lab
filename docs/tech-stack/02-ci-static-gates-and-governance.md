---
title: canary-rollout-lab 기술 스택 — 02. 지속적 통합(CI) · 정적 타입·보안 게이트 · 문서 일관성
description: 'GitHub Actions·uv, Ruff·mypy --strict, Gitleaks·actionlint, docsync v2.1·source-header 엄격 검증 계층'
authors: [coralstay, ai-antigravity]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-24'
updated_date: '2026-12-24'
---
<!--
[왜] 02. 지속적 통합(CI) · 정적 타입·보안 게이트 · 문서 일관성 영역의 기술 근거·코드·공식 문서 참조를 고정한다.
[동작] docs/tech-stack/catalog.json에서 영역별 기술 카드를 렌더링한다.
[확인] python3 scripts/generate_tech_stack_docs.py --check 실행으로 1:1 일치를 검증한다.
[한계] 외부 문서 URL 도달 가능성은 오프라인 --check 범위 밖이다.
-->

# 02. 지속적 통합(CI) · 정적 타입·보안 게이트 · 문서 일관성

> 상위 허브: [canary-rollout-lab 기술 스택 추적 허브](README.md) · 단일 정본: [`catalog.json`](catalog.json)

GitHub Actions·uv, Ruff·mypy --strict, Gitleaks·actionlint, docsync v2.1·source-header 엄격 검증 계층

---

## GitHub Actions & uv (Astral) (`ubuntu-24.04 · setup-uv 0.12.9 (SHA pinned)`)

- **분류**: 지속적 통합 · 도구 실행기
- **역할**: SHA 고정 uv 환경에서 정적 린트·엄격 타입 검사·14대 시나리오 테스트를 자동 실행
- **공식 문서 루트**: [https://docs.astral.sh/uv/](https://docs.astral.sh/uv/)
- **오픈소스 · 표준 저장소**: [https://github.com/astral-sh/uv](https://github.com/astral-sh/uv) (`0.12.9`)

### 1. 우리 코드 적용 지점

| 경로 | 적용 내용 |
| :--- | :--- |
| [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) | uvx ruff·mypy strict·unittest·docsync 통합 CI 워크플로 |
| [`Makefile`](../../Makefile) | 로컬 test·lint·branch-protection-check 진입점 |

### 2. 공식 문서 세부 절 · 동작 원리

| 주제 | 공식 문서 | 동작 원리 |
| :--- | :--- | :--- |
| uvx Ephemeral Tool Execution | [링크](https://docs.astral.sh/uv/guides/tools/) | 버전 고정 정적 분석기(ruff·mypy)를 격리 환경에서 재현 실행 |

### 3. 표준 · 오픈소스 고정 참조

| 항목 | 고정 참조 | 근거 |
| :--- | :--- | :--- |
| astral-sh/setup-uv 고정 커밋 37802adc94f3 | [참조](https://github.com/astral-sh/setup-uv/tree/37802adc94f370d6bfd71619e3f0bf239e1f3b78) | CI 워크플로에 고정된 setup-uv 커밋 |

---

## Ruff (Bandit S 포함) & mypy --strict (`ruff 0.14.10 · mypy 2.5.0 --strict`)

- **분류**: 정적 보안 린트 · 엄격 타입 검사
- **역할**: engine·scripts·tests 전 영역에 Ruff 보안 규칙(S)과 mypy --strict 무결성 게이트 강제
- **공식 문서 루트**: [https://mypy.readthedocs.io/en/stable/command_line.html](https://mypy.readthedocs.io/en/stable/command_line.html)
- **오픈소스 · 표준 저장소**: [https://github.com/astral-sh/ruff](https://github.com/astral-sh/ruff) (`0.14.10`)

### 1. 우리 코드 적용 지점

| 경로 | 적용 내용 |
| :--- | :--- |
| [`ruff.toml`](../../ruff.toml) | py311·E/F/W/I/UP/B/S/SIM 정적 린트 규칙 설정 |
| [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) | uvx ruff==0.14.10 및 uvx mypy==2.5.0 --strict CI 게이트 |

### 2. 공식 문서 세부 절 · 동작 원리

| 주제 | 공식 문서 | 동작 원리 |
| :--- | :--- | :--- |
| mypy Strict Mode | [링크](https://mypy.readthedocs.io/en/stable/command_line.html#cmdoption-mypy-strict) | 미선언 타입·암묵적 Any·불완전 함수 시그니처를 빌드 단계에서 차단 |

### 3. 표준 · 오픈소스 고정 참조

| 항목 | 고정 참조 | 근거 |
| :--- | :--- | :--- |
| astral-sh/ruff 0.14.10 태그 | [참조](https://github.com/astral-sh/ruff/releases/tag/0.14.10) | CI 고정 Ruff 버전 |

---

## Gitleaks & actionlint (`gitleaks v3.0.0 · actionlint v1.7.12`)

- **분류**: 비밀 유출 차단 · 워크플로 린트
- **역할**: 전체 커밋 이력 비밀 유출 검사와 GitHub Actions 워크플로 구문·권한 검증을 CI 선행 게이트로 강제
- **공식 문서 루트**: [https://github.com/rhysd/actionlint/blob/main/docs/usage.md](https://github.com/rhysd/actionlint/blob/main/docs/usage.md)
- **오픈소스 · 표준 저장소**: [https://github.com/gitleaks/gitleaks](https://github.com/gitleaks/gitleaks) (`v8.30.1`)

### 1. 우리 코드 적용 지점

| 경로 | 적용 내용 |
| :--- | :--- |
| [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) | Gitleaks 전체 이력 스캔 및 SHA-256 검증 actionlint 실행 |

### 2. 공식 문서 세부 절 · 동작 원리

| 주제 | 공식 문서 | 동작 원리 |
| :--- | :--- | :--- |
| Gitleaks & actionlint Security Gates | [링크](https://github.com/gitleaks/gitleaks) | 자격 증명 유출과 워크플로 스크립트 주입 결함 사전 차단 |

### 3. 표준 · 오픈소스 고정 참조

| 항목 | 고정 참조 | 근거 |
| :--- | :--- | :--- |
| rhysd/actionlint v1.7.12 릴리스 태그 | [참조](https://github.com/rhysd/actionlint/releases/tag/v1.7.12) | CI에서 SHA-256 검증 후 실행하는 actionlint 기준 |

---

## docsync v2.1 & source-header (`docsync v2.1.0 · source-header e3b8c121`)

- **분류**: 문서 일관성 · 4절 주석 정적 게이트
- **역할**: verification_lab 문서 매트릭스·원시 테스트/보안 재파싱 및 전 파일 YAML 4절 주석 강제
- **공식 문서 루트**: [https://github.com/coralstay/docsync](https://github.com/coralstay/docsync)
- **오픈소스 · 표준 저장소**: [https://github.com/coralstay/source-header](https://github.com/coralstay/source-header) (`e3b8c121f6a47f93b2f4fe8f9902bd37998b4c17`)

### 1. 우리 코드 적용 지점

| 경로 | 적용 내용 |
| :--- | :--- |
| [`.docsync.json`](../../.docsync.json) | verification_lab 매니페스트 및 원시 JUnit/Gitleaks 수집기 |
| [`.source-header.json`](../../.source-header.json) | YAML 머리말 및 4절 주석([왜][동작][확인][한계]) 검사 설정 |
| [`scripts/guard_source_header_edit.py`](../../scripts/guard_source_header_edit.py) | 헤더 회귀 차단 가드 스크립트 |

### 2. 공식 문서 세부 절 · 동작 원리

| 주제 | 공식 문서 | 동작 원리 |
| :--- | :--- | :--- |
| docsync & source-header Governance | [링크](https://github.com/coralstay/docsync) | 문서-코드-원시 산출물 3자 불일치를 오프라인 CI에서 차단 |

### 3. 표준 · 오픈소스 고정 참조

| 항목 | 고정 참조 | 근거 |
| :--- | :--- | :--- |
| coralstay/source-header 고정 커밋 e3b8c121 | [참조](https://github.com/coralstay/source-header/tree/e3b8c121f6a47f93b2f4fe8f9902bd37998b4c17) | CI 워크플로에 고정된 source-header 커밋 |
