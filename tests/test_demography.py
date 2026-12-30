"""Tests for scripts/demography.py and Milestone 1 demography/DAG/merge-gate upgrades."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.demography import (
    compute_age_heaping_metrics,
    compute_implex_by_generation,
    compute_inbreeding_colleau,
)
from scripts.gedcom_tool import parse_gedcom, validate_gedcom
from scripts.proof_engine import check_proof_chains, patch_gedcom_lossless


def test_age_heaping_whipple_abcc_myers() -> None:
    # All ages end in 0 or 5 -> Whipple = 500, ABCC = 0
    heaped = [25, 30, 35, 40, 45, 50, 55, 60, 30, 40, 50, 60, 25, 35, 45, 55, 30, 40, 50, 60]
    m_heaped = compute_age_heaping_metrics(heaped, is_ages=True)
    assert m_heaped["whipple_index"] == 500.0
    assert m_heaped["abcc_index"] == 0.0
    assert m_heaped["recommended_birth_year_tolerance"] == 5

    # Uniform ages 23..62 -> Whipple = 100, ABCC = 100
    uniform = list(range(23, 63))
    m_uni = compute_age_heaping_metrics(uniform, is_ages=True)
    assert m_uni["whipple_index"] == 100.0
    assert m_uni["abcc_index"] == 100.0
    assert m_uni["recommended_birth_year_tolerance"] == 1


def test_colleau_inbreeding_first_cousins_and_cycle_rejection() -> None:
    # First cousins: F_child = 1/16 = 0.0625
    parents = {
        "@G1@": (None, None),
        "@G2@": (None, None),
        "@S1@": ("@G1@", "@G2@"),
        "@S2@": ("@G1@", "@G2@"),
        "@O1@": (None, None),
        "@O2@": (None, None),
        "@FA@": ("@S1@", "@O1@"),
        "@MO@": ("@S2@", "@O2@"),
        "@CH@": ("@FA@", "@MO@"),
    }
    f_map = compute_inbreeding_colleau(parents)
    assert f_map["@CH@"] == pytest.approx(0.0625, abs=1e-6)
    assert f_map["@FA@"] == 0.0

    implex = compute_implex_by_generation(parents, "@CH@", max_generations=4)
    # Gen 3 has 4 known slots (G1, G2 repeated twice) and 2 distinct ancestors -> implex 0.5
    g3 = next(r for r in implex if r["generation"] == 3)
    assert g3["known_slots"] == 4
    assert g3["distinct_ancestors"] == 2
    assert g3["implex"] == pytest.approx(0.5)

    with pytest.raises(ValueError, match="cycle"):
        compute_inbreeding_colleau({"@A@": ("@B@", None), "@B@": ("@A@", None)})


def test_validate_gedcom_ibi_maternal_bounds_fleury_henry_and_merge_risk_gate(tmp_path: Path) -> None:
    ged_text = "\n".join(
        [
            "0 HEAD",
            "1 GEDC",
            "2 VERS 5.5.1",
            "1 CHAR UTF-8",
            "0 @I1@ INDI",
            "1 NAME Ivan /Petrov/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 10 JAN 1840",
            "2 PLAC Ryazan guberniya, Russia",
            "1 DEAT",
            "2 DATE 05 MAY 1895",
            "1 FAMS @F1@",
            "0 @I2@ INDI",
            "1 NAME Maria /Ivanova/",
            "1 SEX F",
            "1 BIRT",
            "2 DATE 01 MAR 1842",
            "1 DEAT",
            "2 DATE 12 NOV 1900",
            "1 FAMS @F1@",
            "0 @I3@ INDI",
            "1 NAME Petr /Petrov/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 10 JAN 1870",
            "1 FAMC @F1@",
            "0 @I4@ INDI",
            "1 NAME Petr /Petrov/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 10 JUN 1870",
            "1 FAMC @F1@",
            "0 @F1@ FAM",
            "1 HUSB @I1@",
            "1 WIFE @I2@",
            "1 MARR",
            "2 DATE 15 FEB 1860",
            "1 CHIL @I3@",
            "1 CHIL @I4@",
            "0 TRLR",
            "",
        ]
    )
    doc = parse_gedcom(ged_text)
    report = validate_gedcom(doc, reference_year=2026)
    assert not report["valid"]
    # Non-twin IBI = 151 days (<240) -> crisp error
    assert any("inter-birth interval" in e for e in report["errors"])
    # Fleury-Henry class: local MARR + closed by death -> MF
    assert report["demography"]["family_classes"]["MF"] == 1
    # Pre-1861 Russian Empire peasant surname cutoff warning
    assert any("Pre-surname-stabilization" in w for w in report["demography"]["archival_warnings"])

    # Regression: empty given name (1 NAME /Surname/) must not raise IndexError
    no_given = ged_text.replace("1 NAME Petr /Petrov/", "1 NAME /Petrov/")
    assert validate_gedcom(parse_gedcom(no_given), reference_year=2026)["demography"]["family_classes"]["MF"] == 1

    # Check proof_chains includes implex_by_generation & root_inbreeding_F
    chk = check_proof_chains(doc, "@I3@")
    assert chk["root_inbreeding_F"] == 0.0
    assert chk["implex_by_generation"][0]["generation"] == 1

    # Merge/Edit Risk Gate: patching a death date BEFORE birth date must be blocked when apply=True
    clean_ged = ged_text.replace("2 DATE 10 JUN 1870", "2 DATE 10 JUN 1872")
    ged_path = tmp_path / "clean.ged"
    ged_path.write_text(clean_ged, encoding="utf-8")
    blocked = patch_gedcom_lossless(
        ged_path,
        person_xref="@I3@",
        tag="DEAT",
        subtag="DATE",
        value="10 JAN 1865",
        apply=True,
    )
    assert blocked["applied"] is False
    assert blocked["risk_gate"]["blocked"] is True
    assert any("precedes birth year" in e for e in blocked["risk_gate"]["new_errors"])

    # Julian century leap day 29 FEB 1900 OS -> 1900-03-13 Gregorian
    from datetime import date

    from scripts.demography import parse_exact_gedcom_date

    assert parse_exact_gedcom_date("@#DJULIAN@ 29 FEB 1900") == date(1900, 3, 13)

    # Adopted child excluded from biological IBI and posthumous-father crisp errors;
    # uncertain ABT/BET marriage dates do not trigger inverted Hajnal warnings
    adopted_ged = "\n".join(
        [
            "0 HEAD",
            "1 GEDC",
            "2 VERS 5.5.1",
            "1 CHAR UTF-8",
            "0 @I1@ INDI",
            "1 NAME Ivan /Vetrov/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 1840",
            "1 DEAT",
            "2 DATE 01 JAN 1880",
            "1 FAMS @F1@",
            "0 @I2@ INDI",
            "1 NAME Marfa /Gromova/",
            "1 SEX F",
            "1 BIRT",
            "2 DATE ABT 1852",
            "1 DEAT",
            "2 DATE 1910",
            "1 FAMS @F1@",
            "0 @I3@ INDI",
            "1 NAME Petr /Vetrov/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 10 JAN 1878",
            "1 FAMC @F1@",
            "0 @I4@ INDI",
            "1 NAME Adopted /Vetrov/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 10 MAY 1885",
            "1 FAMC @F1@",
            "2 PEDI ADOPTED",
            "0 @F1@ FAM",
            "1 HUSB @I1@",
            "1 WIFE @I2@",
            "1 MARR",
            "2 DATE BET 1870 AND 1885",
            "1 CHIL @I3@",
            "1 CHIL @I4@",
            "0 TRLR",
            "",
        ]
    )
    adop_rep = validate_gedcom(parse_gedcom(adopted_ged), reference_year=2026)
    assert adop_rep["valid"] is True, adop_rep["errors"]
    assert not any("married young" in w or "late marriage" in w for w in adop_rep["demography"]["fuzzy_warnings"])
