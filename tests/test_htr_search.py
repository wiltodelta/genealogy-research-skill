from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from scripts.htr_search import main, read_page_lines, search_pages

FIXTURES = Path(__file__).parent / "fixtures"


def test_htr_search_matches_prereform_cyrillic_hyphen_wrap_and_latin() -> None:
    page = FIXTURES / "sample_htr_page.txt"
    hits = search_pages([page], terms=["Ветров", "Марфа", "Калинина", "Wisniewski"])
    assert len(hits) == 1
    assert hits[0].matched_terms == 4
    assert hits[0].best_distance == 0


def test_htr_search_folds_belarusian_u_and_izhitsa_and_skips_combined_transcript(tmp_path: Path) -> None:
    p1 = tmp_path / "f1.txt"
    p1.write_text("Казлоў Іван, мѵро", encoding="utf-8")
    (tmp_path / "transcript.txt").write_text("Казлоў Іван, мѵро", encoding="utf-8")
    assert main([str(tmp_path), "--term", "Казлоу", "--term", "миро"]) == 0
    hits = search_pages([p1], terms=["Казлоу", "миро"])
    assert len(hits) == 1 and hits[0].matched_terms == 2


def test_htr_search_supports_page_xml_alto_xml_json_and_blocks_doctype(tmp_path: Path) -> None:
    page_xml = tmp_path / "p01.xml"
    page_xml.write_text(
        '<PcGts xmlns="http://schema.primaresearch.org/PAGE/gts/pagecontent/2013-07-15">'
        "<Page><TextRegion><TextLine>"
        "<Word><TextEquiv><Unicode>Иванъ</Unicode></TextEquiv></Word>"
        "<Word><TextEquiv><Unicode>Вѣтровъ</Unicode></TextEquiv></Word>"
        "<TextEquiv><Unicode>Иванъ Вѣтровъ</Unicode></TextEquiv>"
        "</TextLine></TextRegion></Page></PcGts>",
        encoding="utf-8",
    )
    assert read_page_lines(page_xml) == ["Иванъ Вѣтровъ"]  # no Word+TextLine duplication
    alto_xml = tmp_path / "p02.xml"
    alto_xml.write_text(
        "<alto><Layout><Page><PrintSpace><TextBlock><TextLine>"
        '<String CONTENT="Марѳа"/><String CONTENT="Громова"/>'
        "</TextLine></TextBlock></PrintSpace></Page></Layout></alto>",
        encoding="utf-8",
    )
    json_page = tmp_path / "p03.json"
    json_page.write_text(json.dumps({"lines": [{"text": "Петръ Вѣтровъ"}]}), encoding="utf-8")

    hits_p = search_pages([page_xml, alto_xml, json_page], terms=["Ветров"])
    assert len(hits_p) == 2

    hits_a = search_pages([alto_xml], terms=["Марфа"])
    assert len(hits_a) == 1

    xxe = tmp_path / "bad.xml"
    xxe.write_text('<!DOCTYPE foo [<!ENTITY xxe "bad">]><root/>', encoding="utf-8")
    with pytest.raises(ET.ParseError):
        read_page_lines(xxe)

    assert main([str(tmp_path / "p01.xml"), "--term", "Ветров"]) == 0
