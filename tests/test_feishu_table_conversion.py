"""
Unit tests for feishu markdown table → native card table component conversion.
"""
import json
import re
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gateway.platforms.feishu import (
    _MARKDOWN_HINT_RE,
    _MARKDOWN_TABLE_START_RE,
)

# ---- Conversion logic (will move into feishu.py) ----


def _parse_markdown_table(table_block: str) -> dict:
    """Parse a markdown table block into a Feishu card JSON 2.0 table component.

    Input looks like:
      | 型号 | 价格 | 备注 |
      |---|---|---|
      | NM917 | ¥1,200 | 在库 |
      | PS-10 | ¥3,500 | 需确认 |
    """
    lines = [l.strip() for l in table_block.strip().split("\n") if l.strip()]

    if len(lines) < 2:
        raise ValueError("Table must have at least header + separator row")

    # Parse header row (first line)
    header_cells = [c.strip() for c in lines[0].strip("|").split("|")]

    # Validate separator row (second line)
    sep = lines[1].strip()
    if not re.match(r"^\|[-|:\s]+\|$", sep) and not re.match(r"^[-|:\s]+$", sep):
        # If no leading/trailing |, it might be stripped; try checking
        if not re.match(r"^[-|:\s]+$", sep.replace("|", "")):
            raise ValueError(f"Line 2 must be a separator row, got: {sep!r}")

    # Parse data rows (remaining lines)
    data_rows = []
    for raw_line in lines[2:]:
        cells = [c.strip() for c in raw_line.strip("|").split("|")]
        row = {}
        for i, cell in enumerate(cells):
            if i < len(header_cells):
                col_name = header_cells[i]
                row[col_name] = [{"tag": "plain_text", "content": cell}]
        data_rows.append(row)

    # Build columns
    columns = [{"name": h} for h in header_cells]

    return {
        "tag": "table",
        "columns": columns,
        "rows": data_rows,
    }


def _build_card_with_tables(content: str) -> dict:
    """Split content into segments, converting table blocks to native table components.

    Non-table segments are kept as markdown elements.
    Returns the full card JSON dict.
    """
    lines = content.split("\n")
    segments = []  # list of (type, text_or_table_dict)
    i = 0
    while i < len(lines):
        line = lines[i]
        # Check if this line starts a table
        if (
            re.match(r"^\|.*\|$", line)
            and i + 1 < len(lines)
            and re.match(r"^\|[-|:\s]+\|$", lines[i + 1])
        ):
            # Collect all table lines
            table_lines = []
            while i < len(lines) and re.match(r"^\|.*\|$", lines[i]):
                table_lines.append(lines[i])
                i += 1
            # Parse into table component
            try:
                table_block = "\n".join(table_lines)
                table_component = _parse_markdown_table(table_block)
                segments.append(("table", table_component))
            except ValueError:
                # If parsing fails, treat as regular text
                for tl in table_lines:
                    segments.append(("text", tl))
            continue
        else:
            # Non-table line — collect into a markdown block
            md_lines = [line]
            i += 1
            while i < len(lines):
                # Stop if we hit the start of a table
                if (
                    re.match(r"^\|.*\|$", lines[i])
                    and i + 1 < len(lines)
                    and re.match(r"^\|[-|:\s]+\|$", lines[i + 1])
                ):
                    break
                md_lines.append(lines[i])
                i += 1
            md_text = "\n".join(md_lines).strip()
            if md_text:
                segments.append(("markdown", md_text))

    # Build card elements
    elements = []
    for seg_type, seg_content in segments:
        if seg_type == "markdown":
            elements.append({"tag": "markdown", "content": seg_content})
        elif seg_type == "table":
            elements.append(seg_content)

    return {"config": {"wide_screen_mode": True}, "elements": elements}


# ---- Tests ----


def test_parse_simple_table():
    md = """| 型号 | 价格 |
|---|---|
| NM917 | ¥1,200 |
| PS-10 | ¥3,500 |"""

    result = _parse_markdown_table(md)
    assert result["tag"] == "table"
    assert len(result["columns"]) == 2
    assert result["columns"][0]["name"] == "型号"
    assert result["columns"][1]["name"] == "价格"
    assert len(result["rows"]) == 2
    assert result["rows"][0]["型号"] == [{"tag": "plain_text", "content": "NM917"}]
    assert result["rows"][0]["价格"] == [{"tag": "plain_text", "content": "¥1,200"}]
    assert result["rows"][1]["型号"] == [{"tag": "plain_text", "content": "PS-10"}]


def test_parse_table_with_padding():
    """Tables with extra whitespace around pipes"""
    md = "|a|b|\n|---|---|\n| 1 | 2 |"
    result = _parse_markdown_table(md)
    assert result["columns"][0]["name"] == "a"
    assert result["rows"][0]["a"] == [{"tag": "plain_text", "content": "1"}]


def test_parse_table_no_leading_pipe():
    """Some markdown tables omit leading/trailing pipes"""
    md = "a | b\n---|---\n1 | 2"
    result = _parse_markdown_table(md)
    assert result["columns"][0]["name"] == "a"


def test_parse_table_aligned_columns():
    """Tables with :--- alignment markers"""
    md = "| Left | Center | Right |\n|:---|:---:|---:|\n| L1 | C1 | R1 |"
    result = _parse_markdown_table(md)
    assert len(result["columns"]) == 3
    assert result["rows"][0]["Left"] == [{"tag": "plain_text", "content": "L1"}]


def test_build_card_pure_table():
    content = """| 型号 | 价格 |
|---|---|
| NM917 | ¥1,200 |"""
    card = _build_card_with_tables(content)
    assert len(card["elements"]) == 1
    assert card["elements"][0]["tag"] == "table"


def test_build_card_mixed_markdown_and_table():
    content = """**设备清单**

| 型号 | 价格 |
|---|---|
| NM917 | ¥1,200 |

以上数据。"""
    card = _build_card_with_tables(content)
    assert len(card["elements"]) == 3
    assert card["elements"][0]["tag"] == "markdown"
    assert "设备清单" in card["elements"][0]["content"]
    assert card["elements"][1]["tag"] == "table"
    assert card["elements"][2]["tag"] == "markdown"


def test_build_card_multiple_tables():
    content = """**表1**

| A | B |
|---|---|
| 1 | 2 |

**表2**

| X | Y |
|---|---|
| 3 | 4 |"""
    card = _build_card_with_tables(content)
    # We'd expect: markdown, table, markdown, table
    assert len(card["elements"]) == 4
    assert card["elements"][0]["tag"] == "markdown"
    assert card["elements"][1]["tag"] == "table"
    assert card["elements"][2]["tag"] == "markdown"
    assert card["elements"][3]["tag"] == "table"


def test_build_card_no_table():
    content = "纯文本\n\n**加粗**\n\n- 列表项"
    card = _build_card_with_tables(content)
    assert len(card["elements"]) == 1
    assert card["elements"][0]["tag"] == "markdown"


def test_build_card_empty():
    card = _build_card_with_tables("")
    assert len(card["elements"]) == 0


def test_build_card_table_only_multiple_rows():
    content = """| A | B | C |
|---|---|---|
| 1 | 2 | 3 |
| 4 | 5 | 6 |
| 7 | 8 | 9 |"""
    card = _build_card_with_tables(content)
    assert len(card["elements"]) == 1
    t = card["elements"][0]
    assert t["tag"] == "table"
    assert len(t["rows"]) == 3
    assert len(t["columns"]) == 3


def test_roundtrip_to_json():
    """Ensure the output is valid JSON that the Feishu API would accept"""
    card = _build_card_with_tables("""| 型号 | 价格 |
|---|---|
| NM917 | ¥1,200 |""")
    json_str = json.dumps(card, ensure_ascii=False)
    parsed = json.loads(json_str)
    assert parsed["elements"][0]["tag"] == "table"


if __name__ == "__main__":
    test_parse_simple_table()
    test_parse_table_with_padding()
    test_parse_table_no_leading_pipe()
    test_parse_table_aligned_columns()
    test_build_card_pure_table()
    test_build_card_mixed_markdown_and_table()
    test_build_card_multiple_tables()
    test_build_card_no_table()
    test_build_card_empty()
    test_build_card_table_only_multiple_rows()
    test_roundtrip_to_json()
    print("ALL TESTS PASSED")
