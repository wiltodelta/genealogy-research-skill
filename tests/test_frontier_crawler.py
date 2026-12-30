"""Unit and priority-tier tests for scripts/frontier_crawler.py using synthetic fixtures."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

import scripts.frontier_crawler as fc


class FakeWikidataClient(fc.WikidataClient):
    """Deterministic offline mock for 4-tier frontier crawler testing."""

    def __init__(self) -> None:
        super().__init__()
        self.wiki_calls = 0
        self.commons_calls = 0
        self.fetch_log: list[tuple[list[str], str]] = []
        self.entities: dict[str, dict[str, Any]] = {
            "Q100": {
                "id": "Q100",
                "labels": {"en": {"value": "John Doe"}},
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                    "P22": [{"mainsnak": {"datavalue": {"value": {"id": "Q200"}}}}],
                    "P26": [{"mainsnak": {"datavalue": {"value": {"id": "Q250"}}}}],
                    "P40": [{"mainsnak": {"datavalue": {"value": {"id": "Q300"}}}}],
                },
            },
            "Q200": {
                "id": "Q200",
                "labels": {"en": {"value": "Peter Doe"}},
                "sitelinks": {"enwiki": {"title": "Peter_Doe"}},
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                    "P21": [{"mainsnak": {"datavalue": {"value": {"id": "Q6581097"}}}}],
                    "P569": [
                        {
                            "mainsnak": {
                                "datavalue": {
                                    "value": {
                                        "time": "+1810-03-01T00:00:00Z",
                                        "precision": 11,
                                        "calendarmodel": "http://www.wikidata.org/entity/Q1985786",
                                    }
                                }
                            }
                        }
                    ],
                    "P570": [
                        {
                            "mainsnak": {
                                "datavalue": {
                                    "value": {
                                        "time": "+1875-05-10T00:00:00Z",
                                        "precision": 11,
                                        "calendarmodel": "http://www.wikidata.org/entity/Q1985727",
                                    }
                                }
                            }
                        }
                    ],
                    "P19": [{"mainsnak": {"datavalue": {"value": {"id": "Q649"}}}}],
                    "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q49757"}}}}],
                    "P18": [{"mainsnak": {"datavalue": {"value": "Peter_Doe_Portrait.jpg"}}}],
                },
            },
            "Q250": {
                "id": "Q250",
                "labels": {"en": {"value": "Mary Roe"}},
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                    "P21": [{"mainsnak": {"datavalue": {"value": {"id": "Q6581072"}}}}],
                    "P569": [
                        {
                            "mainsnak": {
                                "datavalue": {
                                    "value": {
                                        "time": "+1842-06-15T00:00:00Z",
                                        "precision": 11,
                                        "calendarmodel": "http://www.wikidata.org/entity/Q1985727",
                                    }
                                }
                            }
                        }
                    ],
                    "P19": [{"mainsnak": {"datavalue": {"value": {"id": "Q649"}}}}],
                },
            },
            "Q300": {
                # Implausible child born before parent (1820 < 1840)
                "id": "Q300",
                "labels": {"en": {"value": "Impossible Child"}},
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                    "P21": [{"mainsnak": {"datavalue": {"value": {"id": "Q6581097"}}}}],
                    "P569": [
                        {
                            "mainsnak": {
                                "datavalue": {
                                    "value": {
                                        "time": "+1820-01-01T00:00:00Z",
                                        "precision": 9,
                                        "calendarmodel": "http://www.wikidata.org/entity/Q1985727",
                                    }
                                }
                            }
                        }
                    ],
                },
            },
            "Q500": {
                "id": "Q500",
                "labels": {"en": {"value": "Alex Doe"}},
                "claims": {
                    "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
                    "P106": [{"mainsnak": {"datavalue": {"value": {"id": "Q49757"}}}}],
                },
            },
            "Q600": {
                "id": "Q600",
                "labels": {"en": {"value": "Distant Cousin"}},
                "claims": {"P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}]},
            },
        }
        self.labels = {"Q649": "Sample City", "Q49757": "poet"}

    def fetch_entities(self, qids: list[str], props: str = "labels|claims|sitelinks") -> dict[str, dict[str, Any]]:
        self.fetch_log.append((list(qids), props))
        return {q: self.entities[q] for q in qids if q in self.entities}

    def fetch_labels(self, qids: list[str]) -> dict[str, str]:
        return {q: self.labels[q] for q in qids if q in self.labels}

    def fetch_commons_imageinfo(self, filenames: list[str], width: int = 900) -> dict[str, dict[str, Any]]:
        self.commons_calls += 1
        return {
            "Peter_Doe_Portrait.jpg": {
                "url": "https://upload.wikimedia.org/wikipedia/commons/fake/Peter_Doe_Portrait.jpg",
                "width": 400,
                "height": 500,
                "mime": "image/jpeg",
                "license": "Public domain",
            }
        }

    def fetch_wiki_summary(self, lang: str, title: str) -> str:
        self.wiki_calls += 1
        return "Nineteenth-century poet and archival scholar."

    def download_image(self, url: str, fallback_url: str = "") -> bytes | None:
        im = Image.new("RGB", (240, 300), color=(110, 120, 130))
        buf = io.BytesIO()
        im.save(buf, format="JPEG")
        return buf.getvalue()


def _make_synthetic_gedcom(tmp_path: Path) -> Path:
    ged_path = tmp_path / "synthetic_tree.ged"
    ged = "\n".join(
        [
            "0 HEAD",
            "1 CHAR UTF-8",
            "0 @I1@ INDI",
            "1 NAME John /Doe/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 1840",
            "1 FAMS @F1@",
            "1 NOTE Synthetic root (Wikidata Q100).",
            "0 @I2@ INDI",
            "1 NAME Alex /Doe/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 1865",
            "1 FAMC @F1@",
            "1 FAMS @F2@",
            "1 NOTE Distance-1 child (Wikidata Q500).",
            "0 @I3@ INDI",
            "1 NAME Distant /Cousin/",
            "1 SEX M",
            "1 BIRT",
            "2 DATE 1890",
            "1 FAMC @F2@",
            "1 NOTE Distance-2 grandchild (Wikidata Q600).",
            "0 @F1@ FAM",
            "1 HUSB @I1@",
            "1 CHIL @I2@",
            "0 @F2@ FAM",
            "1 HUSB @I2@",
            "1 CHIL @I3@",
            "0 TRLR",
            "",
        ]
    )
    ged_path.write_text(ged, encoding="utf-8")
    return ged_path


def test_parse_wd_time_julian_to_gregorian() -> None:
    claim = {
        "mainsnak": {
            "datavalue": {
                "value": {
                    "time": "+1810-03-01T00:00:00Z",
                    "precision": 11,
                    "calendarmodel": "http://www.wikidata.org/entity/Q1985786",
                }
            }
        }
    }
    assert fc.parse_wd_time(claim) == ("13 MAR 1810", 1810)


def test_portrait_license_and_non_portrait_filtering() -> None:
    good = {"mime": "image/jpeg", "width": 300, "height": 400, "license": "Public domain"}
    assert fc.is_open_portrait_candidate("John_Doe_Portrait.jpg", good)
    assert not fc.is_open_portrait_candidate("Wappen_Doe.jpg", good)
    assert not fc.is_open_portrait_candidate("Tomb_of_Doe.jpg", good)
    assert not fc.is_open_portrait_candidate("John_Doe_Portrait.jpg", {**good, "license": "All rights reserved"})
    assert not fc.is_open_portrait_candidate("John_Doe_Portrait.jpg", {**good, "width": 120})


def test_four_tier_priority_and_dry_run_isolation(tmp_path: Path) -> None:
    ged_path = _make_synthetic_gedcom(tmp_path)
    media_dir = tmp_path / "media"
    state_path = tmp_path / "frontier_state.json"
    before_ged = ged_path.read_text(encoding="utf-8")
    client = FakeWikidataClient()
    roots = {"I1"}

    # Dry run executes Tier 1 without writing disk or calling Wikipedia/Commons
    dry = fc.run_frontier_cycle(
        ged_path, state_path=state_path, root_ids=roots, media_dir=media_dir, dry_run=True, client=client
    )
    assert dry["active_tier"] == fc.TIER_DIRECT_DISCOVER
    assert dry["new_people"] == 1
    assert dry["new_portraits"] == 0
    assert client.wiki_calls == 0
    assert client.commons_calls == 0
    assert ged_path.read_text(encoding="utf-8") == before_ged
    assert not state_path.exists()

    # Cycle 1: Tier 1 discovers father Q200 upward only, using minimal props
    c1 = fc.run_frontier_cycle(
        ged_path, state_path=state_path, root_ids=roots, media_dir=media_dir, dry_run=False, client=client
    )
    assert c1["active_tier"] == fc.TIER_DIRECT_DISCOVER
    assert c1["new_people"] == 1
    assert client.wiki_calls == 0
    assert client.commons_calls == 0
    ged1 = ged_path.read_text(encoding="utf-8")
    assert "Peter /Doe/" in ged1
    assert "13 MAR 1810" in ged1
    assert "Mary /Roe/" not in ged1

    # Cycle 2: Tier 1 exhausts newly discovered direct ancestor Q200 upward
    c2 = fc.run_frontier_cycle(
        ged_path, state_path=state_path, root_ids=roots, media_dir=media_dir, dry_run=False, client=client
    )
    assert c2["active_tier"] == fc.TIER_DIRECT_DISCOVER
    assert c2["expanded_this_run"] == 1

    # Cycle 3: Tier 2 enriches direct ancestors (places, OCCU, bio, portrait) before side branches
    c3 = fc.run_frontier_cycle(
        ged_path, state_path=state_path, root_ids=roots, media_dir=media_dir, dry_run=False, client=client
    )
    assert c3["active_tier"] == fc.TIER_DIRECT_ENRICH
    assert c3["enriched_this_run"] == 2
    assert c3["new_portraits"] == 1
    assert client.wiki_calls == 1
    assert client.commons_calls == 1
    ged3 = ged_path.read_text(encoding="utf-8")
    assert "2 PLAC Sample City" in ged3
    assert "1 OCCU poet" in ged3
    assert len(list(media_dir.iterdir())) == 1

    # Cycle 4: Tier 3 expands side branches by BFS distance (Q500 d=1 before Q600 d=2)
    client.fetch_log.clear()
    wiki_before = client.wiki_calls
    c4 = fc.run_frontier_cycle(
        ged_path, state_path=state_path, root_ids=roots, media_dir=media_dir, dry_run=False, client=client
    )
    assert c4["active_tier"] == fc.TIER_SIDE_DISCOVER
    assert c4["new_people"] == 1
    assert client.wiki_calls == wiki_before
    seed_qids, seed_props = client.fetch_log[0]
    assert seed_props == "claims"
    assert seed_qids.index("Q500") < seed_qids.index("Q600")
    ged4 = ged_path.read_text(encoding="utf-8")
    assert "Mary /Roe/" in ged4
    assert "Impossible" not in ged4

    # Cycle 5: Tier 3 finishes newly added spouse Q250
    c5 = fc.run_frontier_cycle(
        ged_path, state_path=state_path, root_ids=roots, media_dir=media_dir, dry_run=False, client=client
    )
    assert c5["active_tier"] == fc.TIER_SIDE_DISCOVER

    # Cycle 6: Tier 4 enriches side branches (excluding already-enriched direct ancestors)
    c6 = fc.run_frontier_cycle(
        ged_path, state_path=state_path, root_ids=roots, media_dir=media_dir, dry_run=False, client=client
    )
    assert c6["active_tier"] == fc.TIER_SIDE_ENRICH
    assert c6["enriched_this_run"] == 3
    assert c6["enriched_fields"] >= 2


def test_v1_state_migration(tmp_path: Path) -> None:
    sp = tmp_path / "frontier_state.json"
    sp.write_text(json.dumps({"schema_version": 1, "expanded_qids": ["Q1", "Q2"], "runs": []}), encoding="utf-8")
    migrated = fc.load_frontier_state(sp)
    assert migrated["schema_version"] == 2
    assert migrated["expanded_parents_qids"] == ["Q1", "Q2"]
    assert migrated["expanded_side_qids"] == ["Q1", "Q2"]
    assert migrated["enriched_qids"] == []


def test_frontier_security_julian_leap_day_and_stdout_cli(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Host allowlist blocks file:// and untrusted hosts in WikidataClient.download_image
    wd = fc.WikidataClient()
    assert wd.download_image("file:///etc/passwd") is None
    assert wd.download_image("https://evil.example/portrait.jpg") is None

    # Julian century leap day 1900-02-29 converts cleanly to 13 MAR 1900 Gregorian
    jul_claim = {
        "mainsnak": {
            "datavalue": {
                "value": {
                    "time": "+1900-02-29T00:00:00Z",
                    "precision": 11,
                    "calendarmodel": "http://www.wikidata.org/entity/Q1985786",
                }
            }
        }
    }
    assert fc.parse_wd_time(jul_claim, max_year=2026) == ("13 MAR 1900", 1900)

    # Portrait download rejects traversal pid even if GEDCOM contains malicious xref
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    by_id = {"../../evil": ["0 @../../evil@ INDI"]}
    added = fc._download_portraits(
        [("../../evil", "Q123", "Bad Person", "Portrait.jpg")],
        max_portraits=5,
        dry_run=False,
        media_dir=media_dir,
        by_id=by_id,
        wd=FakeWikidataClient(),
    )
    assert added == 0
    assert list(media_dir.iterdir()) == []

    # CLI `status` emits valid JSON to stdout (not stderr log)
    gf = tmp_path / "mini.ged"
    gf.write_text("0 HEAD\n0 @I1@ INDI\n1 NAME Petr /Vetrov/\n0 TRLR\n", encoding="utf-8")
    capsys.readouterr()
    assert fc.main(["status", "--gedcom", str(gf), "--roots", "I1"]) == 0
    out_json = json.loads(capsys.readouterr().out)
    assert out_json["total_people"] == 1
