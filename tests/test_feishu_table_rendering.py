#!/usr/bin/env python3
"""Test Feishu native table component rendering.

Validates that _build_outbound_payload correctly:
1. Detects markdown tables and converts to Feishu card table components
2. Sends non-table markdown as markdown elements
3. Plain text as text type
"""

import re
import sys
import json

sys.path.insert(0, ".")
from gateway.platforms.feishu import (
    _MARKDOWN_HINT_RE,
    _MARKDOWN_TABLE_START_RE,
    FeishuAdapter,
)


def _test_build_outbound_payload(content: str) -> tuple:
    """Simplified reimplementation of _build_outbound_payload for testing."""
    if not (_MARKDOWN_HINT_RE.search(content) or _MARKDOWN_TABLE_START_RE.search(content)):
        text_payload = {"text": content}
        return "text", json.dumps(text_payload, ensure_ascii=False)

    lines = content.split("\n")
    elements: list[dict] = []
    i = 0
    while i < len(lines):
        if FeishuAdapter._is_table_start(lines, i):
            table_lines = []
            while i < len(lines) and re.match(r"^\|.*\|$", lines[i]):
                table_lines.append(lines[i])
                i += 1
            try:
                table_block = "\n".join(table_lines)
                table_elements = FeishuAdapter._parse_table_as_column_sets(table_block)
                elements.extend(table_elements)
            except ValueError:
                for tl in table_lines:
                    elements.append({"tag": "markdown", "content": tl})
            continue
        else:
            md_lines = []
            while i < len(lines) and not FeishuAdapter._is_table_start(lines, i):
                md_lines.append(lines[i])
                i += 1
            md_text = "\n".join(md_lines).strip()
            if md_text:
                elements.append({"tag": "markdown", "content": md_text})

    if not elements:
        text_payload = {"text": content}
        return "text", json.dumps(text_payload, ensure_ascii=False)

    card = {"config": {"wide_screen_mode": True}, "elements": elements}
    return "interactive", json.dumps(card, ensure_ascii=False)


TEST_CASES = [
    {
        "name": "纯表格 (multi-column table only)",
        "input": "| 型号 | 数量 | 单价 |\n|-----|------|------|\n| A-100 | 5 | 200 |\n| B-200 | 3 | 350 |",
        "expected_msg_type": "interactive",
    },
    {
        "name": "表格+文字 (table with surrounding text)",
        "input": "报价如下：\n\n| 型号 | 价格 |\n|------|------|\n| A | 100 |\n\n以上为含税价。",
        "expected_msg_type": "interactive",
    },
    {
        "name": "纯文字 (plain text, no markdown)",
        "input": "你好，今天天气不错",
        "expected_msg_type": "text",
    },
    {
        "name": "带格式文字 (formatted text, no table)",
        "input": "**重要通知**: 请查看以下链接",
        "expected_msg_type": "interactive",
    },
    {
        "name": "单列表格 (single-column table)",
        "input": "| 名称 |\n|------|\n| 值 |",
        "expected_msg_type": "interactive",
    },
    {
        "name": "仅分隔行 (separator-only)",
        "input": "|-----|------|",
        "expected_msg_type": "text",  # No header row = not a proper table
    },
    {
        "name": "代码块中的竖线 (inline code has pipes)",
        "input": "请使用 `a | b` 这个语法",
        "expected_msg_type": "interactive",
    },
    {
        "name": "表格无表头 (table with data rows only, no separator row)",
        "input": "| A-100 | 5 | 200 |\n| B-200 | 3 | 350 |",
        "expected_msg_type": "interactive",
    },
    {
        "name": "纯文字含竖线 (plain text with pipe chars, not a table)",
        "input": "价格区间: 100 | 200 | 300",
        "expected_msg_type": "text",
    },
]


def run_tests():
    passed = 0
    failed = 0

    print("=" * 72)
    print("Feishu Card Table Component — Validation")
    print(f"Table regex: {_MARKDOWN_TABLE_START_RE.pattern}")
    print("=" * 72)

    for i, case in enumerate(TEST_CASES, 1):
        name = case["name"]
        content = case["input"]
        expected = case["expected_msg_type"]

        actual_msg_type, payload = _test_build_outbound_payload(content)

        if actual_msg_type == expected:
            status = "PASS"
            passed += 1
        else:
            status = "FAIL"
            failed += 1

        print(f"\n[{status}] Case {i}: {name}")
        print(f"  Input (first 80 chars): {content[:80]!r}")
        print(f"  Expected msg_type: {expected}")
        print(f"  Actual msg_type  : {actual_msg_type}")
        if status == "FAIL":
            hint_match = _MARKDOWN_HINT_RE.search(content)
            table_match = _MARKDOWN_TABLE_START_RE.search(content)
            print(f"  _MARKDOWN_HINT_RE match   : {hint_match.group(0) if hint_match else 'None'}")
            print(f"  _MARKDOWN_TABLE_START_RE  : {table_match.group(0) if table_match else 'None'}")
        else:
            if actual_msg_type == "interactive":
                parsed = json.loads(payload)
                tags = [e.get("tag") for e in parsed.get("elements", [])]
                print(f"  Element tags: {tags}")
                # Check if column_set is present
                has_column_set = any(e.get("tag") == "column_set" for e in parsed.get("elements", []))
                print(f"  Has column_set: {has_column_set}")

    print(f"\n{'=' * 72}")
    print(f"Results: {passed} passed, {failed} failed out of {len(TEST_CASES)}")
    print(f"{'=' * 72}")

    return failed == 0


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
