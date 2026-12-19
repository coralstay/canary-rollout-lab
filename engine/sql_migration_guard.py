#!/usr/bin/env python3
# ---
# title: sql_migration_guard
# description: 카나리·롤백 중 구 리비전 장애(S05)와 Flyway 미래 버전 부팅 실패(S06)를 지속적 통합 단계에서 정적으로 차단하는 검사기
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-19'
# ---
# [왜] 카나리 진행 중 파괴적 데이터 정의어(DROP/RENAME/TYPE 변경/기본값 없는 NOT NULL 추가)가 실행되면 트래픽 90~99%를 처리 중인 구 리비전이 즉시 장애에 빠지고, 롤백 후 구 리비전이 재기동할 때 Flyway 미래 버전 검증으로 부팅이 막힌다.
# [동작] 마이그레이션 SQL 파일에서 확장-전환-축소(Expand-and-Contract) 원칙을 위반하는 파괴적 구문을 정적 검사하고, 선택적으로 Spring 설정에서 ignore-migration-patterns=*:future 적용 여부를 검증한다.
# [확인] python3 -m unittest tests/scenarios/test_s05_s06_database_migrations.py 실행으로 차단·예외 허용·Flyway 설정 검증을 확인한다.
# [한계] SQL 정규식 기반 정적 검사이므로 동적 EXECUTE 문자열 내부의 파괴적 구문까지 완전 해석하지는 못하며, 3단계 축소(Contract) 시에는 명시적 주석 승인과 코드 리뷰를 병행해야 한다.
"""파괴적 SQL 마이그레이션 정적 차단 및 Flyway 롤백 안전성 검사 CLI."""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

ALLOW_MARKER = "canary-rollout:allow-contract-ddl"


@dataclass(frozen=True)
class SqlViolation:
    file: str
    line: int
    rule: str
    message: str
    snippet: str


_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "NO_DROP_TABLE",
        re.compile(r"\bDROP\s+TABLE\b", re.IGNORECASE),
        "DROP TABLE은 카나리·롤백 중 구 리비전을 즉시 중단시킵니다(Expand-and-Contract 위반).",
    ),
    (
        "NO_DROP_COLUMN",
        re.compile(
            r"\bALTER\s+TABLE\b[^;]*\bDROP\s+(?:COLUMN\s+)?(?:IF\s+EXISTS\s+)?(?!CONSTRAINT\b|INDEX\b)[A-Za-z_\"][A-Za-z0-9_.\"]*",
            re.IGNORECASE | re.DOTALL,
        ),
        "DROP COLUMN은 구 리비전의 SELECT/INSERT를 즉시 깨뜨립니다. 축소 단계는 구 리비전 완전 제거 후 별도 릴리스로 분리하세요.",
    ),
    (
        "NO_RENAME_COLUMN_OR_TABLE",
        re.compile(
            r"\bRENAME\s+(?:(?:COLUMN\s+)?[A-Za-z_\"][A-Za-z0-9_.\"]*\s+TO|TO)\b",
            re.IGNORECASE,
        ),
        "RENAME은 구·신 리비전 동시 공존을 파괴합니다. 새 이름 추가 후 이중 쓰기·백필 단계를 거치세요.",
    ),
    (
        "NO_ALTER_COLUMN_TYPE",
        re.compile(
            r"\bALTER\s+TABLE\b[^;]*\bALTER\s+(?:COLUMN\s+)?[A-Za-z_\"][A-Za-z0-9_.\"]*\s+(?:SET\s+DATA\s+)?TYPE\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "컬럼 타입 직접 변경은 ACCESS EXCLUSIVE 잠금 및 구 리비전 역직렬화 오류를 유발합니다.",
    ),
    (
        "NO_SET_NOT_NULL",
        re.compile(
            r"\bALTER\s+TABLE\b[^;]*\bALTER\s+(?:COLUMN\s+)?[A-Za-z_\"][A-Za-z0-9_.\"]*\s+SET\s+NOT\s+NULL\b",
            re.IGNORECASE | re.DOTALL,
        ),
        "기존 컬럼 SET NOT NULL은 구 리비전 INSERT 실패와 테이블 전체 스캔 잠금을 유발합니다.",
    ),
    (
        "NO_TRUNCATE_TABLE",
        re.compile(r"\bTRUNCATE\s+(?:TABLE\s+)?[A-Za-z0-9_.\"]+", re.IGNORECASE),
        "TRUNCATE TABLE은 카나리/롤백 대상 운영 데이터를 비가역적으로 삭제합니다.",
    ),
)

_ADD_COLUMN_CLAUSE_RE = re.compile(
    r"\bADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(?!CONSTRAINT\b|PRIMARY\b|FOREIGN\b|UNIQUE\b|CHECK\b)[^,;]*",
    re.IGNORECASE | re.DOTALL,
)
_NOT_NULL_RE = re.compile(r"\bNOT\s+NULL\b", re.IGNORECASE)
_DEFAULT_RE = re.compile(r"\bDEFAULT\b", re.IGNORECASE)


def _strip_sql_comments(sql: str) -> str:
    """문자열 리터럴('...') 안의 기호는 보존하면서 블록·한 줄 주석만 줄 수를 유지한 채 제거한다."""
    out: list[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            i += 1
            while i < n:
                out.append(sql[i])
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        out.append(sql[i + 1])
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            end = sql.find("*/", i + 2)
            chunk = sql[i:] if end == -1 else sql[i : end + 2]
            out.append("\n" * chunk.count("\n"))
            i = n if end == -1 else end + 2
            continue
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            end = sql.find("\n", i + 2)
            if end == -1:
                break
            out.append("\n")
            i = end + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _has_allow_override(raw_sql: str, line_no: int) -> bool:
    raw_lines = raw_sql.splitlines()
    start = max(0, line_no - 3)
    end = min(len(raw_lines), line_no + 1)
    window = "\n".join(raw_lines[start:end])
    return ALLOW_MARKER in window


def scan_sql_text(file_label: str, raw_sql: str) -> list[SqlViolation]:
    """단일 SQL 텍스트에서 Expand-and-Contract 위반 구문을 탐지한다."""
    cleaned = _strip_sql_comments(raw_sql)
    violations: list[SqlViolation] = []
    for rule_name, pattern, message in _RULES:
        for match in pattern.finditer(cleaned):
            line_no = cleaned.count("\n", 0, match.start()) + 1
            if _has_allow_override(raw_sql, line_no):
                continue
            snippet = " ".join(match.group(0).split())[:120]
            violations.append(
                SqlViolation(
                    file=file_label,
                    line=line_no,
                    rule=rule_name,
                    message=message,
                    snippet=snippet,
                )
            )
    for match in _ADD_COLUMN_CLAUSE_RE.finditer(cleaned):
        stmt = match.group(0)
        if _NOT_NULL_RE.search(stmt) and not _DEFAULT_RE.search(stmt):
            line_no = cleaned.count("\n", 0, match.start()) + 1
            if _has_allow_override(raw_sql, line_no):
                continue
            snippet = " ".join(stmt.split())[:120]
            violations.append(
                SqlViolation(
                    file=file_label,
                    line=line_no,
                    rule="NO_ADD_NOT_NULL_WITHOUT_DEFAULT",
                    message="DEFAULT 없는 NOT NULL 컬럼 추가는 구 리비전의 INSERT를 즉시 실패시킵니다. NULL 허용으로 먼저 추가하세요.",
                    snippet=snippet,
                )
            )
    violations.sort(key=lambda item: (item.line, item.rule))
    return violations


def scan_migration_dir(directory: Path) -> list[SqlViolation]:
    """마이그레이션 디렉터리 내 모든 .sql 파일을 정렬 순회하며 검사한다."""
    if not directory.is_dir():
        raise FileNotFoundError(f"마이그레이션 디렉터리를 찾을 수 없습니다: {directory}")
    violations: list[SqlViolation] = []
    for sql_file in sorted(directory.rglob("*.sql")):
        rel = str(sql_file.relative_to(directory))
        violations.extend(scan_sql_text(rel, sql_file.read_text(encoding="utf-8")))
    return violations


def check_flyway_future_tolerant(config_paths: list[Path]) -> tuple[bool, list[str]]:
    """Spring Boot 설정 파일에 Flyway 미래 마이그레이션 허용(*:future)이 선언되어 있는지 검증한다."""
    missing: list[str] = []
    pattern = re.compile(r"^\s*ignore-migration-patterns\s*[:=]\s*['\"]?[^#\n]*\*:future", re.IGNORECASE | re.MULTILINE)
    for cfg in config_paths:
        if not cfg.is_file():
            missing.append(f"{cfg} (파일 없음)")
            continue
        text = cfg.read_text(encoding="utf-8")
        if not pattern.search(text):
            missing.append(f"{cfg} (`ignore-migration-patterns: '*:future'` 누락)")
    return len(missing) == 0, missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="카나리·롤백 안전성용 파괴적 SQL 차단 및 Flyway *:future 설정 검사기"
    )
    parser.add_argument("--dir", required=True, help="Flyway/SQL 마이그레이션 디렉터리 경로")
    parser.add_argument(
        "--spring-config",
        action="append",
        default=[],
        help="Flyway ignore-migration-patterns=*:future 적용 여부를 확인할 Spring 설정 파일(복수 지정 가능)",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="JSON 형식으로 출력")
    args = parser.parse_args(argv)

    violations = scan_migration_dir(Path(args.dir))
    flyway_ok = True
    flyway_missing: list[str] = []
    if args.spring_config:
        flyway_ok, flyway_missing = check_flyway_future_tolerant([Path(p) for p in args.spring_config])

    passed = (len(violations) == 0) and flyway_ok
    payload = {
        "passed": passed,
        "migration_dir": args.dir,
        "sql_violation_count": len(violations),
        "sql_violations": [asdict(v) for v in violations],
        "flyway_future_tolerant_ok": flyway_ok,
        "flyway_missing": flyway_missing,
    }
    if args.as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if passed:
            print(f"[sql-migration-guard] PASS: 파괴적 SQL 0건 ({args.dir})")
        else:
            print(f"[sql-migration-guard] FAIL: 위반 {len(violations)}건, Flyway 누락 {len(flyway_missing)}건")
            for v in violations:
                print(f"  - {v.file}:{v.line} [{v.rule}] {v.message} ({v.snippet})")
            for item in flyway_missing:
                print(f"  - [FLYWAY_FUTURE] {item}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
