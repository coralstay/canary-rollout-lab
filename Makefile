# ---
# title: Makefile
# description: canary-rollout-lab 테스트·정적 검사·참조 자료 동기화·브랜치 보호 감사 공통 진입점
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-17'
# ---
.PHONY: help hooks test lint refs-sync refs-verify branch-protection-check

help:
	@echo "사용 가능한 명령:"
	@echo "  make hooks                    - .githooks(pre-commit 소스 헤더 + pre-push 공개·SSH·Gitleaks 잠금) 활성화"
	@echo "  make test                     - S01~S14 시나리오 시뮬레이션 및 전체 단위 테스트 실행"
	@echo "  make lint                     - ruff, mypy, actionlint, source-header 정적 검사"
	@echo "  make refs-sync                - freeride 도서 링크·공식 문서 다운로드·오픈소스 참조 동기화"
	@echo "  make refs-verify              - 로컬 참조 자료 심볼릭 링크 및 다운로드 무결성 확인"
	@echo "  make branch-protection-check  - GitHub main 브랜치 보호 규칙(enforce_admins·서명·필수 검사) 감사"

hooks:
	git config core.hooksPath .githooks

test:
	python3 -m unittest discover -s tests -p "test_*.py" -v

lint:
	ruff check engine tests references/sync_references.py scripts
	mypy --strict engine references/sync_references.py scripts
	actionlint .github/workflows/*.yml
	source-header lint --strict

refs-sync:
	python3 references/sync_references.py --all --render

refs-verify:
	python3 references/sync_references.py --verify

branch-protection-check:
	python3 scripts/check_branch_protection.py
