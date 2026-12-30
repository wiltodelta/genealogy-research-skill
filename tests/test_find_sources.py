from __future__ import annotations

import pytest

from scripts.find_sources import REFERENCES, REGIONS, main, parse_catalogue, search_sources


def test_seed_sources_parses_and_filters_by_region_and_record() -> None:
    catalog = (REFERENCES / "seed-sources.md").read_text(encoding="utf-8")
    rows = parse_catalogue(catalog)
    assert len(rows) >= 100

    ua_parish = search_sources(rows, regions=["ukraine"], record="parish", year=1895)
    assert ua_parish
    assert any(r.region == "ukraine" for r in ua_parish)
    assert all(r.region in {"ukraine", "diaspora"} for r in ua_parish)

    yandex = search_sources(rows, terms=["yandex", "archive"])
    assert any("yandex.ru/archive" in r.url for r in yandex)

    # Every single declared --region in REGIONS must return at least 1 lead
    for region in REGIONS:
        assert search_sources(rows, regions=[region]), f"Expected sources for --region {region}"

    # Open-ended '1970-present' range prioritizes recent years
    fr_hits = search_sources(rows, regions=["western-europe"], year=2010)
    assert any("matchid.io" in r.url for r in fr_hits[:3])

    # Cross-regional military portals must surface under --region russia --record military
    ru_mil = search_sources(rows, regions=["russia"], record="military")
    assert any("pamyat-naroda.ru" in r.url for r in ru_mil)
    assert any("gwar.mil.ru" in r.url for r in ru_mil)

    # Cyrillic regional queries must match regional Russian archives
    assert any("arsvo.ru" in r.url for r in search_sources(rows, terms=["воронеж"]))
    assert any("arsvo.ru" in r.url for r in search_sources(rows, terms=["гаво"]))

    # Non-positive --limit is rejected
    with pytest.raises(SystemExit):
        main(["--region", "russia", "--limit", "0"])
