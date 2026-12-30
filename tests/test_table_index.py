from __future__ import annotations

import json
from pathlib import Path

import openpyxl

from scripts.table_index import analyze_table, main

FIXTURES = Path(__file__).parent / "fixtures"


def test_table_index_csv_search_and_grouping() -> None:
    res = analyze_table(
        FIXTURES / "sample_index.csv",
        name_columns=["surname"],
        variants=["Vetrov", "Vetrova"],
        group_columns=["village"],
    )
    assert res["rows_examined"] == 4
    assert len(res["groups"]) == 1
    assert res["groups"][0]["key"] == {"village": "sosnovka"}
    assert len(res["groups"][0]["rows"]) == 3


def test_table_index_xlsx_and_json_and_cli_overwrite_guard(tmp_path: Path) -> None:
    xlsx_path = tmp_path / "index.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Acts"
    ws.append(["surname", "village"])
    ws.append(["Vetrov", "Sosnovka"])
    ws.append(["Gromov", "Zarechnoe"])
    wb.save(xlsx_path)

    res_x = analyze_table(xlsx_path, name_columns=["surname"], variants=["vetrov"])
    assert res_x["rows_examined"] == 2
    assert len(res_x["ungrouped_matches"]) == 1

    json_path = tmp_path / "index.json"
    json_path.write_text(
        json.dumps({"rows": [{"surname": "Vetrov", "village": "Sosnovka"}, {"surname": "Other", "village": "X"}]}),
        encoding="utf-8",
    )
    res_j = analyze_table(json_path, name_columns=["surname"], variants=["vetrov"], records_key="rows")
    assert len(res_j["ungrouped_matches"]) == 1

    out_path = tmp_path / "out.json"
    assert main([str(xlsx_path), "--name-column", "surname", "--variant", "Vetrov", "--out", str(out_path)]) == 0
    assert out_path.is_file()
    # Must refuse to overwrite existing output file
    assert main([str(xlsx_path), "--name-column", "surname", "--variant", "Vetrov", "--out", str(out_path)]) == 2

    # Wider CSV row than header raises ValueError instead of silently truncating columns
    import pytest

    wide_csv = tmp_path / "wide.csv"
    wide_csv.write_text("surname,village\nVetrov,Sosnovka,ExtraValue\n", encoding="utf-8")
    with pytest.raises(ValueError, match="exceeding header width"):
        analyze_table(wide_csv, name_columns=["surname"], variants=["Vetrov"])
