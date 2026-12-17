#!/usr/bin/env python3
# ---
# title: check_branch_protection
# description: canary-rollout-lab 저장소 main 브랜치 보호 규칙(enforce_admins·서명·필수 상태 검사)을 GitHub API로 실측 감사하는 스크립트
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-17'
# ---
# [왜] 브랜치 보호 규칙이 우발적으로 완화되거나 관리자 우회(enforce_admins=false)가 열리지 않았는지 기계적으로 감사하기 위함이다.
# [동작] gh api로 coralstay/canary-rollout-lab main 브랜치 보호 설정을 조회해 필수 상태 검사·strict·enforce_admins·required_signatures·선형 이력·강제 푸시/삭제 차단을 판정한다.
# [확인] python3 scripts/check_branch_protection.py 및 tests/test_workflow_and_refs_contract.py로 검증한다.
# [한계] 라이브 GitHub API 호출에는 gh 인증 세션이 필요하다.
"""canary-rollout-lab main 브랜치 보호 감사 도구."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from typing import Any

DEFAULT_REPO = "coralstay/canary-rollout-lab"
DEFAULT_BRANCH = "main"
REQUIRED_CONTEXTS = ("Canary Engine Scenarios & Static Gates",)


def evaluate_protection(payload: dict[str, Any]) -> tuple[bool, list[str]]:
    failures: list[str] = []
    status_checks = payload.get("required_status_checks") or {}
    if status_checks.get("strict") is not True:
        failures.append("required_status_checks.strict != true")
    contexts = set(status_checks.get("contexts") or [])
    missing = [ctx for ctx in REQUIRED_CONTEXTS if ctx not in contexts]
    if missing:
        failures.append(f"필수 상태 검사 누락: {missing}")
    if (payload.get("enforce_admins") or {}).get("enabled") is not True:
        failures.append("enforce_admins.enabled != true")
    if (payload.get("required_signatures") or {}).get("enabled") is not True:
        failures.append("required_signatures.enabled != true")
    if (payload.get("required_linear_history") or {}).get("enabled") is not True:
        failures.append("required_linear_history.enabled != true")
    if (payload.get("allow_force_pushes") or {}).get("enabled") is not False:
        failures.append("allow_force_pushes.enabled != false")
    if (payload.get("allow_deletions") or {}).get("enabled") is not False:
        failures.append("allow_deletions.enabled != false")
    return len(failures) == 0, failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="canary-rollout-lab 브랜치 보호 규칙 감사")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--branch", default=DEFAULT_BRANCH)
    args = parser.parse_args(argv)

    gh_bin = shutil.which("gh") or "gh"
    proc = subprocess.run(  # noqa: S603
        [gh_bin, "api", f"repos/{args.repo}/branches/{args.branch}/protection"],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0:
        print(f"[branch-protection] FAIL: 조회 실패: {proc.stderr.strip()}", file=sys.stderr)
        return 1
    payload = json.loads(proc.stdout)
    passed, failures = evaluate_protection(payload)
    print(
        json.dumps(
            {"repo": args.repo, "branch": args.branch, "passed": passed, "failures": failures},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
