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


def test_atlas_restorations_map_lightbox_localization_and_share_site_export(tmp_path: Path) -> None:
    archive = tmp_path / "archive"
    for rel, content in (
        ("media/photos/ancestor.jpg", b"orig-ancestor"),
        ("media/restored/ancestor.webp", b"rest-ancestor"),
        ("media/colorized/ancestor.webp", b"col-ancestor"),
        ("media/photos/living_rel.jpg", b"orig-living"),
        ("media/restored/living_rel.webp", b"rest-living"),
        ("media/photos/metric_doc.jpg", b"orig-doc"),
    ):
        p = archive / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)

    ged = archive / "family.ged"
    ged.write_text(
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n"
        "0 @M1@ OBJE\n1 FILE media/photos/ancestor.jpg\n1 TITL Ancestor Portrait\n"
        "0 @M2@ OBJE\n1 FILE media/photos/living_rel.jpg\n1 TITL Living Portrait\n"
        "0 @M3@ OBJE\n1 FILE media/photos/metric_doc.jpg\n1 TITL Metric Book\n"
        "0 @I1@ INDI\n1 NAME Petr /Vetrov/\n1 BIRT\n2 DATE 1890\n1 DEAT\n2 DATE 1945\n1 OBJE @M1@\n1 OBJE @M3@\n"
        "0 @I2@ INDI\n1 NAME Marina /Vetrova/\n1 BIRT\n2 DATE 1992\n1 OBJE @M2@\n"
        "0 TRLR\n",
        encoding="utf-8",
    )
    rest_manifest = {
        "schema_version": "1.0",
        "default_view": "restored",
        "entries": {
            "M1": {
                "rin": "M1",
                "category": "family_historical_photo",
                "source_rel_path": "media/photos/ancestor.jpg",
                "source_sha256": "deadbeef",
                "restored": {"rel_path": "media/restored/ancestor.webp"},
                "colorized": {"rel_path": "media/colorized/ancestor.webp"},
            },
            "M2": {
                "rin": "M2",
                "category": "family_historical_photo",
                "source_rel_path": "media/photos/living_rel.jpg",
                "source_sha256": "deadbeef",
                "restored": {"rel_path": "media/restored/living_rel.webp"},
            },
            "M3": {
                "rin": "M3",
                "category": "archival_document",
                "source_rel_path": "media/photos/metric_doc.jpg",
                "source_sha256": "deadbeef",
                "restored": {"rel_path": "media/restored/metric_doc.webp"},
            },
        },
    }
    rest_file = archive / "restoration_manifest.json"
    rest_file.write_text(json.dumps(rest_manifest), encoding="utf-8")

    # Data contract: people[*].media keeps canonical original src; top-level restorations holds derivatives
    data = build_atlas_data(
        parse_gedcom(ged.read_text(encoding="utf-8")),
        redact_living=True,
        reference_year=2026,
        restorations_manifest=rest_manifest,
        lang="ru",
    )
    p1 = next(p for p in data["people"] if p["id"] == "@I1@")
    p2 = next(p for p in data["people"] if p["id"] == "@I2@")
    assert [m["src"] for m in p1["media"]] == ["media/photos/ancestor.jpg", "media/photos/metric_doc.jpg"]
    assert p2["media"] == []
    assert data["restorations"] == {
        "media/photos/ancestor.jpg": {
            "restored_src": "media/restored/ancestor.webp",
            "restored_mode": "ai",
            "colorized_src": "media/colorized/ancestor.webp",
        }
    }

    # CLI share-site export copies referenced originals + restored + colorized, never living media
    share_dir = tmp_path / "share_site"
    rc = main(
        [
            str(ged),
            "--out",
            str(share_dir / "index.html"),
            "--restorations",
            str(rest_file),
            "--lang",
            "ru",
            "--copy-media-from",
            str(archive),
            "--reference-year",
            "2026",
        ]
    )
    assert rc == 0
    html_out = (share_dir / "index.html").read_text(encoding="utf-8")
    assert "preferredMediaSrc" in html_out
    assert "panel-gallery" in html_out
    assert "renderPhotoGallery" in html_out
    assert "ЧБ · Цвет" in html_out
    assert "Оригинал" in html_out
    assert (share_dir / "media/photos/ancestor.jpg").is_file()
    assert (share_dir / "media/restored/ancestor.webp").is_file()
    assert (share_dir / "media/colorized/ancestor.webp").is_file()
    assert not (share_dir / "media/photos/living_rel.jpg").exists()
    assert not (share_dir / "media/restored/living_rel.webp").exists()


def test_focus_person_defined_exclude_id_normalized_and_shared_living_photo_blocked(tmp_path: Path) -> None:
    import pytest

    from scripts.build_atlas import build_atlas_data, render_atlas_html
    from scripts.gedcom_tool import parse_gedcom

    ged = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @O1@ OBJE\n1 FILE media/shared_family_photo.jpg\n1 TITL Family group photo\n"
        "0 @I1@ INDI\n1 NAME DeadGrandpa /Vetrov/\n1 SEX M\n1 BIRT\n2 DATE 1920\n1 DEAT\n2 DATE 1990\n1 OBJE @O1@\n"
        "0 @I2@ INDI\n1 NAME LivingChild /Vetrov/\n1 SEX M\n1 BIRT\n2 DATE 1995\n1 OBJE @O1@\n"
        "0 TRLR\n"
    )
    doc = parse_gedcom(ged)
    data = build_atlas_data(doc, edition="shared", redact_living=True, exclude_ids={"I2"}, reference_year=2026)
    grandpa = next(p for p in data["people"] if p["id"] == "@I1@")
    assert grandpa["media"] == [], "Shared photo attached to a living person must be excluded from deceased person too"
    assert all(p["id"] != "@I2@" for p in data["people"]), "Bare exclude_id 'I2' must normalize to '@I2@'"
    with pytest.raises(ValueError):
        build_atlas_data(doc, edition="shared", exclude_ids={"I999"}, reference_year=2026)
    html_out = render_atlas_html(data, title="Test")
    assert "function focusPerson(" in html_out
    assert "shared_family_photo.jpg" not in html_out


def test_atlas_c2pa_provenance_badge_and_raw_snp_leakage_gate() -> None:
    from scripts.build_atlas import build_atlas_data, render_atlas_html, verify_atlas_isolation
    from scripts.gedcom_tool import parse_gedcom

    ged = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME Ivan /Vetrov/\n1 BIRT\n2 DATE ABT 1850\n1 DEAT\n2 DATE 1910\n"
        "0 TRLR\n"
    )
    data = build_atlas_data(parse_gedcom(ged), edition="public", reference_year=2026)
    assert data["provenance_standard"] == "FADGI-2023+C2PA"
    html_out = render_atlas_html(data)
    assert "FADGI/C2PA" in html_out
    assert "compositeWithTrainedAlgorithmicMedia" in html_out
    assert "tree-viewport" in html_out
    assert "layoutAndRenderTree" in html_out
    assert "dossier-panel" in html_out
    assert verify_atlas_isolation(html_out, []) == []
    # Raw SNP rsID coordinate leak is caught by zero-leakage gate
    assert "RAW_SNP_RSID_COORDINATE_LEAK" in verify_atlas_isolation(html_out + " rs1234567 ", [])


def test_atlas_slices_offline_natural_earth_polygons_for_geocoded_places() -> None:
    ged = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @O1@ OBJE\n1 FILE media/charles_darwin.webp\n1 TITL Darwin 1854\n"
        "0 @I1@ INDI\n1 NAME Charles /Darwin/\n1 BIRT\n2 DATE 1809\n2 PLAC Shrewsbury, England\n"
        "1 DEAT\n2 DATE 1882\n2 PLAC Downe, England\n1 OBJE @O1@\n"
        "0 TRLR\n"
    )
    places = {
        "Shrewsbury, England": {"lat": 52.71, "lon": -2.76},
        "Downe, England": {"lat": 51.33, "lon": 0.05},
    }
    manifest = {
        "entries": {
            "M1": {
                "category": "family_historical_photo",
                "source_rel_path": "media/charles_darwin.webp",
                "model": "baseline_opencv",
                "restored": {"rel_path": "media/charles_darwin_restored.webp"},
            }
        }
    }
    data = build_atlas_data(
        parse_gedcom(ged),
        places_coords=places,
        restorations_manifest=manifest,
        edition="public",
        reference_year=2026,
    )
    names = {poly["n"] for poly in data["map_polygons"]}
    assert "United Kingdom" in names
    assert "Australia" not in names
    assert isinstance(data["map_bounds"], list) and len(data["map_bounds"]) == 4
    assert data["restorations"]["media/charles_darwin.webp"]["restored_mode"] == "baseline"
    html_out = render_atlas_html(data)
    assert "map-land" in html_out
    assert "map-clip" in html_out
    assert "Connections between recorded places" in html_out
    assert "2+ sources cited" in html_out
    assert "Deterministic tonal cleanup" in html_out
    assert " \u2192 " in html_out


def test_atlas_edition_allowlist_json_escape_isolation_notes_and_ru_lang(tmp_path: Path) -> None:
    from scripts.build_atlas import build_atlas_data, main, render_atlas_html, verify_atlas_isolation
    from scripts.gedcom_tool import parse_gedcom

    ged = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @O1@ OBJE\n1 FILE photos/shared_group.jpg\n1 TITL Group\n"
        "0 @I1@ INDI\n1 NAME Petr /Vetrov/\n1 BIRT\n2 DATE 1880\n2 PLAC Sosnovka\n1 DEAT\n2 DATE 1940\n"
        "1 NOTE Archival dossier note for deceased Petr\n1 OBJE @O1@\n"
        "1 EVEN\n2 TYPE Military note mentioning Marina & Co\n2 DATE 1915\n"
        "0 @I2@ INDI\n1 NAME Marina & Co /Vetrov/\n1 BIRT\n2 DATE 1990\n1 RESN privacy\n1 OBJE @O1@\n"
        "0 TRLR\n"
    )
    ged_path = tmp_path / "tree.ged"
    ged_path.write_text(ged, encoding="utf-8")

    # Non-private edition ('demo') with --include-living must be refused
    assert main([str(ged_path), "--out", str(tmp_path / "bad.html"), "--edition", "demo", "--include-living"]) == 2

    # verify_atlas_isolation catches JSON-escaped tokens (& -> \u0026) inside #atlas-data
    unredacted = build_atlas_data(parse_gedcom(ged), redact_living=False, edition="private")
    unredacted_html = render_atlas_html(unredacted)
    assert "Marina & Co" in verify_atlas_isolation(unredacted_html, ["Marina & Co"])

    # Normalized path blocks shared living photo and redacts timeline ev_type; deceased notes & ru UI wired
    redacted = build_atlas_data(
        parse_gedcom(ged),
        redact_living=True,
        include_deceased_notes=True,
        lang="ru",
        places_coords={"Sosnovka": {"lat": float("nan"), "lon": True}},
        reference_year=2026,
    )
    petr = next(p for p in redacted["people"] if p["id"] == "@I1@")
    assert petr["media"] == []  # shared photo with living @I2@ blocked across normalized path
    assert petr["notes"] == ["Archival dossier note for deceased Petr"]
    assert redacted["timeline"] and "Marina & Co" not in redacted["timeline"][0]["category"]
    assert redacted["map_bounds"] is None  # NaN/bool coords rejected
    html_ru = render_atlas_html(redacted)
    assert "Древо" in html_ru and 'data-tab="directory">Справочник<' in html_ru and "notesHeading" in html_ru
    assert 'role="tablist"' in html_ru and 'role="tab"' in html_ru and 'aria-selected="true"' in html_ru
    assert '<dialog id="photo-lightbox"' in html_ru and 'aria-labelledby="lightbox-title"' in html_ru
    assert "@media (forced-colors: active)" in html_ru and "@media (prefers-reduced-motion: reduce)" in html_ru
    assert 'id="search-box"' in html_ru and 'aria-label="Поиск по имени или месту..."' in html_ru
    assert "Родители" in html_ru and "Закрыть" in html_ru
