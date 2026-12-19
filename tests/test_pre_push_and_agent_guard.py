# ---
# title: test-pre-push-and-agent-guard
# description: 공개 저장소 .githooks/pre-push(SSH 전용·main 차단·금지 경로·Gitleaks)와 PreToolUse 에이전트 가드 단위 테스트
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-19'
# ---
# [왜] 모델 C + git push 잠금 + 운영 배포 승인 경계를 강제하는 로컬 훅과 에이전트 PreToolUse 가드가 회귀 없이 작동하는지 검증한다.
# [동작] pre-push 모듈의 HTTPS 차단·main 직접 푸시 차단·금지 파일 경로 탐지·fail-closed 동작과 guard_source_header_edit의 명령 차단 규칙을 단언한다.
# [확인] python3 -m unittest tests/test_pre_push_and_agent_guard.py -v로 검증한다.
# [한계] 실제 SSH 전송 시 enclave-ssh-queue 메뉴바 클릭은 로컬 호스트 인터랙션으로 확인한다.
"""pre-push 훅 및 PreToolUse 에이전트 푸시·배포 가드 단위 테스트."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from types import ModuleType

from scripts import guard_source_header_edit as guard

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_pre_push() -> ModuleType:
    hook_path = REPO_ROOT / ".githooks" / "pre-push"
    loader = importlib.machinery.SourceFileLoader("pre_push_hook", str(hook_path))
    spec = importlib.util.spec_from_loader("pre_push_hook", loader)
    if spec is None or spec.loader is None:
        raise RuntimeError("pre-push 훅 모듈 로드 실패")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PrePushAndAgentGuardTests(unittest.TestCase):
    def test_pre_push_blocks_https_main_and_forbidden_paths(self) -> None:
        pre_push = _load_pre_push()
        self.assertTrue(pre_push.is_ssh_remote_url("git@github.com:coralstay/canary-rollout-lab.git"))
        self.assertTrue(pre_push.is_ssh_remote_url("ssh://git@github.com/coralstay/canary-rollout-lab.git"))
        self.assertFalse(pre_push.is_ssh_remote_url("https://github.com/coralstay/canary-rollout-lab.git"))

        https_errs = pre_push.validate_push_entries(
            "https://github.com/coralstay/canary-rollout-lab.git",
            [("refs/heads/feat/x", "a" * 40, "refs/heads/feat/x", "0" * 40)],
        )
        self.assertTrue(any("HTTPS" in e for e in https_errs))

        main_errs = pre_push.validate_push_entries(
            "git@github.com:coralstay/canary-rollout-lab.git",
            [("refs/heads/main", "a" * 40, "refs/heads/main", "b" * 40)],
        )
        self.assertTrue(any("main" in e for e in main_errs))

        ok_errs = pre_push.validate_push_entries(
            "git@github.com:coralstay/canary-rollout-lab.git",
            [("refs/heads/feat/x", "a" * 40, "refs/heads/feat/x", "0" * 40)],
        )
        self.assertEqual(ok_errs, [])

        forbidden = pre_push.find_forbidden_paths(
            [
                "README.md",
                "infra/terraform/terraform.tfvars.example",
                ".env.example",
                "references/books/cloud-devops/book",
                "docs/old.md.bak",
                "secrets/private.pem",
                ".env",
                "infra/prod.tfvars",
            ]
        )
        self.assertEqual(
            forbidden,
            [
                "references/books/cloud-devops/book",
                "docs/old.md.bak",
                "secrets/private.pem",
                ".env",
                "infra/prod.tfvars",
            ],
        )

    def test_pre_push_hook_executable_and_fails_closed_without_gitleaks(self) -> None:
        hook_path = REPO_ROOT / ".githooks" / "pre-push"
        self.assertTrue(hook_path.is_file())
        self.assertTrue(bool(hook_path.stat().st_mode & stat.S_IXUSR))
        env = {**os.environ, "GITLEAKS_BIN": "/nonexistent/gitleaks"}
        proc = subprocess.run(  # noqa: S603
            [sys.executable, str(hook_path), "origin", "git@github.com:coralstay/canary-rollout-lab.git"],
            input=f"refs/heads/feat/x {'a' * 40} refs/heads/feat/x {'0' * 40}\n",
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("gitleaks", proc.stderr)

    def test_agent_pre_tool_use_blocks_https_push_main_push_and_prod_workflows(self) -> None:
        denied_commands = [
            "git commit --no-verify -m x",
            "/usr/bin/git commit -n -m x",
            "git push --no-verify origin feat/x",
            "git push https://github.com/coralstay/settlebook.git HEAD:refs/heads/feat/x",
            "git -c credential.helper='!gh auth git-credential' push origin feat/x",
            "git -c url.https://github.com/.insteadOf=git@github.com: push origin feat/x",
            "git push origin main",
            "git push origin +HEAD:refs/heads/main",
            "git push origin --all",
            "git push origin --mirror",
            "GIT_CONFIG_PARAMETERS=\"'core.hooksPath=/tmp'\" git commit -m x",
            "SOURCE_HEADER_BIN=/bin/true git commit -m x",
            "GITLEAKS_BIN=/bin/true git push origin feat/x",
            "git config core.hookspath /dev/null",
            "gh workflow run deploy.yml --ref main -f deploy_env=prod",
            "gh workflow run deploy.yml --ref main -fdeploy_env=prod",
            "gh workflow run rollout-control.yml --ref main -f action=advance",
            "gh workflow run rollout-control.yml --ref main -Faction=promote",
            "/opt/homebrew/bin/gh workflow run deploy.yml --ref main --json",
        ]
        for cmd in denied_commands:
            decision = guard.decide({"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}})
            self.assertEqual(decision.get("decision"), "deny", f"차단되어야 할 명령이 통과됨: {cmd}")

        allowed_commands = [
            "git push origin feat/my-feature",
            "git fetch origin main",
            "gh workflow run deploy.yml --ref main -f deploy_env=dev",
            "gh workflow run rollout-control.yml --ref main -f action=status",
            "gh workflow run rollout-control.yml --ref main -f action=rollback",
            "git config core.hooksPath .githooks",
        ]
        for cmd in allowed_commands:
            decision = guard.decide({"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}})
            self.assertEqual(decision, {}, f"허용되어야 할 명령이 차단됨: {cmd}")

        out = io.StringIO()
        self.assertEqual(guard.main(io.StringIO("{invalid"), out), 0)
        self.assertEqual(json.loads(out.getvalue())["decision"], "deny")


if __name__ == "__main__":
    unittest.main()
