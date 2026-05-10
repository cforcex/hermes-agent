"""Unit tests for feishu markdown table → column_set element conversion."""
import json
import re
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gateway.platforms.feishu import (
    _MARKDOWN_HINT_RE,
    _MARKDOWN_TABLE_START_RE,
)


# ---- Conversion logic (mirrors FeishuAdapter._parse_table_as_column_sets) ----


def _parse_markdown_table(table_block: str) -> dict:
    """Parse a markdown table block into a Feishu card table component.

    Uses the JSON 1.0 table schema where rows use column.name as keys:
      columns: [{name: "model", display_name: "型号", data_type: "text"}, ...]
      rows: [{model: "NM917", qty: "2"}, ...]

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
    num_cols = len(header_cells)

    # Validate separator row (second line)
    sep = lines[1].strip()
    if not re.match(r"^\|[-|:\s]+\|$", sep) and not re.match(r"^[-|:\s]+$", sep):
        if not re.match(r"^[-|:\s]+$", sep.replace("|", "")):
            raise ValueError(f"Line 2 must be a separator row, got: {sep!r}")

    # Build columns with unique name keys
    columns = []
    for h in header_cells:
        name_key = f"col_{len(columns)}"
        columns.append({
            "name": name_key,
            "display_name": h,
            "data_type": "text",
        })

    # Build rows as {name_key: cell_value}
    data_rows = []
    for raw_line in lines[2:]:
        cells = [c.strip() for c in raw_line.strip("|").split("|")]
        row = {}
        for i, cell in enumerate(cells):
            if i < num_cols and cell:
                row[columns[i]["name"]] = cell
        if row:
            data_rows.append(row)

    return {
        "tag": "table",
        "page_size": 5,
        "columns": columns,
        "rows": data_rows,
    }


def _build_card_with_tables(content: str) -> dict:
    """Split content into segments, converting table blocks to column_set elements.

    Non-table segments are kept as markdown elements.
    Returns the full card JSON dict.
    """
    lines = content.split("\n")
    segments: list[tuple[str, str | list[dict]]] = []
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
            # Parse into column_set elements
            try:
                table_block = "\n".join(table_lines)
                table_component = _parse_markdown_table(table_block)
                segments.append(("table", table_component))
            except ValueError:
                for tl in table_lines:
                    segments.append(("text", tl))
            continue
        else:
            # Non-table line — collect into a markdown block
            md_lines = [line]
            i += 1
            while i < len(lines):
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
    assert result["columns"][0]["name"] == "col_0"
    assert result["columns"][0]["display_name"] == "型号"
    assert result["columns"][1]["display_name"] == "价格"
    assert len(result["rows"]) == 2
    assert result["rows"][0]["col_0"] == "NM917"
    assert result["rows"][0]["col_1"] == "¥1,200"
    assert result["rows"][1]["col_0"] == "PS-10"


def test_parse_table_with_padding():
    """Tables with extra whitespace around pipes"""
    md = "|a|b|\n|---|---|\n| 1 | 2 |"
    result = _parse_markdown_table(md)
    assert result["columns"][0]["display_name"] == "a"
    assert result["columns"][1]["display_name"] == "b"
    assert result["rows"][0]["col_0"] == "1"


def test_parse_table_no_leading_pipe():
    """Some markdown tables omit leading/trailing pipes"""
    md = "a | b\n---|---\n1 | 2"
    result = _parse_markdown_table(md)
    assert result["columns"][0]["display_name"] == "a"


def test_parse_table_aligned_columns():
    """Tables with :--- alignment markers"""
    md = "| Left | Center | Right |\n|:---|:---:|---:|\n| L1 | C1 | R1 |"
    result = _parse_markdown_table(md)
    assert len(result["columns"]) == 3
    assert result["rows"][0]["col_0"] == "L1"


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
    # md + table + md = 3 elements
    assert len(card["elements"]) == 3, f"Expected 3, got {len(card['elements'])}"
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
    # md, table, md, table = 4 elements
    assert len(card["elements"]) == 4, f"Expected 4, got {len(card['elements'])}"
    tags = [e["tag"] for e in card["elements"]]
    assert tags.count("table") == 2
    assert tags.count("markdown") == 2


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
    # 1 table element with 3 rows inside
    assert len(card["elements"]) == 1, f"Expected 1, got {len(card['elements'])}"
    assert card["elements"][0]["tag"] == "table"
    assert len(card["elements"][0]["rows"]) == 3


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
    print("All tests passed!")
