#!/usr/bin/env python3
# ---
# title: sync_references
# description: freeride 도서 심볼릭 링크·인터넷 공식 문서 스냅샷·오픈소스 프로그레시브 딜리버리 참조 저장소를 일괄 동기화하고 MANIFEST.md를 생성하는 도구
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-17'
# ---
# [왜] 카나리·롤아웃 14대 배포 시나리오와 제어 엔진을 추측이 아닌 보유 도서(freeride)·공식 문서·표준 오픈소스 원문에 근거해 설계·검증하기 위함이다.
# [동작] references/manifest.json을 읽어 freeride 도서 및 .opensource 상대 심볼릭 링크를 생성하고, 공식 문서를 HTTP 다운로드하며, argo-rollouts·flagger·kayenta·flyway를 얕은 복제한 뒤 references/MANIFEST.md를 렌더링한다.
# [확인] python3 references/sync_references.py --all 실행 후 깨진 심볼릭 링크 0건, 다운로드 파일 크기 > 0, references/MANIFEST.md 최신 반영 여부로 확인한다.
# [한계] 저작권 보호 및 공개 저장소 경량화를 위해 실데이터(books/, official-docs/, oss-src/)는 .gitignore로 추적 제외하고 manifest.json·MANIFEST.md·이 스크립트만 Git에 보관한다.
"""도서 심볼릭 링크·공식 문서 다운로드·오픈소스 참조 동기화 CLI."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
REFS_DIR = REPO_ROOT / "references"
MANIFEST_JSON = REFS_DIR / "manifest.json"
MANIFEST_MD = REFS_DIR / "MANIFEST.md"


def load_manifest() -> dict[str, Any]:
    return dict(json.loads(MANIFEST_JSON.read_text(encoding="utf-8")))


def _ensure_symlink(link_path: Path, target_rel: str) -> tuple[bool, str]:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    if link_path.is_symlink():
        if os.readlink(link_path) != target_rel:
            link_path.unlink()
            os.symlink(target_rel, link_path)
    elif link_path.exists():
        return True, "existing-non-symlink"
    else:
        os.symlink(target_rel, link_path)
    resolved = (link_path.parent / target_rel).resolve()
    return resolved.exists(), str(resolved)


def sync_books(manifest: dict[str, Any]) -> dict[str, Any]:
    freeride_root = (REFS_DIR / "books" / manifest["freeride_relative_root"]).resolve()
    ok_count = 0
    missing: list[str] = []
    for entry in manifest["books"]:
        track = entry["track"]
        name = entry["name"]
        link_path = REFS_DIR / "books" / track / name
        target = freeride_root / track / "contents" / name
        rel = os.path.relpath(target, start=link_path.parent)
        exists, _ = _ensure_symlink(link_path, rel)
        if exists:
            ok_count += 1
        else:
            missing.append(f"{track}/{name}")
    return {"total": len(manifest["books"]), "linked": ok_count, "missing": missing}


def sync_oss(manifest: dict[str, Any], *, clone_remote: bool = True) -> dict[str, Any]:
    oss_dir = REFS_DIR / "oss-src"
    oss_dir.mkdir(parents=True, exist_ok=True)
    freeride_oss = (REFS_DIR / "oss-src" / "../../../freeride/.opensource").resolve()

    linked_ok = 0
    linked_missing: list[str] = []
    for slug in manifest["oss_linked_freeride"]:
        link_path = oss_dir / slug
        target = freeride_oss / slug
        rel = os.path.relpath(target, start=link_path.parent)
        exists, _ = _ensure_symlink(link_path, rel)
        if exists:
            linked_ok += 1
        else:
            linked_missing.append(slug)

    cloned_ok = 0
    cloned_failed: list[str] = []
    for repo in manifest["oss_cloned"]:
        dest = oss_dir / repo["name"]
        if (dest / ".git").exists():
            cloned_ok += 1
            continue
        if not clone_remote:
            cloned_failed.append(f"{repo['name']} (skipped)")
            continue
        git_bin = shutil.which("git") or "git"
        proc = subprocess.run(  # noqa: S603
            [git_bin, "clone", "--depth", "1", "--quiet", repo["url"], str(dest)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            cloned_ok += 1
        else:
            cloned_failed.append(f"{repo['name']}: {proc.stderr.strip()[:120]}")

    return {
        "linked_total": len(manifest["oss_linked_freeride"]),
        "linked_ok": linked_ok,
        "linked_missing": linked_missing,
        "cloned_total": len(manifest["oss_cloned"]),
        "cloned_ok": cloned_ok,
        "cloned_failed": cloned_failed,
    }


def sync_docs(manifest: dict[str, Any], *, download: bool = True) -> dict[str, Any]:
    docs_dir = REFS_DIR / "official-docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    downloaded: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) canary-rollout-lab-reference-sync/1.0",
        "Accept": "text/html,application/xhtml+xml,text/markdown,*/*;q=0.8",
    }

    for item in manifest["official_docs_downloads"]:
        out_path = docs_dir / item["path"]
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if out_path.exists() and out_path.stat().st_size > 200 and not download:
            downloaded.append(
                {
                    "path": item["path"],
                    "bytes": out_path.stat().st_size,
                    "sha256": hashlib.sha256(out_path.read_bytes()).hexdigest()[:16],
                }
            )
            continue
        if not download:
            failed.append({"path": item["path"], "error": "not downloaded (offline mode)"})
            continue
        url = item["url"]
        if not url.startswith(("https://", "http://")):
            failed.append({"path": item["path"], "error": f"unsupported scheme: {url}"})
            continue
        try:
            req = urllib.request.Request(url, headers=headers)  # noqa: S310
            with urllib.request.urlopen(req, timeout=25) as resp:  # noqa: S310
                data = resp.read()
            if len(data) < 200:
                failed.append({"path": item["path"], "error": f"response too short ({len(data)}B)"})
                continue
            out_path.write_bytes(data)
            downloaded.append(
                {
                    "path": item["path"],
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest()[:16],
                }
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            failed.append({"path": item["path"], "error": str(exc)[:140]})

    symlinks_ok = 0
    symlinks_missing: list[str] = []
    for sym in manifest["official_docs_symlinks"]:
        link_path = docs_dir / sym["name"]
        exists, _ = _ensure_symlink(link_path, sym["target"])
        if exists:
            symlinks_ok += 1
        else:
            symlinks_missing.append(sym["name"])

    return {
        "downloads_total": len(manifest["official_docs_downloads"]),
        "downloads_ok": len(downloaded),
        "downloaded": downloaded,
        "downloads_failed": failed,
        "symlinks_total": len(manifest["official_docs_symlinks"]),
        "symlinks_ok": symlinks_ok,
        "symlinks_missing": symlinks_missing,
    }


def render_manifest_md(manifest: dict[str, Any]) -> str:
    docs_dir = REFS_DIR / "official-docs"
    books_by_track: dict[str, list[dict[str, Any]]] = {}
    for entry in manifest["books"]:
        books_by_track.setdefault(entry["track"], []).append(entry)

    total_books = len(manifest["books"])
    total_downloads = len(manifest["official_docs_downloads"])
    total_doc_symlinks = len(manifest["official_docs_symlinks"])
    total_oss_cloned = len(manifest["oss_cloned"])
    total_oss_linked = len(manifest["oss_linked_freeride"])

    lines: list[str] = [
        "---",
        "title: references-manifest",
        "description: canary-rollout-lab 14대 배포 시나리오와 카나리·롤아웃 엔진 구현에 참조하는 freeride 도서·공식 문서·오픈소스 목록",
        "authors: [coralstay]",
        "license: AGPL-3.0-only",
        "status: draft",
        "created_date: '2026-12-17'",
        f"updated_date: '{manifest['updated_date']}'",
        "---",
        "<!--",
        "[왜] 카나리·롤아웃 배포 시나리오와 통계 판정·데이터베이스 호환성 규칙의 출처를 도서·공식 문서·표준 오픈소스에 1:1 근거로 연결한다.",
        "[동작] references/manifest.json과 로컬 동기화 상태를 바탕으로 books/·official-docs/·oss-src/ 전체 목록과 재현 명령을 안내한다.",
        "[확인] python3 references/sync_references.py --all --render 실행으로 로컬 심볼릭 링크·다운로드 파일 무결성과 이 문서의 일치 여부를 검증한다.",
        "[한계] 저작권 도서 심볼릭 링크(books/)와 대용량 다운로드·클론(official-docs/, oss-src/)은 공개 저장소 보호를 위해 .gitignore로 제외한다.",
        "-->",
        "",
        "# References Manifest (`canary-rollout-lab`)",
        "",
        "이 디렉터리(`references/`)의 실데이터(`books/`, `official-docs/`, `oss-src/`)는 공개(`PUBLIC`) GitHub 저장소 보호를 위해 `.gitignore`와 `.source-header.json`에서 제외되어 있으며, 메타데이터([`manifest.json`](./manifest.json))·동기화 스크립트([`sync_references.py`](./sync_references.py))·이 문서(`MANIFEST.md`)만 Git으로 추적합니다.",
        "",
        f"- **참조 도서·논문 (`books/`)**: 총 **{total_books}종** (`~/githubs/freeride/*/contents` 상대 심볼릭 링크)",
        f"- **공식 문서 (`official-docs/`)**: 총 **{total_downloads + total_doc_symlinks}건** (인터넷 공식 문서 다운로드 {total_downloads}건 + 로컬·오픈소스 문서 심볼릭 링크 {total_doc_symlinks}건)",
        f"- **오픈소스 참조 엔진 (`oss-src/`)**: 총 **{total_oss_cloned + total_oss_linked}종** (프로그레시브 딜리버리 얕은 복제 {total_oss_cloned}종 + `freeride/.opensource` 로컬 심볼릭 링크 {total_oss_linked}종)",
        "",
        "## 재현 및 갱신 명령",
        "",
        "```bash",
        "# 전체 동기화 (freeride 도서 심볼릭 링크 + 공식 문서 다운로드 + 오픈소스 클론/심볼릭 링크 + MANIFEST 갱신)",
        "python3 references/sync_references.py --all --render",
        "",
        "# 오프라인 검증 (로컬 링크·파일 존재 확인만 수행)",
        "python3 references/sync_references.py --verify",
        "```",
        "",
        "---",
        "",
        "## 1. 보유 도서·논문 심볼릭 링크 (`references/books/`)",
        "",
    ]

    for track, items in books_by_track.items():
        lines.append(f"### `{track}` ({len(items)}종)")
        lines.append("")
        lines.append("| 도서 / 논문 | 매핑 시나리오 | 핵심 참고 범위 |")
        lines.append("| :--- | :--- | :--- |")
        for item in items:
            sc = ", ".join(item["scenarios"])
            lines.append(f"| `{item['name']}` | `{sc}` | {item['focus']} |")
        lines.append("")

    lines.extend(
        [
            "---",
            "",
            "## 2. 인터넷 공식 문서 스냅샷 (`references/official-docs/`)",
            "",
            "| 로컬 경로 | 분류 | 매핑 시나리오 | 원본 URL | 로컬 상태 |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for item in manifest["official_docs_downloads"]:
        fpath = docs_dir / item["path"]
        status = f"`{fpath.stat().st_size:,} B`" if fpath.exists() else "`미다운로드`"
        sc = ", ".join(item["scenarios"])
        lines.append(f"| `{item['path']}` | {item['category']} | `{sc}` | {item['url']} | {status} |")

    lines.extend(
        [
            "",
            "### 공식 문서 로컬 심볼릭 링크 (`references/official-docs/`)",
            "",
            "| 항목 | 대상 상대 경로 |",
            "| :--- | :--- |",
        ]
    )
    for sym in manifest["official_docs_symlinks"]:
        lines.append(f"| `{sym['name']}` | `{sym['target']}` |")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 3. 오픈소스 프로그레시브 딜리버리 · 인프라 참조 (`references/oss-src/`)",
            "",
            "### 3-1. 프로그레시브 딜리버리 신규 얕은 복제 (`--depth 1`)",
            "",
            "| 저장소 | 원격 URL | 핵심 참고 범위 |",
            "| :--- | :--- | :--- |",
        ]
    )
    for repo in manifest["oss_cloned"]:
        lines.append(f"| `{repo['name']}` | {repo['url']} | {repo['focus']} |")

    lines.extend(
        [
            "",
            "### 3-2. `~/githubs/freeride/.opensource` 로컬 심볼릭 링크",
            "",
            ", ".join(f"`{slug}`" for slug in manifest["oss_linked_freeride"]),
            "",
        ]
    )
    return "\n".join(lines)


def verify_local(manifest: dict[str, Any]) -> dict[str, Any]:
    books_missing: list[str] = []
    for entry in manifest["books"]:
        p = REFS_DIR / "books" / entry["track"] / entry["name"]
        if not p.exists():
            books_missing.append(f"{entry['track']}/{entry['name']}")

    docs_missing: list[str] = []
    for item in manifest["official_docs_downloads"]:
        p = REFS_DIR / "official-docs" / item["path"]
        if not p.exists() or p.stat().st_size < 200:
            docs_missing.append(item["path"])
    for sym in manifest["official_docs_symlinks"]:
        p = REFS_DIR / "official-docs" / sym["name"]
        if not p.exists():
            docs_missing.append(sym["name"])

    oss_missing: list[str] = []
    for repo in manifest["oss_cloned"]:
        if not (REFS_DIR / "oss-src" / repo["name"]).exists():
            oss_missing.append(repo["name"])
    for slug in manifest["oss_linked_freeride"]:
        if not (REFS_DIR / "oss-src" / slug).exists():
            oss_missing.append(slug)

    return {
        "passed": not (books_missing or docs_missing or oss_missing),
        "books_missing": books_missing,
        "docs_missing": docs_missing,
        "oss_missing": oss_missing,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="canary-rollout-lab 참조 자료 동기화 및 검증 도구")
    parser.add_argument("--all", action="store_true", help="도서 링크·공식 문서 다운로드·오픈소스 동기화 일괄 실행")
    parser.add_argument("--books", action="store_true", help="freeride 도서 심볼릭 링크만 생성")
    parser.add_argument("--docs", action="store_true", help="인터넷 공식 문서 다운로드 및 문서 심볼릭 링크 생성")
    parser.add_argument("--oss", action="store_true", help="오픈소스 클론 및 freeride/.opensource 심볼릭 링크 생성")
    parser.add_argument("--render", action="store_true", help="references/MANIFEST.md 재생성")
    parser.add_argument("--verify", action="store_true", help="로컬 심볼릭 링크 및 다운로드 무결성 확인")
    args = parser.parse_args(argv)

    manifest = load_manifest()
    report: dict[str, Any] = {}

    if args.verify:
        result = verify_local(manifest)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["passed"] else 1

    if args.all or args.books:
        report["books"] = sync_books(manifest)
    if args.all or args.oss:
        report["oss"] = sync_oss(manifest, clone_remote=True)
    if args.all or args.docs:
        report["docs"] = sync_docs(manifest, download=True)
    if args.all or args.render:
        MANIFEST_MD.write_text(render_manifest_md(manifest), encoding="utf-8")
        report["manifest_md"] = str(MANIFEST_MD)

    if not report:
        parser.print_help()
        return 2

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
