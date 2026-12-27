"""Tests for scripts/proof_engine.py (proof chains, questions, rel/Wright F, lossless patch, calendars)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.gedcom_tool import main, parse_gedcom
from scripts.proof_engine import (
    calculate_relationship,
    check_proof_chains,
    decode_cyrillic_numeral,
    decode_hebrew_gematria_year,
    generate_relative_questions,
    gregorian_to_french_republican,
    patch_gedcom_lossless,
)


def _sample_pedigree_ged() -> str:
    return (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @S1@ SOUR\n1 TITL Parish Book A\n1 NOTE Independence-Group: grp-a\n"
        "0 @S2@ SOUR\n1 TITL Civil Registry B\n1 NOTE Independence-Group: grp-b\n"
        "0 @I1@ INDI\n1 NAME Alex /Vetrov/\n1 SEX M\n1 BIRT\n2 DATE 1940\n"
        "2 SOUR @S1@\n2 SOUR @S2@\n1 DEAT\n2 DATE 2010\n1 FAMC @F1@\n"
        "0 @I2@ INDI\n1 NAME Petr /Vetrov/\n1 SEX M\n1 BIRT\n2 DATE 1910\n"
        "1 DEAT\n2 DATE 1980\n1 FAMS @F1@\n1 FAMC @F2@\n"
        "0 @I3@ INDI\n1 NAME Elena /Gromova/\n1 SEX F\n1 BIRT\n2 DATE 1912\n"
        "1 DEAT\n2 DATE 1985\n1 FAMS @F1@\n"
        "0 @I4@ INDI\n1 NAME Ivan /Vetrov/\n1 SEX M\n1 BIRT\n2 DATE 1880\n"
        "1 DEAT\n2 DATE 1945\n1 FAMS @F2@\n1 FAMC @F3@\n"
        "0 @I5@ INDI\n1 NAME Sergey /Vetrov/\n1 SEX M\n1 BIRT\n2 DATE 1850\n1 DEAT\n2 DATE 1915\n1 FAMS @F3@\n"
        "0 @I6@ INDI\n1 NAME Pavel /Vetrov/\n1 SEX M\n1 BIRT\n2 DATE 1915\n1 DEAT\n2 DATE 1975\n1 FAMC @F2@\n"
        "0 @F1@ FAM\n1 HUSB @I2@\n1 WIFE @I3@\n1 CHIL @I1@\n"
        "0 @F2@ FAM\n1 HUSB @I4@\n1 CHIL @I2@\n1 CHIL @I6@\n"
        "0 @F3@ FAM\n1 HUSB @I5@\n1 CHIL @I4@\n"
        "0 TRLR\n"
    )


def test_proof_chain_weakest_link_and_questions() -> None:
    doc = parse_gedcom(_sample_pedigree_ged())
    report = check_proof_chains(doc, "@I1@")
    assert report["ancestors_reached"] == 4
    assert report["grade_counts"]["proved"] == 2  # @I1@ -> @I2@ and @I1@ -> @I3@ backed by 2 independent groups
    assert report["weak_steps"][0]["child_id"] == "@I2@"
    assert report["weak_steps"][0]["parent_id"] == "@I4@"
    assert report["weak_steps"][0]["ancestors_behind"] == 2  # @I4@ and @I5@ blocked behind @I2@->@I4@

    q_md = generate_relative_questions(doc, "@I1@", reference_year=2026)
    assert "## Paternal Line" in q_md
    assert "Ivan Vetrov" in q_md
    assert "## Closing Open Questions" in q_md


def test_relationship_calculator_kinship_and_shared_cm() -> None:
    doc = parse_gedcom(_sample_pedigree_ged())
    # @I1@ (child of @I2@) and @I6@ (half-brother of @I2@, since @F2@ has only @I4@) -> Half Aunt/Uncle
    rel = calculate_relationship(doc, "@I1@", "@I6@", observed_cm=850.0)
    assert rel["relationship"] == "Half Aunt/Uncle"
    assert rel["kinship_coefficient"] == "1/16"
    assert rel["dna_assessment"] is not None
    assert rel["dna_assessment"]["status"] == "consistent"

    outlier = calculate_relationship(doc, "@I1@", "@I6@", observed_cm=50.0)
    assert outlier["dna_assessment"] is not None
    assert outlier["dna_assessment"]["status"] == "outlier"


def test_lossless_patch_dry_run_and_apply(tmp_path: Path) -> None:
    ged = tmp_path / "tree.ged"
    raw = _sample_pedigree_ged()
    ged.write_text(raw, encoding="utf-8")

    dry = patch_gedcom_lossless(ged, person_xref="@I2@", tag="BIRT", subtag="PLAC", value="Sosnovka", apply=False)
    assert not dry["applied"]
    assert "+2 PLAC Sosnovka" in dry["diff"]
    assert ged.read_text(encoding="utf-8") == raw  # dry run touches nothing

    live = patch_gedcom_lossless(ged, person_xref="@I2@", tag="BIRT", subtag="PLAC", value="Sosnovka", apply=True)
    assert live["applied"]
    assert (tmp_path / "tree.before-patch.ged").read_text(encoding="utf-8") == raw
    assert (tmp_path / "tree.ged.bak").is_file()
    assert "2 PLAC Sosnovka" in ged.read_text(encoding="utf-8")


def test_multicalendar_and_cli_integration(tmp_path: Path) -> None:
    fr = gregorian_to_french_republican("1799-11-09")
    assert fr["formatted"] == "18 Brumaire An 8"

    heb = decode_hebrew_gematria_year("תרפ״ג")
    assert heb["hebrew_year"] == 5683
    assert heb["gregorian_span"] == "1922/1923"

    cyr = decode_cyrillic_numeral("҂зрчз")
    assert cyr["numeric_value"] == 7197
    assert cyr["gregorian_span"] == "1688/1689"

    ged = tmp_path / "tree.ged"
    ged.write_text(_sample_pedigree_ged(), encoding="utf-8")
    q_out = tmp_path / "q.md"
    assert main(["check", str(ged), "--root", "@I1@"]) == 0
    assert main(["rel", str(ged), "@I1@", "@I6@", "--cm", "850"]) == 0
    assert main(["questions", str(ged), "--root", "@I1@", "--out", str(q_out)]) == 0
    assert q_out.is_file()
    assert main(["patch", str(ged), "--person", "@I2@", "--tag", "OCCU", "--value", "blacksmith"]) == 0
    assert json.loads(json.dumps({"ok": True}))["ok"]


def test_svg_fan_chart_and_gedcom7_upgrades(tmp_path: Path) -> None:
    from scripts.gedcom_tool import export_gedcom7
    from scripts.proof_engine import render_fan_chart_svg

    ged_text = (
        _sample_pedigree_ged().replace("0 TRLR\n", "")
        + "0 @I9@ INDI\n1 NAME Anna /Vetrov/\n1 SEX F\n1 _CUSTOM_TAG ok\n"
        + "1 FAMC @F1@\n2 PEDI ADOP\n1 NO CHIL\n1 EXID Q42\n2 TYPE https://www.wikidata.org/entity/\n0 TRLR\n"
    )
    doc = parse_gedcom(ged_text)
    for ov in ("gaps", "xdna", "collapse"):
        svg = render_fan_chart_svg(doc, "@I1@", generations=4, overlay=ov)
        assert svg.startswith("<svg ")
        assert "stroke-dasharray" in svg
        assert "Alex Vetrov" in svg

    g7 = export_gedcom7(doc)
    assert "1 SCHMA" in g7
    assert "2 TAG _CUSTOM_TAG " in g7
    assert "1 NCHI 0" in g7
    assert "1 NO CHIL" not in g7
    assert "2 PEDI ADOPTED" in g7
    assert "1 EXID Q42" in g7

    ged_file = tmp_path / "fan.ged"
    ged_file.write_text(ged_text, encoding="utf-8")
    svg_out = tmp_path / "fan.svg"
    assert main(["fan", str(ged_file), "--root", "@I1@", "--overlay", "gaps", "--out", str(svg_out)]) == 0
    assert svg_out.is_file() and "<svg " in svg_out.read_text(encoding="utf-8")
