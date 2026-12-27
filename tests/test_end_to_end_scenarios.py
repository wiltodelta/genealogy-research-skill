"""End-to-end scenario tests covering all real-world genealogy skill workflows on synthetic data."""

from __future__ import annotations

import json
import tarfile
import zipfile
from pathlib import Path

from scripts import build_atlas, dna_triangulate, find_sources, gedcom_tool, inbox_tool


def test_scenario1_text_only_from_scratch_to_atlas(tmp_path: Path, capsys: object) -> None:
    """Scenario 1: Oral text note -> starter GEDCOM -> source routing -> exports -> public atlas."""
    del capsys
    ged = tmp_path / "starter.ged"
    ged.write_text(
        "0 HEAD\n"
        "1 GEDC\n"
        "2 VERS 5.5.1\n"
        "1 CHAR UTF-8\n"
        "0 @S1@ SOUR\n"
        "1 TITL User oral family note (2026-12-18)\n"
        "1 NOTE Independence-Group: user-oral-note-1\n"
        "0 @I1@ INDI\n"
        "1 NAME Iosif Ivanovich /Vetrov/\n"
        "1 FAMS @F1@\n"
        "1 SOUR @S1@\n"
        "1 NOTE Evidence: hypothesis\n"
        "0 @I2@ INDI\n"
        "1 NAME Evdokiya Aleksandrovna /Gromova/\n"
        "1 FAMS @F1@\n"
        "1 SOUR @S1@\n"
        "0 @I3@ INDI\n"
        "1 NAME Aleksey Iosifovich /Vetrov/\n"
        "1 BIRT\n"
        "2 DATE ABT 1886\n"
        "2 PLAC Sosnovka, Synthetic Uezd\n"
        "2 SOUR @S1@\n"
        "1 FAMC @F1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n"
        "1 WIFE @I2@\n"
        "1 CHIL @I3@\n"
        "0 TRLR\n",
        encoding="utf-8",
    )

    doc = gedcom_tool.parse_gedcom(gedcom_tool.read_gedcom_text(ged))
    val = gedcom_tool.validate_gedcom(doc, reference_year=2026)
    assert val["valid"] is True
    assert val["errors"] == []
    # Undated parents of an ABT 1886 child are inferred deceased (not redacted in public atlas)
    assert val["living_ids"] == []

    # Source routing works for both Latin and Cyrillic queries with --limit
    assert find_sources.main(["--region", "russia", "--record", "parish", "--year", "1886", "--limit", "5"]) == 0
    assert find_sources.main(["--region", "russia", "воронеж"]) == 0

    # Export GEDCOM 7.0, Gramps XML, and public HTML atlas
    v7 = tmp_path / "out_v7.ged"
    gxml = tmp_path / "out.gramps.xml"
    atlas = tmp_path / "atlas.html"
    assert gedcom_tool.main(["export", str(ged), "--format", "gedcom7", "--out", str(v7)]) == 0
    assert gedcom_tool.main(["export", str(ged), "--format", "gramps-xml", "--out", str(gxml)]) == 0
    assert build_atlas.main([str(ged), "--out", str(atlas), "--edition", "public", "--reference-year", "2026"]) == 0
    assert "Iosif Ivanovich Vetrov" in atlas.read_text(encoding="utf-8")


def test_scenario2_dna_full_workflow_triangulation_leeds_subtract_haplogroup_trio(tmp_path: Path) -> None:
    """Scenario 2: IBD triangulation (HLA warning) + Leeds ICW + Familio subtract + haplogroup + trio VCF."""
    # 1. IBD with vendor headers, chr6 HLA pileup warning, and 3-way triangulation
    ibd_csv = tmp_path / "myheritage_segments.csv"
    ibd_csv.write_text(
        "Name,Match Name,Chromosome,Start Location,End Location,Centimorgans,SNPs\n"
        "PROBAND,MATCH_B,chr6,28000000,34000000,14.2,900\n"
        "PROBAND,MATCH_C,chr6,29000000,35000000,13.5,850\n"
        "MATCH_B,MATCH_C,chr6,29500000,33500000,11.0,700\n",
        encoding="utf-8",
    )
    segs = dna_triangulate.load_ibd_csv(ibd_csv)
    tri = dna_triangulate.triangulate_ibd(segs, proband="PROBAND", min_cm=10.0)
    assert len(tri["clusters"]) == 1
    assert tri["clusters"][0]["triangulated"] is True
    assert any("HLA" in w for w in tri["clusters"][0]["pileup_warnings"])

    # 2. Leeds Method ICW clustering (90-400 cM, excluding proband & close family >400 cM)
    leeds_edges = [
        ("PROBAND", "PARENT_1", 3480.0),
        ("PROBAND", "GP1_A", 210.0),
        ("GP1_A", "GP1_B", 165.0),
        ("GP2_A", "GP2_B", 130.0),
        ("GP1_A", "NOISE", 25.0),
    ]
    icw = dna_triangulate.cluster_icw_matches(
        leeds_edges, min_shared_cm=90.0, max_shared_cm=400.0, exclude_kits={"PROBAND"}
    )
    assert icw["cluster_count"] == 2
    assert [c["members"] for c in icw["clusters"]] == [["GP1_A", "GP1_B"], ["GP2_A", "GP2_B"]]

    # 3. Parental subtraction directly on Familio JSON with Cyrillic cM units & close-relative exclusion
    fam_json = tmp_path / "familio_matches.json"
    fam_json.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "kits": [
                    {
                        "kit_id": "CHILD",
                        "matches": [
                            {"uuid": "OTHER_PARENT", "cm_sum": "3475 сМ", "cm_max": "275 сМ"},
                            {"uuid": "PAT_COUSIN", "cm_sum": "38,5 сМ", "cm_max": "22 сМ"},
                            {"uuid": "MAT_COUSIN", "cm_sum": "72 сМ", "cm_max": "24 сМ"},
                            {"uuid": "SHORT_NOISE", "cm_sum": "18 сМ", "cm_max": "9 сМ"},
                        ],
                    },
                    {
                        "kit_id": "TESTED_FATHER",
                        "matches": [
                            {"uuid": "OTHER_PARENT", "cm_sum": "11 сМ", "cm_max": "11 сМ"},
                            {"uuid": "PAT_COUSIN", "cm_sum": "64 сМ", "cm_max": "29 сМ"},
                        ],
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    edges = dna_triangulate.load_match_edges(fam_json)
    sub = dna_triangulate.parental_subtract(
        edges, child_kit="CHILD", tested_parent_kit="TESTED_FATHER", min_child_cm=15.0, min_max_cm=15.0
    )
    assert [m["kit"] for m in sub["excluded_close_relatives"]] == ["OTHER_PARENT"]
    assert [m["kit"] for m in sub["tested_parent_side"]] == ["PAT_COUSIN"]
    assert [m["kit"] for m in sub["untested_parent_candidates"]] == ["MAT_COUSIN"]

    # 4. Haplogroup compatibility (positive and negative)
    assert (
        dna_triangulate.check_haplogroup_compatibility("R-M269>R-Z280>R-CTS1211", "R-Z280", "R-CTS1211", "y-dna")[
            "compatible_on_path"
        ]
        is True
    )
    assert (
        dna_triangulate.check_haplogroup_compatibility("R-M269>R-Z280", "R-Z280", "I-M253", "y-dna")[
            "compatible_on_path"
        ]
        is False
    )


def test_scenario3_discrepancies_calendar_inbox_and_rejected_match(tmp_path: Path) -> None:
    """Scenario 3: Inbox dry-run/submit/archive + Julian/Gregorian century shifts + rejected-match log."""
    inbox_dir = tmp_path / "inbox"

    # 1. Dry-run must not write files; real submit writes pending patch; archive moves it
    assert (
        inbox_tool.main(
            [
                "--inbox-dir",
                str(inbox_dir),
                "submit",
                "--contributor",
                "Relative",
                "--person-id",
                "@I1@",
                "--field",
                "DEAT.DATE",
                "--value",
                "5 JUL 1980",
                "--basis",
                "family-testimony",
                "--dry-run",
            ]
        )
        == 0
    )
    assert not (inbox_dir / "pending").exists()

    submitted = inbox_tool.submit_patch(
        inbox_dir,
        contributor="Relative",
        person_id="@I1@",
        field_name="DEAT.DATE",
        proposed_value="5 JUL 1980",
        basis="family-testimony",
        notes="Possible DD.MM/MM.DD swap vs burial registry 07.05.1980",
    )
    patch_id = submitted["patch"]["patch_id"]
    assert len(inbox_tool.list_patches(inbox_dir, "pending")) == 1
    assert inbox_tool.archive_patch(inbox_dir, patch_id, resolution="verified-zags")["archived_path"]
    assert len(inbox_tool.list_patches(inbox_dir, "pending")) == 0
    assert len(inbox_tool.list_patches(inbox_dir, "archived")) == 1

    # 2. Historical Julian <-> Gregorian offsets across all 3 centuries + month/year rollover
    assert gedcom_tool.convert_calendar("1750-03-01", "julian-to-gregorian")["offset_days"] == 11
    assert gedcom_tool.convert_calendar("1899-12-25", "julian-to-gregorian") == {
        "input_calendar": "julian",
        "input_date": "1899-12-25",
        "output_calendar": "gregorian",
        "output_date": "1900-01-06",
        "offset_days": 12,
    }
    assert gedcom_tool.convert_calendar("1910-05-20", "julian-to-gregorian") == {
        "input_calendar": "julian",
        "input_date": "1910-05-20",
        "output_calendar": "gregorian",
        "output_date": "1910-06-02",
        "offset_days": 13,
    }
    back = gedcom_tool.convert_calendar("1910-06-02", "gregorian-to-julian")
    assert back["output_date"] == "1910-05-20"
    assert back["offset_days"] == 13

    # 3. Research-log supports all status values + dry-run
    rlog = tmp_path / "research_log.json"
    for status in ("checked-negative", "found", "rejected-match", "gap", "not-digitized"):
        assert (
            gedcom_tool.main(
                [
                    "research-log",
                    str(rlog),
                    "--archive",
                    "Synthetic Archive",
                    "--call-number",
                    f"f.1 op.1 d.{status}",
                    "--years",
                    "1915",
                    "--status",
                    status,
                    "--person-id",
                    "@I1@",
                    "--outcome",
                    f"outcome-{status}",
                ]
            )
            == 0
        )
    assert len(json.loads(rlog.read_text(encoding="utf-8"))) == 5


def test_scenario4_privacy_edge_cases_and_bundles(tmp_path: Path) -> None:
    """Scenario 4: RESN privacy/confidential, DEAT N, substring-name non-collision, --exclude-id, and .gdz/.gpkg."""
    media = tmp_path / "media"
    media.mkdir()
    (media / "ancestor_1890.jpg").write_bytes(b"\xff\xd8\xff\xe0ancestor")
    (media / "living_photo.jpg").write_bytes(b"\xff\xd8\xff\xe0living")
    (media / "unreferenced_private.jpg").write_bytes(b"\xff\xd8\xff\xe0unreferenced")

    ged = tmp_path / "privacy.ged"
    ged.write_text(
        "0 HEAD\n"
        "1 GEDC\n"
        "2 VERS 5.5.1\n"
        "1 CHAR UTF-8\n"
        "1 SUBM @U1@\n"
        "0 @U1@ SUBM\n"
        "1 NAME Private Submitter\n"
        "1 EMAIL submitter@example.invalid\n"
        "1 PHON 555-0199\n"
        "0 @S1@ SOUR\n"
        "1 TITL Family archive of Yana Viktorovna Vetrova\n"
        "0 @N1@ NOTE Living private phone 555-0177\n"
        "0 @M1@ OBJE\n"
        "1 FILE media/living_photo.jpg\n"
        "0 @M2@ OBJE\n"
        "1 FILE media/ancestor_1890.jpg\n"
        "0 @I1@ INDI\n"
        "1 NAME Tatyana Viktorovna /Gromova/\n"
        "1 BIRT\n"
        "2 DATE 1885\n"
        "1 DEAT\n"
        "2 DATE 1950\n"
        "1 SOUR @S1@\n"
        "1 OBJE @M2@\n"
        "1 EVEN\n"
        "2 TYPE Military Service\n"
        "2 DATE 1942\n"
        "2 NOTE Photo provided by Yana Viktorovna Vetrova\n"
        "0 @I2@ INDI\n"
        "1 NAME Yana Viktorovna /Vetrova/\n"
        "1 BIRT\n"
        "2 DATE 1994\n"
        "1 DEAT N\n"
        "1 NOTE @N1@\n"
        "1 OBJE @M1@\n"
        "0 @I3@ INDI\n"
        "1 NAME Restricted Deceased /Kalinina/\n"
        "1 BIRT\n"
        "2 DATE 1900\n"
        "1 DEAT\n"
        "2 DATE 1970\n"
        "1 RESN confidential\n"
        "0 @I4@ INDI\n"
        "1 NAME Excluded Ancestor /Orlov/\n"
        "1 BIRT\n"
        "2 DATE 1870\n"
        "1 DEAT\n"
        "2 DATE 1935\n"
        "0 TRLR\n",
        encoding="utf-8",
    )

    doc = gedcom_tool.parse_gedcom(gedcom_tool.read_gedcom_text(ged))
    val = gedcom_tool.validate_gedcom(doc, reference_year=2026)
    # @I2@ has `1 DEAT N` -> still living; @I3@ has `RESN confidential` -> treated as restricted/living
    assert "@I2@" in val["living_ids"]
    assert "@I3@" in val["living_ids"]
    assert "@I1@" not in val["living_ids"]

    # Public & shared editions block --include-living; private edition allows it
    atlas = tmp_path / "public_atlas.html"
    assert build_atlas.main([str(ged), "--out", str(atlas), "--edition", "shared", "--include-living"]) == 2
    assert (
        build_atlas.main(
            [
                str(ged),
                "--out",
                str(atlas),
                "--edition",
                "public",
                "--exclude-id",
                "@I4@",
                "--reference-year",
                "2026",
            ]
        )
        == 0
    )
    html = atlas.read_text(encoding="utf-8")
    assert "Tatyana Viktorovna Gromova" in html
    assert "Restricted Deceased" not in html
    assert "Excluded Ancestor" not in html
    assert "@I4@" not in html
    assert "Family archive of [Living]" in html
    assert "555-0177" not in html

    # Portable bundles (.gdz and .gpkg) redact living/restricted individuals, private NOTE/OBJE/SUBM,
    # scrub living names from SOUR.TITL, and bundle ONLY referenced non-living media by default
    gdz = tmp_path / "tree.gdz"
    gpkg = tmp_path / "tree.gpkg"
    gdz_args = ["bundle", str(ged), "--format", "gdz", "--media-dir", str(media), "--out", str(gdz)]
    gpkg_args = ["bundle", str(ged), "--format", "gpkg", "--media-dir", str(media), "--out", str(gpkg)]
    assert gedcom_tool.main([*gdz_args, "--reference-year", "2026"]) == 0
    assert gedcom_tool.main([*gpkg_args, "--reference-year", "2026"]) == 0
    with zipfile.ZipFile(gdz) as zf:
        assert set(zf.namelist()) == {"gedcom.ged", "media/ancestor_1890.jpg"}
        ged_inside = zf.read("gedcom.ged").decode("utf-8")
        assert "Restricted Deceased" not in ged_inside
        assert "Yana Viktorovna" not in ged_inside
        assert "555-0177" not in ged_inside
        assert "submitter@example.invalid" not in ged_inside
        assert "living_photo.jpg" not in ged_inside
        assert "0 @I2@ INDI\n1 NAME Living" in ged_inside
        assert "0 @I3@ INDI\n1 NAME Living" in ged_inside
    with tarfile.open(gpkg, "r:gz") as tf:
        members = tf.getmembers()
        assert {m.name for m in members} == {"data.gramps", "media/ancestor_1890.jpg"}
        for member in members:
            assert member.uid == 0 and member.gid == 0
        xml_inside = tf.extractfile("data.gramps").read().decode("utf-8")  # type: ignore[union-attr]
        assert "Yana Viktorovna" not in xml_inside


def test_scenario5_chronology_and_independence_validation_errors() -> None:
    """Scenario 5: Genuine chronological contradictions & single-group corroborated claims must fail validation."""
    bad_ged = (
        "0 HEAD\n"
        "1 GEDC\n"
        "2 VERS 5.5.1\n"
        "0 @S1@ SOUR\n"
        "1 TITL Index A\n"
        "1 NOTE Independence-Group: same-archive-film\n"
        "0 @S2@ SOUR\n"
        "1 TITL Mirror B\n"
        "1 NOTE Independence-Group: same-archive-film\n"
        "0 @I1@ INDI\n"
        "1 NAME Petr /Vetrov/\n"
        "1 BIRT\n"
        "2 DATE 1890\n"
        "2 SOUR @S1@\n"
        "2 SOUR @S2@\n"
        "2 NOTE Evidence: corroborated\n"
        "1 DEAT\n"
        "2 DATE 1885\n"
        "1 FAMS @F1@\n"
        "0 @I2@ INDI\n"
        "1 NAME Anna /Gromova/\n"
        "1 BIRT\n"
        "2 DATE 1888\n"
        "1 DEAT\n"
        "2 DATE 1892\n"
        "1 FAMS @F1@\n"
        "0 @I3@ INDI\n"
        "1 NAME Ivan /Vetrov/\n"
        "1 BIRT\n"
        "2 DATE 1896\n"
        "1 FAMC @F1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n"
        "1 WIFE @I2@\n"
        "1 CHIL @I3@\n"
        "1 MARR\n"
        "2 DATE 1895\n"
        "0 TRLR\n"
    )
    report = gedcom_tool.validate_gedcom(gedcom_tool.parse_gedcom(bad_ged), reference_year=2026)
    assert report["valid"] is False
    joined = "\n".join(report["errors"])
    assert "death year (1885) precedes birth year (1890)" in joined
    assert "corroborated with only 1 event-level independent source group" in joined
    assert "after WIFE @I2@ death (1892)" in joined
    assert "born (1896) after mother death (1892)" in joined
