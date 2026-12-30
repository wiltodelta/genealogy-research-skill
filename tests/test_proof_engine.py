"""Tests for scripts/proof_engine.py (proof chains, questions, rel/Wright F, lossless patch, calendars)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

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
    assert main(["calendar", "18 Brumaire An 8", "--to", "gregorian"]) == 0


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
        assert 'role="img"' in svg and '<title id="fan-title">' in svg and '<desc id="fan-desc">' in svg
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


def test_pedigree_collapse_inbreeding_and_edge_cases(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import pytest

    from scripts.proof_engine import (
        calculate_relationship,
        decode_cyrillic_numeral,
        decode_hebrew_gematria_year,
        generate_relative_questions,
        gregorian_to_french_republican,
        patch_gedcom_lossless,
        render_fan_chart_svg,
    )

    # First-cousin marriage: @I10@ is child of @I4@ and @I5@ (who are 1st cousins via @I1@+@I2@)
    collapse_ged = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME Adam /Orlov/\n1 SEX M\n1 BIRT\n2 DATE 1850\n1 DEAT\n2 DATE 1920\n1 FAMS @F1@\n"
        "0 @I2@ INDI\n1 NAME Eva /Sokolova/\n1 SEX F\n1 BIRT\n2 DATE 1852\n1 DEAT\n2 DATE 1925\n1 FAMS @F1@\n"
        "0 @I3@ INDI\n1 NAME Boris /Orlov/\n1 SEX M\n1 BIRT\n2 DATE 1875\n"
        "1 DEAT\n2 DATE 1940\n1 FAMC @F1@\n1 FAMS @F2@\n"
        "0 @I4@ INDI\n1 NAME Vera /Orlova/\n1 SEX F\n1 BIRT\n2 DATE 1878\n"
        "1 DEAT\n2 DATE 1945\n1 FAMC @F1@\n1 FAMS @F3@\n"
        "0 @I5@ INDI\n1 NAME Anton /Orlov/\n1 SEX M\n1 BIRT\n2 DATE 1900\n"
        "1 DEAT\n2 DATE 1970\n1 FAMC @F2@\n1 FAMS @F4@\n"
        "0 @I6@ INDI\n1 NAME Nina /Orlova/\n1 SEX F\n1 BIRT\n2 DATE 1902\n"
        "1 DEAT\n2 DATE 1975\n1 FAMC @F3@\n1 FAMS @F4@\n"
        "0 @I10@ INDI\n1 NAME Oleg /Orlov/\n1 SEX M\n1 BIRT\n2 DATE 1930\n1 DEAT\n2 DATE 2000\n1 FAMC @F4@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 CHIL @I3@\n1 CHIL @I4@\n"
        "0 @F2@ FAM\n1 HUSB @I3@\n1 CHIL @I5@\n"
        "0 @F3@ FAM\n1 WIFE @I4@\n1 CHIL @I6@\n"
        "0 @F4@ FAM\n1 HUSB @I5@\n1 WIFE @I6@\n1 CHIL @I10@\n"
        "0 TRLR\n"
    )
    doc = parse_gedcom(collapse_ged)
    # Parent/Child expected_shared_cm must be 3485.0 (not 1742.5)
    rel_pc = calculate_relationship(doc, "@I5@", "@I3@")
    assert rel_pc["relationship"] == "Parent/Child"
    assert rel_pc["expected_shared_cm"] == 3485.0

    # Child of first cousins has exact Wright inbreeding coefficient F = 1/16
    rel_inb = calculate_relationship(doc, "@I10@", "@I5@")
    assert rel_inb["person_a"]["inbreeding_F"] == "1/16"

    # Fan chart collapse overlay highlights duplicate ancestors and renders collapse legend
    svg_col = render_fan_chart_svg(doc, "@I10@", generations=4, overlay="collapse")
    assert "Pedigree-Collapse Duplicate Ancestor" in svg_col
    assert "#7c3aed" in svg_col

    # Living parent privacy guard in questions & fan chart
    living_ged = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME SecretRoot /Alpha/\n1 SEX M\n1 BIRT\n2 DATE 1995\n1 FAMC @F1@\n"
        "0 @I2@ INDI\n1 NAME SecretDad /Alpha/\n1 SEX M\n1 BIRT\n2 DATE 1970\n1 FAMS @F1@\n1 FAMC @F2@\n"
        "0 @I3@ INDI\n1 NAME DeadGrandpa /Alpha/\n1 SEX M\n1 BIRT\n2 DATE 1935\n1 DEAT\n2 DATE 2005\n1 FAMS @F2@\n"
        "0 @F1@ FAM\n1 HUSB @I2@\n1 CHIL @I1@\n"
        "0 @F2@ FAM\n1 HUSB @I3@\n1 CHIL @I2@\n"
        "0 TRLR\n"
    )
    ldoc = parse_gedcom(living_ged)
    q_md = generate_relative_questions(ldoc, "@I1@", reference_year=2026)
    assert "SecretRoot" not in q_md
    assert "SecretDad" not in q_md
    assert "DeadGrandpa" in q_md

    fan_redacted = render_fan_chart_svg(ldoc, "@I1@", generations=3, overlay="gaps", reference_year=2026)
    assert "SecretRoot" not in fan_redacted
    assert "SecretDad" not in fan_redacted
    assert "DeadGrandpa" in fan_redacted

    # Error / boundary conditions
    with pytest.raises(ValueError):
        gregorian_to_french_republican("1790-01-01")
    with pytest.raises(ValueError):
        gregorian_to_french_republican("1810-01-01")
    with pytest.raises(ValueError):
        decode_hebrew_gematria_year("1234")
    with pytest.raises(ValueError):
        decode_cyrillic_numeral("abc")

    ged_f = tmp_path / "collapse.ged"
    ged_f.write_text(collapse_ged, encoding="utf-8")
    with pytest.raises(ValueError):
        patch_gedcom_lossless(ged_f, person_xref="@I999@", tag="OCCU", value="miller")

    # Verify CLI JSON stdout via capsys
    capsys.readouterr()
    assert main(["calendar", "1799-11-09", "--to", "french-republican"]) == 0
    cal_out = json.loads(capsys.readouterr().out)
    assert cal_out["formatted"] == "18 Brumaire An 8"


def test_proof_chain_deeper_edges_crlf_patch_and_calendars(tmp_path: Path) -> None:
    from scripts.proof_engine import (
        calculate_relationship,
        check_proof_chains,
        decode_cyrillic_numeral,
        decode_hebrew_gematria_year,
        french_republican_to_gregorian,
        patch_gedcom_lossless,
    )

    # 1. Deeper weak edges are NOT masked behind an unproved root edge
    ged_unproved_root = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME Root /A/\n1 FAMC @F1@\n"
        "0 @I2@ INDI\n1 NAME Dad /A/\n1 FAMS @F1@\n1 FAMC @F2@\n"
        "0 @I3@ INDI\n1 NAME Grandpa /A/\n1 FAMS @F2@\n"
        "0 @F1@ FAM\n1 HUSB @I2@\n1 CHIL @I1@\n"
        "0 @F2@ FAM\n1 HUSB @I3@\n1 CHIL @I2@\n"
        "0 TRLR\n"
    )
    chk = check_proof_chains(parse_gedcom(ged_unproved_root), "@I1@")
    weak_pairs = {(w["child_id"], w["parent_id"]) for w in chk["weak_steps"]}
    assert ("@I1@", "@I2@") in weak_pairs
    assert ("@I2@", "@I3@") in weak_pairs  # deeper weak edge is visible

    # 2. Adoptive FAMC (PEDI ADOPTED) is excluded from biological relationship
    ged_adopt = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME Child /A/\n1 FAMC @F1@\n2 PEDI ADOPTED\n"
        "0 @I2@ INDI\n1 NAME AdoptDad /A/\n1 FAMS @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I2@\n1 CHIL @I1@\n0 TRLR\n"
    )
    rel_adop = calculate_relationship(parse_gedcom(ged_adopt), "@I1@", "@I2@")
    assert rel_adop["kinship_coefficient"] == "0"

    # 3. Byte-preserving CRLF patch preserves CRLF bytes and appends repeatable SOUR
    crlf_bytes = (
        b"0 HEAD\r\n1 GEDC\r\n2 VERS 5.5.1\r\n1 CHAR UTF-8\r\n"
        b"0 @I1@ INDI\r\n1 NAME Ivan /Vetrov/\r\n1 BIRT\r\n2 DATE 1890\r\n2 SOUR @S1@\r\n3 PAGE p. 1\r\n"
        b"0 TRLR\r\n"
    )
    crlf_path = tmp_path / "crlf.ged"
    crlf_path.write_bytes(crlf_bytes)
    patch_gedcom_lossless(crlf_path, person_xref="@I1@", tag="BIRT", subtag="SOUR", value="@S2@", apply=True)
    patched = crlf_path.read_bytes()
    assert b"\r\n" in patched and b"2 SOUR @S1@\r\n3 PAGE p. 1\r\n2 SOUR @S2@\r\n" in patched
    assert (tmp_path / "crlf.before-patch.ged").read_bytes() == crlf_bytes

    # 4. French Republican -> Gregorian, Hebrew ה׳/לפ״ק, and Cyrillic ҁ/ѿ/titlo
    assert french_republican_to_gregorian("18 Brumaire An 8")["gregorian_date"] == "1799-11-09"
    assert french_republican_to_gregorian("18 Brumaire Year VIII")["gregorian_date"] == "1799-11-09"
    assert decode_hebrew_gematria_year("ה׳תרפ״ג לפ״ק")["hebrew_year"] == 5683
    assert decode_cyrillic_numeral("ҁ\u0483")["numeric_value"] == 90
    assert decode_cyrillic_numeral("ѿ")["numeric_value"] == 800


def test_factoids_source_independence_cycles_and_conflicts() -> None:
    from scripts.proof_engine import audit_factoids

    factoids = [
        {
            "factoid_id": "F1",
            "person_id": "@I1@",
            "claim_type": "birth_year",
            "claim_value": "1885",
            "source_id": "@S1@",
            "source_kind": "primary",
            "belief_status": "preferred",
        },
        {
            "factoid_id": "F2",
            "person_id": "@I1@",
            "claim_type": "birth_year",
            "claim_value": "1885",
            "source_id": "@S2@",
            "source_kind": "derivative",
            "derived_from": "F1",
            "belief_status": "normal",
        },
        {
            "factoid_id": "F3",
            "person_id": "@I1@",
            "claim_type": "birth_year",
            "claim_value": "1885",
            "source_id": "@S3@",
            "source_kind": "user_tree",
            "belief_status": "normal",
        },
        {
            "factoid_id": "F4",
            "person_id": "@I1@",
            "claim_type": "birth_year",
            "claim_value": "1887",
            "source_id": "@S4@",
            "source_kind": "primary",
            "belief_status": "normal",
        },
    ]
    rep = audit_factoids(factoids)
    assert rep["valid"] is True
    c1885 = next(c for c in rep["claims"] if c["claim_value"] == "1885")
    assert c1885["independent_count"] == 1
    assert c1885["grade"] == "single-source"
    assert len(rep["unresolved_conflicts"]) == 1

    cyc = [
        {
            "factoid_id": "A",
            "person_id": "@I1@",
            "claim_type": "birth_year",
            "claim_value": "1885",
            "derived_from": "B",
        },
        {
            "factoid_id": "B",
            "person_id": "@I1@",
            "claim_type": "birth_year",
            "claim_value": "1885",
            "derived_from": "A",
        },
    ]
    cyc_rep = audit_factoids(cyc)
    assert cyc_rep["valid"] is False
    assert any("cycle" in e.lower() for e in cyc_rep["errors"])

    # Duplicate factoid_id error, dangling derived_from warning, and all-deprecated grade
    edge_rep = audit_factoids(
        [
            {"factoid_id": "D1", "person_id": "@I1@", "claim_type": "birth_year", "claim_value": "1880"},
            {"factoid_id": "D1", "person_id": "@I1@", "claim_type": "birth_year", "claim_value": "1881"},
            {
                "factoid_id": "D2",
                "person_id": "@I1@",
                "claim_type": "birth_year",
                "claim_value": "1882",
                "derived_from": "MISSING_ID",
                "belief_status": "deprecated",
            },
        ]
    )
    assert edge_rep["valid"] is False
    assert any("Duplicate factoid_id" in e for e in edge_rep["errors"])
    assert any("unknown factoid_id" in w for w in edge_rep["warnings"])
    c_dep = next(c for c in edge_rep["claims"] if c["claim_value"] == "1882")
    assert c_dep["grade"] == "deprecated"


def test_lossless_patch_eof_no_newline_and_calendar_edge_cases(tmp_path: Path) -> None:
    import pytest

    from scripts.proof_engine import (
        decode_hebrew_gematria_year,
        french_republican_to_gregorian,
        patch_gedcom_lossless,
    )

    # EOF without trailing newline must not concatenate onto the last line
    no_nl = tmp_path / "no_nl.ged"
    no_nl.write_bytes(b"0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n0 @I1@ INDI\n1 NAME Petr /Vetrov/\n1 SEX M")
    patch_gedcom_lossless(no_nl, person_xref="@I1@", tag="OCCU", value="Farmer", apply=True)
    text = no_nl.read_text(encoding="utf-8")
    assert "1 SEX M\n1 OCCU Farmer\n" in text
    assert "1 SEX M1 OCCU" not in text

    # Replacing 2 PLAC drops orphaned level-3 children (e.g. 3 MAP)
    with_map = tmp_path / "with_map.ged"
    with_map.write_text(
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME Petr /Vetrov/\n1 BIRT\n2 PLAC OldPlace\n3 MAP\n4 LATI N55\n0 TRLR\n",
        encoding="utf-8",
    )
    patch_gedcom_lossless(with_map, person_xref="@I1@", tag="BIRT", subtag="PLAC", value="NewPlace", apply=True)
    patched_map = with_map.read_text(encoding="utf-8")
    assert "2 PLAC NewPlace\n" in patched_map and "3 MAP" not in patched_map

    # Non-leap French Republican year rejects 6 Sansculottides
    with pytest.raises(ValueError, match="Invalid day 6"):
        french_republican_to_gregorian("6 Sansculottides An 1")

    # Hebrew major-era לפ״ג without geresh decodes ה as 5000 (5684, not 5689) and rejects junk chars
    assert decode_hebrew_gematria_year("התרפ״ד לפ״ג")["hebrew_year"] == 5684
    with pytest.raises(ValueError, match="Unknown Hebrew numeral"):
        decode_hebrew_gematria_year("תרפ״גXYZ")
