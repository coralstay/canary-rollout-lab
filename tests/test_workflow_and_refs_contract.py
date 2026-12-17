# ---
# title: test-workflow-and-refs-contract
# description: canary-rollout-lab 워크플로 40자리 SHA 고정·Gitleaks·actionlint·참조 매니페스트·브랜치 보호 계약 테스트
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-17'
# ---
# [왜] 배포 제어 엔진 저장소 자체의 공급망 보안(40자리 액션 고정, 비밀 유출 차단, 브랜치 보호 감사)과 참조 매니페스트 정합성을 회귀 없이 보장하기 위함이다.
# [동작] .github/workflows/*.yml의 uses 구문 40자리 SHA 고정, manifest.json 스키마, check_branch_protection 판정 로직을 단위 테스트한다.
# [확인] python3 -m unittest tests/test_workflow_and_refs_contract.py -v로 검증한다.
# [한계] 로컬 참조 심볼릭 링크 존재 여부는 공개 CI 러너에 freeride가 없으므로 manifest.json 구조 검증에 집중한다.
"""canary-rollout-lab 워크플로·참조 매니페스트·브랜치 보호 계약 테스트."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from engine.canary_rollout import build_parser
from scripts.check_branch_protection import REQUIRED_CONTEXTS, evaluate_protection

REPO_ROOT = Path(__file__).resolve().parent.parent
USES_RE = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)", re.MULTILINE)
PINNED_SHA_RE = re.compile(r"^[^@]+@[0-9a-f]{40}$")


class WorkflowAndRefsContractTests(unittest.TestCase):
    def test_all_external_github_actions_pinned_to_40_char_sha(self) -> None:
        workflows = sorted((REPO_ROOT / ".github" / "workflows").glob("*.yml"))
        self.assertGreaterEqual(len(workflows), 1)
        for wf in workflows:
            text = wf.read_text(encoding="utf-8")
            uses_list = USES_RE.findall(text)
            self.assertGreater(len(uses_list), 0, f"{wf.name}에 uses 선언이 없습니다.")
            for ref in uses_list:
                if ref.startswith("./"):
                    continue
                self.assertRegex(
                    ref,
                    PINNED_SHA_RE,
                    f"{wf.name}의 외부 액션이 40자리 불변 커밋 SHA로 고정되지 않았습니다: {ref}",
                )

    def test_ci_workflow_enforces_gitleaks_actionlint_ruff_mypy_and_tests(self) -> None:
        ci_text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("gitleaks/gitleaks-action@", ci_text)
        self.assertIn("actionlint_1.7.12_linux_amd64.tar.gz", ci_text)
        self.assertIn("sha256sum -c -", ci_text)
        self.assertIn("ruff==0.14.10 check", ci_text)
        self.assertIn("mypy==2.5.0 --strict", ci_text)
        self.assertIn("unittest discover", ci_text)

    def test_references_manifest_covers_all_14_scenarios(self) -> None:
        manifest = json.loads((REPO_ROOT / "references" / "manifest.json").read_text(encoding="utf-8"))
        covered: set[str] = set()
        for entry in manifest["books"]:
            covered.update(entry["scenarios"])
        for entry in manifest["official_docs_downloads"]:
            covered.update(entry["scenarios"])
        expected = {f"S{i:02d}" for i in range(1, 15)}
        self.assertEqual(expected - covered, set(), "참조 근거 매핑이 빠진 시나리오가 있습니다.")

    def test_cli_build_parser_and_help_render_cleanly_on_python_314(self) -> None:
        parser = build_parser()
        help_text = parser.format_help()
        self.assertIn("start", help_text)
        self.assertIn("advance", help_text)
        self.assertIn("rollback", help_text)

    def test_branch_protection_evaluator_detects_weakening(self) -> None:
        strict_payload = {
            "required_status_checks": {"strict": True, "contexts": list(REQUIRED_CONTEXTS)},
            "enforce_admins": {"enabled": True},
            "required_signatures": {"enabled": True},
            "required_linear_history": {"enabled": True},
            "allow_force_pushes": {"enabled": False},
            "allow_deletions": {"enabled": False},
        }
        ok, failures = evaluate_protection(strict_payload)
        self.assertTrue(ok)
        self.assertEqual(failures, [])

        weakened = dict(strict_payload, enforce_admins={"enabled": False})
        ok_w, failures_w = evaluate_protection(weakened)
        self.assertFalse(ok_w)
        self.assertIn("enforce_admins.enabled != true", failures_w)


if __name__ == "__main__":
    unittest.main()
