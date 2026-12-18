from __future__ import annotations

import json
from pathlib import Path

from scripts.build_atlas import build_atlas_data, main, render_atlas_html, verify_atlas_isolation
from scripts.gedcom_tool import parse_gedcom

FIXTURE_GED = Path(__file__).parent / "fixtures" / "sample_family.ged"


def test_atlas_redacts_living_updates_marriage_and_escapes_xss(tmp_path: Path) -> None:
    ged = """0 HEAD
1 CHAR UTF-8
0 @S1@ SOUR
1 TITL Parish Book
0 @I1@ INDI
1 NAME Petr <img src=x onerror=alert(1)> /Vetrov/
1 BIRT
2 DATE 1892
2 SOUR @S1@
3 PAGE f.10 op.1 d.5 l.14
1 DEAT
2 DATE 1943
1 EVEN
2 TYPE Military Service (WWI)
2 DATE 1915
1 EVEN
2 TYPE Military Service (WWII)
2 DATE 1941
1 NOTE Private informant: living cousin phone 555-0100
1 FAMS @F1@
0 @I2@ INDI
1 NAME Marina Viktorovna /Vetrov/
1 BIRT
2 DATE 1988
1 FAMS @F1@
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 MARR
2 DATE 2010
0 TRLR
"""
    doc = parse_gedcom(ged)
    updates = [
        {"date": "2026-12-01", "title": "Safe update", "summary": "Verified 1892 birth", "people_ids": ["@I1@"]},
        {
            "date": "2026-12-02",
            "title": "Living update",
            "summary": "Marina Viktorovna sent photo",
            "people_ids": ["@I2@"],
        },
    ]
    data = build_atlas_data(doc, updates=updates, redact_living=True, reference_year=2026, edition="public")

    # 1. Updates mentioning living person are filtered out
    assert len(data["updates"]) == 1
    assert data["updates"][0]["title"] == "Safe update"
    # 2. Living spouse marriage year is stripped
    assert data["families"][0]["marriage_year"] is None
    # 3. Deceased person's raw notes are omitted by default
    p1 = next(p for p in data["people"] if p["id"] == "@I1@")
    assert p1["notes"] == []
    # 4. PAGE call number is preserved in source citation
    assert any("f.10 op.1 d.5 l.14" in s for s in p1["sources"])
    # 5. Multi-EVEN timeline preserves distinct years (1915 and 1941)
    assert [t["year"] for t in data["timeline"]] == [1915, 1941]

    html_text = render_atlas_html(data, title="Synthetic Atlas")
    assert "Content-Security-Policy" in html_text
    assert "<img src=x onerror=alert(1)>" not in html_text
    assert "\\u003cimg" in html_text
    assert verify_atlas_isolation(html_text, ["Marina Viktorovna", "555-0100"]) == []

    # 6. CLI blocks --edition public --include-living
    out_html = tmp_path / "public.html"
    assert main([str(FIXTURE_GED), "--out", str(out_html), "--edition", "public", "--include-living"]) == 2
    assert main([str(FIXTURE_GED), "--out", str(out_html), "--edition", "public"]) == 0

    # 7. CLI with updates referencing living person filters and succeeds cleanly
    upd_file = tmp_path / "updates.json"
    upd_file.write_text(json.dumps(updates), encoding="utf-8")
    out_html2 = tmp_path / "shared.html"
    assert main([str(FIXTURE_GED), "--updates", str(upd_file), "--out", str(out_html2)]) == 0
    assert "Marina Viktorovna" not in out_html2.read_text(encoding="utf-8")


def test_atlas_allows_shared_given_surname_with_deceased_ancestor(tmp_path: Path) -> None:
    """A living person sharing a common name with a deceased 19th-century ancestor must not cause a false leak error."""
    ged = tmp_path / "shared_names.ged"
    ged.write_text(
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n"
        "0 @I1@ INDI\n1 NAME Elena /Vetrova/\n1 BIRT\n2 DATE 1850\n1 DEAT\n2 DATE 1920\n"
        "0 @I2@ INDI\n1 NAME Elena /Vetrova/\n1 BIRT\n2 DATE 1995\n"
        "0 TRLR\n",
        encoding="utf-8",
    )
    out_html = tmp_path / "public_shared.html"
    assert main([str(ged), "--out", str(out_html), "--edition", "public", "--reference-year", "2026"]) == 0
    html = out_html.read_text(encoding="utf-8")
    assert '"id": "@I2@", "name": "Living"' in html
    assert '"birth_year": 1995' not in html


def test_atlas_redacts_living_name_inside_deceased_source_title(tmp_path: Path) -> None:
    """Living contributor names inside SOUR.TITL / PAGE must be scrubbed before public atlas export."""
    ged = tmp_path / "source_leak.ged"
    ged.write_text(
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n"
        "0 @S1@ SOUR\n1 TITL Family archive of Kirill Sergeevich Vetrov\n"
        "0 @I1@ INDI\n1 NAME Ivan /Vetrov/\n1 BIRT\n2 DATE 1880\n1 DEAT\n2 DATE 1945\n1 SOUR @S1@\n"
        "0 @I2@ INDI\n1 NAME Kirill Sergeevich /Vetrov/\n1 BIRT\n2 DATE 1998\n"
        "0 TRLR\n",
        encoding="utf-8",
    )
    out_html = tmp_path / "public_scrubbed.html"
    assert main([str(ged), "--out", str(out_html), "--edition", "public", "--reference-year", "2026"]) == 0
    html = out_html.read_text(encoding="utf-8")
    assert "Kirill Sergeevich" not in html
    assert "Family archive of [Living]" in html
