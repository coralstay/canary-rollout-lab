---
title: agentic-push-ci-cd-governance
description: 공개(PUBLIC) GitHub 저장소에서 에이전틱 프로그래밍 시 코드 공개(git push)·지속적 통합(CI)·지속적 배포(CD)·기능 플래그를 통제하는 4경계 거버넌스(모델 C + 푸시 클릭 잠금 + GitHub Environments 사람 승인)
authors: [coralstay]
license: AGPL-3.0-only
status: draft
created_date: '2026-12-17'
updated_date: '2026-12-17'
---
<!--
[왜] 공개 저장소에서는 git push 순간 이미 코드가 전 세계에 노출되며, 코딩 에이전트가 HTTPS 토큰이나 CLI로 푸시·운영 배포를 무단 관통할 위험이 있으므로 4개 경계를 기술적으로 잠가야 한다.
[동작] 모델 C(개발 반자율형) + SSH 전용 git push 클릭 잠금(enclave-ssh-queue) + GitHub Environments(production 필수 승인자)의 역할 분담과 3겹 강제 장치를 정의한다.
[확인] tests/test_pre_push_and_agent_guard.py, media-orchestrator·settlebook 워크플로 계약 테스트, 실제 GitHub Environments protection_rules 조회로 검증한다.
[한계] 로컬 훅은 개발자 머신에서 `make hooks`로 활성화해야 작동하며, 원격 GitHub 서버 측 브랜치 보호·Environments가 최종 최후 방어선을 담당한다.
-->

# 에이전틱 프로그래밍 4경계 거버넌스 (공개 저장소 · 모델 C + 푸시 잠금)

## 1. 네 경계의 정확한 순서와 역할

```text
[로컬 작업공간 (비공개)]
   │  • 에이전트 자율: 코드 작성, 단위 테스트, 정적 분석, AI 전용 키(ai-*) 서명 커밋
   │
   ├── 🚧 경계 1: git push (코드 공개 발생 시점!) ── [잠금: pre-push + SSH 클릭 승인]
   │      • .githooks/pre-push: HTTPS 우회 차단, main 직접 푸시 차단, 금지 경로 차단, Gitleaks 스캔
   │      • enclave-ssh-queue(github-auth, toggle-click): 사람이 Touch ID 토글 + 클릭으로 푸시 승인
   ▼
[원격 단기 브랜치 & 풀 리퀘스트 (공개 · 미통합)]
   │
   ├── 🚧 경계 2: 지속적 통합(CI) ── [기계 판정 + 모델 C 자동 병합 허용]
   │      • 필수 검사(8~9종) · 서명 커밋 · 선형 이력 · enforce_admins: true
   ▼
[main 브랜치 (공개 · 배포 가능 정본, 운영 서버 미반영)]
   │
   ├── 🚧 경계 3: 지속적 배포(CD) ── [GitHub Environments 서버 측 물리 분리]
   │      • development (dev 0% 프리뷰): 대기 없이 실행 (외부 운영 트래픽 0%)
   │      • production (prod 카나리 1% · advance · promote):
   │          ★ Required reviewers: coralstay, can_admins_bypass: false, main 전용
   │          ★ 사람이 GitHub 웹/모바일에서 [Approve and deploy] 클릭 전까지 물리 정지!
   │      • production-rollback (비상 수동 롤백): 대기 없이 10~20초 즉시 실행 (main 전용)
   ▼
[운영 서버 100% + 기능 플래그(Feature Flag)]
   • 코드 배포(Deploy)와 사용자 기능 공개(Release) 분리
```

## 2. 3겹 기술적 강제 장치

| 계층 | 장치 | 차단 대상 |
| :--- | :--- | :--- |
| **1겹 (에이전트 실행 전)** | `.agents/hooks.json` + `scripts/guard_source_header_edit.py` (`PreToolUse`) | 소스 헤더 4절 삭제, `git commit/push --no-verify`, `core.hooksPath` 우회, `HTTPS` 우회 푸시, `main` 직접 푸시, 에이전트의 `deploy_env=prod`·`advance`·`promote` 실행 |
| **2겹 (로컬 Git 반출 직전)** | `.githooks/pre-commit` + `.githooks/pre-push` (`make hooks`) | `source-header --strict` 위반, `HTTPS` 푸시, `main` 직접 푸시, 금지 파일(`references/books`, `*.bak`, `*.pem`, `.env`, `*.pdf`, `*.tfvars`), 발신 커밋 `Gitleaks` 비밀 유출 |
| **3겹 (원격 GitHub 서버)** | 브랜치 보호(`enforce_admins: true`, `required_signatures: true`) + GitHub Environments `production` (`can_admins_bypass: false`, `Required reviewers: coralstay`) | 미검증·미서명 커밋의 `main` 유입 및 사람 승인 없는 모든 운영 트래픽 변경 |
