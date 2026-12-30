from __future__ import annotations

import json
import tarfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from scripts.gedcom_tool import (
    append_research_log,
    build_bundle,
    build_media_manifest,
    convert_calendar,
    export_gedcom7,
    export_gramps_xml,
    is_living,
    main,
    parse_gedcom,
    read_gedcom_text,
    record_update,
    redact_gedcom_document,
    validate_gedcom,
    verify_media_manifest,
    verify_restoration_manifest,
)

FIXTURE_GED = Path(__file__).parent / "fixtures" / "sample_family.ged"


def test_validate_synthetic_gedcom_clean() -> None:
    doc = parse_gedcom(FIXTURE_GED.read_text(encoding="utf-8"))
    report = validate_gedcom(doc, reference_year=2026)
    assert report["valid"] is True
    assert report["errors"] == []
    assert report["counts"]["individuals"] == 4
    assert report["living_ids"] == ["@I4@"]


def test_is_living_respects_resn_first_deat_n_and_date_ranges() -> None:
    ged = """0 HEAD
1 CHAR UTF-8
0 @I1@ INDI
1 NAME Alive /Vetrov/
1 BIRT
2 DATE 1900
1 DEAT N
0 @I2@ INDI
1 NAME Confidential /Vetrov/
1 BIRT
2 DATE 1890
1 DEAT
2 DATE 1950
1 RESN confidential
0 @I3@ INDI
1 NAME Range /Vetrov/
1 BIRT
2 DATE BET 1910 AND 1935
0 @I4@ INDI
1 NAME After /Vetrov/
1 BIRT
2 DATE AFT 1900
0 TRLR
"""
    doc = parse_gedcom(ged)
    # 1 DEAT N -> not dead, born 1900 -> >105 yrs in 2026 -> False unless living; wait: 2026-1900=126 >= 105 -> False.
    # Let's check with reference_year=1990 where 1990-1900=90 < 105 -> True!
    assert is_living(doc.by_xref["@I1@"], reference_year=1990, doc=doc) is True
    # RESN confidential overrides DEAT
    assert is_living(doc.by_xref["@I2@"], reference_year=2026, doc=doc) is True
    # BET 1910 AND 1935 uses latest year 1935 -> 2026-1935=91 < 105 -> True
    assert is_living(doc.by_xref["@I3@"], reference_year=2026, doc=doc) is True
    # AFT 1900 -> conservatively True
    assert is_living(doc.by_xref["@I4@"], reference_year=2026, doc=doc) is True


def test_validate_catches_broken_pointer_chronology_slavic_homonym_and_same_indep_group() -> None:
    bad_ged = """0 HEAD
1 CHAR UTF-8
0 @S1@ SOUR
1 TITL FamilySearch Index Row
1 NOTE Independence-Group: sosnovka-1892-act14
0 @S2@ SOUR
1 TITL Wikimedia Commons Mirror of Same Scan
1 NOTE Independence-Group: sosnovka-1892-act14
0 @S3@ SOUR
1 TITL Unrelated Person Source
0 @I1@ INDI
1 NAME Иванъ /Вѣтровъ/
1 SOUR @S3@
1 BIRT
2 DATE 1900
2 SOUR @S1@
2 SOUR @S2@
2 NOTE Evidence: corroborated
1 DEAT
2 DATE 1890
1 FAMC @F99@
0 @I2@ INDI
1 NAME Иван Петрович /Ветров/
1 BIRT
2 DATE 1902
0 TRLR
"""
    doc = parse_gedcom(bad_ged)
    report = validate_gedcom(doc, reference_year=2026)
    assert report["valid"] is False
    assert any("broken FAMC pointer @F99@" in e for e in report["errors"])
    assert any("death year (1890) precedes birth year (1900)" in e for e in report["errors"])
    # Unrelated person-level @S3@ must NOT satisfy event-level corroborated check!
    assert any("claims corroborated with only 1 event-level independent source group" in e for e in report["errors"])
    # Slavic/pre-reform Cyrillic homonym match (Иванъ Вѣтровъ vs Иван Петрович Ветров)
    assert len(report["homonym_candidates"]) == 1


def test_media_manifest_and_verify_manifest(tmp_path: Path) -> None:
    media = tmp_path / "media"
    media.mkdir()
    sample = media / "scan_01.txt"
    sample.write_bytes(b"synthetic scan payload")
    Image.new("L", (320, 240), color=200).save(media / "portrait.png")

    manifest = build_media_manifest(media)
    m_path = tmp_path / "media-manifest.json"
    m_path.write_text(json.dumps(manifest), encoding="utf-8")

    ok = verify_media_manifest(m_path, media_dir=media)
    assert ok["valid"] is True
    assert ok["verified"] == 2

    sample.write_bytes(b"tampered")
    bad = verify_media_manifest(m_path, media_dir=media)
    assert bad["valid"] is False
    assert bad["mismatched"] == ["scan_01.txt"]


def test_export_gedcom7_preserves_cont_conc_order_and_redacts_living() -> None:
    ged = """0 HEAD
1 CHAR UTF-8
0 @I1@ INDI
1 NAME Petr /Vetrov/
1 BIRT
2 DATE 1892
1 DEAT
2 DATE 1943
1 NOTE First line
2 CONT Second
2 CONC  part
0 @I2@ INDI
1 NAME Marina /Vetrov/
1 BIRT
2 DATE 1988
1 RESN privacy
0 TRLR
"""
    doc = parse_gedcom(ged)
    redacted, count = redact_gedcom_document(doc, reference_year=2026)
    assert count == 1
    ged7 = export_gedcom7(redacted)
    assert "1 NOTE First line\n2 CONT Second part\n" in ged7
    assert "Marina" not in ged7
    assert "1 NAME Living //" in ged7

    xml_out = export_gramps_xml(redacted)
    root = ET.fromstring(xml_out)
    assert root.tag.endswith("database")
    assert "Marina" not in xml_out


def test_bundle_gdz_gpkg_scrubs_tar_owner_and_blocks_overwrite(tmp_path: Path) -> None:
    doc = parse_gedcom(FIXTURE_GED.read_text(encoding="utf-8"))
    media = tmp_path / "media"
    media.mkdir()
    (media / "act14.txt").write_text("synthetic scan", encoding="utf-8")

    # Private backup mode (--include-living -> redact_living=False) bundles all media files
    gdz_path = tmp_path / "family.gdz"
    build_bundle(doc, gdz_path, "gdz", media_dir=media, redact_living=False)
    with zipfile.ZipFile(gdz_path) as zf:
        assert set(zf.namelist()) == {"gedcom.ged", "media/act14.txt"}

    gpkg_path = tmp_path / "family.gpkg"
    build_bundle(doc, gpkg_path, "gpkg", media_dir=media, redact_living=False)
    with tarfile.open(gpkg_path, "r:gz") as tf:
        members = tf.getmembers()
        assert {m.name for m in members} == {"data.gramps", "media/act14.txt"}
        assert all(m.uname == "" and m.uid == 0 for m in members)

    # Redacted mode (default) excludes unreferenced media files
    gdz_redacted = tmp_path / "family_redacted.gdz"
    build_bundle(doc, gdz_redacted, "gdz", media_dir=media, redact_living=True)
    with zipfile.ZipFile(gdz_redacted) as zf:
        assert set(zf.namelist()) == {"gedcom.ged"}

    # CLI refuses to overwrite input GEDCOM in place
    ged_copy = tmp_path / "tree.ged"
    ged_copy.write_text(FIXTURE_GED.read_text(encoding="utf-8"), encoding="utf-8")
    assert main(["export", str(ged_copy), "--format", "gedcom7", "--out", str(ged_copy)]) == 2


def test_calendar_converter_research_log_and_cp1251(tmp_path: Path) -> None:
    assert convert_calendar("1750-05-10", "julian-to-gregorian")["output_date"] == "1750-05-21"
    assert convert_calendar("1892-03-12", "julian-to-gregorian")["output_date"] == "1892-03-24"
    assert convert_calendar("1910-03-12", "julian-to-gregorian")["output_date"] == "1910-03-25"
    assert convert_calendar("1892-03-24", "gregorian-to-julian")["output_date"] == "1892-03-12"

    rlog = tmp_path / "research_log.json"
    res = append_research_log(
        rlog,
        archive="Synthetic Archive",
        call_number="f.10 op.1 d.5",
        years="1890-1895",
        roles_indexed="child, parents",
        query_variants=["Ветров", "Вѣтров"],
        outcome="no-hit-in-index",
        control_query="Gromov 1895 -> found",
    )
    assert res["total_entries"] == 1

    cp1251_ged = tmp_path / "win1251.ged"
    cp1251_ged.write_bytes("0 HEAD\n1 CHAR ANSI\n0 @I1@ INDI\n1 NAME Петр /Ветров/\n0 TRLR\n".encode("cp1251"))
    assert "Петр /Ветров/" in read_gedcom_text(cp1251_ged)

    assert main(["calendar", "1892-03-12", "--to", "gregorian"]) == 0
    upd_log = tmp_path / "updates_log.json"
    assert main(["record-update", str(upd_log), "--kind", "research", "--title", "T", "--summary", "S"]) == 0
    assert record_update(upd_log, "dna", "T2", "S2", dry_run=True)["dry_run"] is True


def test_validate_flags_unlinked_and_unreferenced_obje_and_rejected_match_log(tmp_path: Path) -> None:
    ged = (
        "0 HEAD\n"
        "1 GEDC\n"
        "2 VERS 5.5.1\n"
        "0 @I1@ INDI\n"
        "1 NAME Petr /Vetrov/\n"
        "1 BIRT\n"
        "2 DATE 1890\n"
        "0 @O1@ OBJE\n"
        "1 FILE orphan_scan.jpg\n"
        "0 TRLR\n"
    )
    report = validate_gedcom(parse_gedcom(ged), reference_year=2026)
    assert report["unlinked_ids"] == ["@I1@"]
    assert report["unreferenced_obje_ids"] == ["@O1@"]
    assert report["counts"]["unlinked_individuals"] == 1
    assert report["counts"]["unreferenced_objects"] == 1

    rlog = tmp_path / "rejected_log.json"
    assert (
        main(
            [
                "research-log",
                str(rlog),
                "--archive",
                "Synthetic Archive",
                "--call-number",
                "f.1 op.1 d.2",
                "--years",
                "1915",
                "--roles-indexed",
                "groom, bride",
                "--status",
                "rejected-match",
                "--rejected-reason",
                "Different patronymic and neighboring village on primary scan",
                "--outcome",
                "excluded-homonym",
            ]
        )
        == 0
    )
    entries = json.loads(rlog.read_text(encoding="utf-8"))
    assert entries[0]["status"] == "rejected-match"
    assert "Different patronymic" in entries[0]["rejected_reason"]


def test_validate_honors_bef_aft_modifiers_and_historical_parent_living(tmp_path: Path) -> None:
    ged = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n"
        "0 @I1@ INDI\n1 NAME Iosif /Vetrov/\n1 FAMS @F1@\n"
        "0 @I2@ INDI\n1 NAME Evdokiya /Gromova/\n1 DEAT\n2 DATE 1912\n1 FAMS @F1@\n"
        "0 @I3@ INDI\n1 NAME Marfa /Vetrova/\n1 BIRT\n2 DATE BEF JUN 1913\n1 DEAT\n2 DATE 3 JUN 1913\n1 FAMC @F1@\n"
        "0 @I4@ INDI\n1 NAME Aleksey /Vetrov/\n1 BIRT\n2 DATE ABT 1886\n1 FAMC @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 WIFE @I2@\n1 CHIL @I3@\n1 CHIL @I4@\n"
        "0 TRLR\n"
    )
    report = validate_gedcom(parse_gedcom(ged), reference_year=2026)
    assert report["valid"] is True
    assert report["errors"] == []
    # Undated father @I1@ has child born ABT 1886 (>110 years ago) -> inferred deceased
    assert "@I1@" not in report["living_ids"]

    # Symmetric offset_days in calendar --to julian and optional --roles-indexed + --person-id in research-log
    cal = convert_calendar("1910-05-26", "gregorian-to-julian")
    assert cal["output_date"] == "1910-05-13"
    assert cal["offset_days"] == 13

    rlog = tmp_path / "rlog_person.json"
    assert (
        main(
            [
                "research-log",
                str(rlog),
                "--archive",
                "Synthetic Parish",
                "--call-number",
                "f.1 d.2",
                "--years",
                "1915",
                "--status",
                "rejected-match",
                "--person-id",
                "@I4@",
                "--outcome",
                "neighbor-homonym",
            ]
        )
        == 0
    )
    loaded = json.loads(rlog.read_text(encoding="utf-8"))
    assert loaded[0]["person_id"] == "@I4@"
    assert loaded[0]["roles_indexed"] == ""

    # Invalid Julian Feb 29 in non-leap year fails; valid Julian 1900-02-29 succeeds; research-log --list & gated
    with pytest.raises(ValueError, match="Invalid Julian calendar date"):
        convert_calendar("1891-02-29", "julian-to-gregorian")
    assert convert_calendar("1900-02-29", "julian-to-gregorian")["output_date"] == "1900-03-13"
    assert (
        main(
            [
                "research-log",
                str(rlog),
                "--archive",
                "Gated Portal",
                "--call-number",
                "f.2 d.3",
                "--years",
                "1886",
                "--status",
                "gated",
                "--outcome",
                "paid-pass-required",
            ]
        )
        == 0
    )
    assert main(["research-log", str(rlog), "--list", "--status", "gated"]) == 0
    assert main(["validate", str(FIXTURE_GED), "--summary"]) == 0


def test_verify_restoration_manifest_and_bundle_includes_derivatives(tmp_path: Path) -> None:
    import hashlib

    archive = tmp_path / "archive"
    orig = archive / "media" / "photos" / "ancestor.jpg"
    rest = archive / "media" / "restored" / "ancestor.webp"
    col = archive / "media" / "colorized" / "ancestor.webp"
    living_orig = archive / "media" / "photos" / "living.jpg"
    living_rest = archive / "media" / "restored" / "living.webp"
    for p, data in (
        (orig, b"ancestor-original-bytes"),
        (rest, b"ancestor-restored-webp"),
        (col, b"ancestor-colorized-webp"),
        (living_orig, b"living-original-bytes"),
        (living_rest, b"living-restored-webp"),
    ):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def _sha(b: bytes) -> str:
        return hashlib.sha256(b).hexdigest()

    media_manifest = {
        "items": [
            {"rin": "M1", "rel_path": "media/photos/ancestor.jpg", "sha256": _sha(b"ancestor-original-bytes")},
            {"rin": "M2", "rel_path": "media/photos/living.jpg", "sha256": _sha(b"living-original-bytes")},
        ]
    }
    media_manifest_path = archive / "media_manifest.json"
    media_manifest_path.write_text(json.dumps(media_manifest), encoding="utf-8")

    rest_manifest = {
        "schema_version": "1.0",
        "default_view": "restored",
        "entries": {
            "M1": {
                "rin": "M1",
                "category": "family_historical_photo",
                "source_rel_path": "media/photos/ancestor.jpg",
                "source_sha256": _sha(b"ancestor-original-bytes"),
                "model": "gemini-2.5-flash-image",
                "approved_at": "2026-12-20T12:00:00Z",
                "restored": {
                    "rel_path": "media/restored/ancestor.webp",
                    "width": 800,
                    "height": 600,
                    "bytes": len(b"ancestor-restored-webp"),
                    "sha256": _sha(b"ancestor-restored-webp"),
                },
                "colorized": {
                    "rel_path": "media/colorized/ancestor.webp",
                    "width": 800,
                    "height": 600,
                    "bytes": len(b"ancestor-colorized-webp"),
                    "sha256": _sha(b"ancestor-colorized-webp"),
                },
            }
        },
    }
    rest_path = archive / "restoration_manifest.json"
    rest_path.write_text(json.dumps(rest_manifest), encoding="utf-8")

    ok = verify_restoration_manifest(rest_path, media_manifest_path=media_manifest_path, archive_root=archive)
    assert ok["valid"] is True
    assert ok["verified_derivatives"] == 2
    assert (
        main(
            [
                "verify-restorations",
                str(rest_path),
                "--media-manifest",
                str(media_manifest_path),
                "--archive-root",
                str(archive),
            ]
        )
        == 0
    )

    # Blocked category, wrong prefix, and SHA mismatch must fail
    bad_manifest = json.loads(json.dumps(rest_manifest))
    bad_manifest["entries"]["M1"]["category"] = "archival_document"
    bad_manifest["entries"]["M1"]["restored"]["rel_path"] = "media/other/ancestor.webp"
    bad_manifest["entries"]["M1"]["colorized"]["sha256"] = "0" * 64
    bad_path = archive / "bad_restorations.json"
    bad_path.write_text(json.dumps(bad_manifest), encoding="utf-8")
    bad = verify_restoration_manifest(bad_path, media_manifest_path=media_manifest_path, archive_root=archive)
    assert bad["valid"] is False
    assert any("Blocked category" in e for e in bad["errors"])
    assert any("media/restored/" in e for e in bad["errors"])
    assert any("SHA-256 mismatch" in e for e in bad["errors"])
    assert main(["verify-restorations", str(bad_path), "--archive-root", str(archive)]) == 1

    # Bundle includes referenced restored/colorized derivatives for deceased, excludes living
    ged = archive / "family.ged"
    ged.write_text(
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n"
        "0 @M1@ OBJE\n1 FILE media/photos/ancestor.jpg\n"
        "0 @M2@ OBJE\n1 FILE media/photos/living.jpg\n"
        "0 @I1@ INDI\n1 NAME Petr /Vetrov/\n1 BIRT\n2 DATE 1890\n1 DEAT\n2 DATE 1945\n1 OBJE @M1@\n"
        "0 @I2@ INDI\n1 NAME Marina /Vetrova/\n1 BIRT\n2 DATE 1995\n1 OBJE @M2@\n"
        "0 TRLR\n",
        encoding="utf-8",
    )
    out_gdz = tmp_path / "export.gdz"
    assert (
        main(
            [
                "bundle",
                str(ged),
                "--format",
                "gdz",
                "--media-dir",
                str(archive / "media"),
                "--restorations",
                str(rest_path),
                "--out",
                str(out_gdz),
                "--reference-year",
                "2026",
            ]
        )
        == 0
    )
    with zipfile.ZipFile(out_gdz) as zf:
        names = set(zf.namelist())
    assert "media/photos/ancestor.jpg" in names
    assert "media/restored/ancestor.webp" in names
    assert "media/colorized/ancestor.webp" in names
    assert "media/photos/living.jpg" not in names
    assert "media/restored/living.webp" not in names


def test_validate_catches_cycles_invalid_calendar_dates_empty_family_and_after_trlr() -> None:
    ged = (
        "0 HEAD\n"
        "1 GEDC\n"
        "2 VERS 5.5.1\n"
        "0 @I1@ INDI\n"
        "1 NAME Petr /Vetrov/\n"
        "1 BIRT\n"
        "2 DATE 30 FEB 1890\n"
        "1 DEAT\n"
        "2 DATE 29 FEB 1900\n"
        "1 FAMS @F1@\n"
        "1 FAMC @F2@\n"
        "0 @I2@ INDI\n"
        "1 NAME Ivan /Vetrov/\n"
        "1 BIRT\n"
        "2 DATE @#DJULIAN@ 29 FEB 1900\n"
        "1 FAMS @F2@\n"
        "1 FAMC @F1@\n"
        "0 @F1@ FAM\n"
        "1 HUSB @I1@\n"
        "1 CHIL @I2@\n"
        "0 @F2@ FAM\n"
        "1 HUSB @I2@\n"
        "1 CHIL @I1@\n"
        "0 @F3@ FAM\n"
        "0 TRLR\n"
        "0 @I3@ INDI\n"
        "1 NAME Trailing /Record/\n"
        "0 TRLR\n"
    )
    report = validate_gedcom(parse_gedcom(ged), reference_year=2026)
    errs = "\n".join(report["errors"])
    warns = "\n".join(report["warnings"])
    assert "Records found after TRLR" in errs
    assert "@I1@: ancestor cycle detected" in errs
    assert "@I2@: ancestor cycle detected" in errs
    assert "@I1@: invalid calendar date '30 FEB 1890'" in errs
    assert "@I1@: invalid calendar date '29 FEB 1900'" in errs
    assert "@I2@: invalid calendar date" not in errs  # Julian 1900 IS a leap year
    assert "@F3@: empty family record" in warns


def test_export_json_csv_and_printable_reports_redact_living(tmp_path: Path) -> None:
    json_out = tmp_path / "tree.json"
    csv_out = tmp_path / "tree.csv"
    ahn_out = tmp_path / "ahnentafel.md"
    book_out = tmp_path / "family_book.md"

    assert (
        main(["export", str(FIXTURE_GED), "--format", "json", "--out", str(json_out), "--reference-year", "2026"]) == 0
    )
    assert main(["export", str(FIXTURE_GED), "--format", "csv", "--out", str(csv_out), "--reference-year", "2026"]) == 0
    assert (
        main(
            [
                "report",
                str(FIXTURE_GED),
                "--root",
                "@I3@",
                "--format",
                "ahnentafel",
                "--out",
                str(ahn_out),
                "--reference-year",
                "2026",
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "report",
                str(FIXTURE_GED),
                "--root",
                "@I3@",
                "--format",
                "family-book",
                "--out",
                str(book_out),
                "--reference-year",
                "2026",
            ]
        )
        == 0
    )

    exported_json = json.loads(json_out.read_text(encoding="utf-8"))
    assert len(exported_json["people"]) >= 3
    assert any("12 MAR 1892" in p["birth_date"] for p in exported_json["people"])
    assert "Marina" not in json_out.read_text(encoding="utf-8")  # living @I4@ redacted

    csv_text = csv_out.read_text(encoding="utf-8")
    assert "id,name,sex,birth_date" in csv_text
    assert "Marina" not in csv_text

    ahn_text = ahn_out.read_text(encoding="utf-8")
    assert "# Ahnentafel Ancestor Report" in ahn_text
    assert "## Generation 1" in ahn_text
    assert "## Generation 2" in ahn_text
    assert "**1. " in ahn_text
    assert "**2. " in ahn_text
    assert "Marina" not in ahn_text

    book_text = book_out.read_text(encoding="utf-8")
    assert "# Family History Book" in book_text
    assert "### 2. " in book_text
    assert "Marina" not in book_text


def test_bundle_redacts_internally_prunes_living_sources_and_conc_spacing(tmp_path: Path) -> None:
    import zipfile

    from scripts import strip_dot_slash_prefix
    from scripts.gedcom_tool import build_bundle, export_gedcom7, is_living, parse_gedcom, redact_gedcom_document

    # Path prefix stripper preserves '..' traversal segments and leading-dot filenames
    assert strip_dot_slash_prefix("../../secret.jpg") == "../../secret.jpg"
    assert strip_dot_slash_prefix("./media/.hidden.jpg") == "media/.hidden.jpg"

    ged = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @S_LIVE@ SOUR\n1 TITL Living Hospital Record\n"
        "0 @I1@ INDI\n1 NAME SecretPerson /Vetrov/\n1 SEX M\n1 BIRT\n2 DATE 1995\n2 SOUR @S_LIVE@\n"
        "1 DEAT\n2 NOTE Unverified rumor only\n"
        "0 @I2@ INDI\n1 NAME DeadAncestor /Vetrov/\n1 SEX M\n1 BIRT\n2 DATE 1890\n1 DEAT\n2 DATE 1960\n"
        "1 NOTE\n2 CONC Hello\n"
        "0 TRLR\n"
    )
    doc = parse_gedcom(ged)
    # Note-only bare DEAT does NOT mark a 1995-born person as deceased
    assert is_living(doc.by_xref["@I1@"], reference_year=2026, doc=doc) is True

    # Redaction prunes living-only SOUR records
    redacted, n_red = redact_gedcom_document(doc, reference_year=2026)
    assert n_red == 1
    assert "@S_LIVE@" not in redacted.by_xref

    # CONC on empty-valued NOTE inserts a space separator
    g7 = export_gedcom7(doc)
    assert "1 NOTE Hello" in g7
    assert "1 NOTEHello" not in g7

    # build_bundle(..., redact_living=True) redacts doc internally even when called via Python API
    out_gdz = tmp_path / "out.gdz"
    build_bundle(doc, out_gdz, "gdz", redact_living=True, reference_year=2026)
    with zipfile.ZipFile(out_gdz, "r") as zf:
        bundled_ged = zf.read("gedcom.ged").decode("utf-8")
    assert "SecretPerson" not in bundled_ged
    assert "Living Hospital Record" not in bundled_ged


def test_redaction_transitive_source_obje_csv_formula_calendar_and_gedcom7(tmp_path: Path) -> None:
    import pytest

    from scripts.gedcom_tool import (
        convert_calendar,
        export_csv,
        export_gedcom7,
        export_gramps_xml,
        is_living,
        parse_gedcom,
        redact_gedcom_document,
        verify_restoration_manifest,
    )

    # 1. Surviving SOUR -> OBJE / NOTE transitive reachability + CONC-split living name scrub
    ged = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @M1@ OBJE\n1 FILE media/parish_scan.jpg\n"
        "0 @N1@ NOTE Independence-Group: parish-1892\n"
        "0 @S1@ SOUR\n1 TITL Parish Register 1892\n1 OBJE @M1@\n1 NOTE @N1@\n"
        "0 @I1@ INDI\n1 NAME Petr /Vetrov/\n1 BIRT\n2 DATE @#DJULIAN@ ABT 1890\n2 SOUR @S1@\n"
        "1 DEAT\n2 DATE 1950\n1 NOTE Met Marina \n2 CONC Viktorovna at station\n"
        "0 @I2@ INDI\n1 NAME Marina Viktorovna /Vetrov/\n1 BIRT\n2 DATE 1990\n1 RESN privacy\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 MARR N\n1 NO CHIL\n2 SOUR @S1@\n"
        "0 TRLR\n"
    )
    doc = parse_gedcom(ged)
    redacted, _ = redact_gedcom_document(doc, reference_year=2026)
    assert "@M1@" in redacted.by_xref and "@N1@" in redacted.by_xref
    petr_note = redacted.by_xref["@I1@"].find_first("NOTE")
    assert petr_note is not None and "Marina Viktorovna" not in petr_note.full_text()

    # 2. GEDCOM 7 preserves NO CHIL children and formats ABT JULIAN 1890
    g7 = export_gedcom7(doc)
    assert "1 NCHI 0\n2 SOUR @S1@" in g7
    assert "2 DATE ABT JULIAN 1890" in g7

    # 3. Gramps XML skips MARR N and handles slashless NAME without duplicating surname
    gxml = export_gramps_xml(parse_gedcom("0 HEAD\n0 @I1@ INDI\n1 NAME Ivan Vetrov\n0 @F1@ FAM\n1 MARR N\n0 TRLR\n"))
    assert "<first>Ivan</first>" in gxml and "<surname>Vetrov</surname>" in gxml
    assert "<type>Marriage</type>" not in gxml

    # 4. CSV export neutralizes leading spreadsheet formula triggers (=, +, -, @)
    csv_out = export_csv(parse_gedcom("0 HEAD\n0 @I1@ INDI\n1 NAME =CMD() /Vetrov/\n0 TRLR\n"))
    assert "'@I1@" in csv_out and "'=CMD() /Vetrov/" in csv_out

    # 5. Julian/Gregorian offset in March 1900 (before Mar 13 NS -> offset 12) + boundary OverflowError -> ValueError
    assert convert_calendar("1900-02-28", "julian-to-gregorian")["offset_days"] == 12
    assert convert_calendar("1900-03-01", "gregorian-to-julian")["offset_days"] == 12
    with pytest.raises(ValueError):
        convert_calendar("0001-01-01", "julian-to-gregorian")

    # 6. verify_restoration_manifest rejects media/restored/../photos traversal
    (tmp_path / "media" / "photos").mkdir(parents=True)
    (tmp_path / "media" / "restored").mkdir(parents=True)
    orig = tmp_path / "media" / "photos" / "a.jpg"
    orig.write_bytes(b"img")
    man = tmp_path / "restoration_manifest.json"
    man.write_text(
        json.dumps(
            {
                "entries": {
                    "M1": {
                        "source_rel_path": "media/photos/a.jpg",
                        "source_sha256": "x",
                        "restored": {"rel_path": "media/restored/../photos/a.jpg", "bytes": 3, "sha256": "x"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    assert verify_restoration_manifest(man, archive_root=tmp_path)["valid"] is False

    # 7. is_living child depth-1 threshold (90y, not 105y): undated parent with 1930 child is deceased in 2026
    depth_ged = parse_gedcom(
        "0 HEAD\n0 @I1@ INDI\n1 NAME Parent /Vetrov/\n1 FAMS @F1@\n"
        "0 @I2@ INDI\n1 NAME Child /Vetrov/\n1 BIRT\n2 DATE 1930\n1 FAMC @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I1@\n1 CHIL @I2@\n0 TRLR\n"
    )
    assert is_living(depth_ged.by_xref["@I1@"], reference_year=2026, doc=depth_ged) is False
