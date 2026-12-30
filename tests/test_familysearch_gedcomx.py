from __future__ import annotations

import json
from pathlib import Path

from scripts.familysearch_gedcomx import extract_ark, parse_gedcomx

FIXTURE = Path(__file__).parent / "fixtures" / "sample_gedcomx.json"


def test_parse_synthetic_gedcomx_preserves_arks_and_relationships() -> None:
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    parsed = parse_gedcomx(doc, source_sha256="0" * 64)
    assert parsed["record_arks"] == ["1:2:SYNTH-REC-01"]
    assert parsed["image_arks"] == ["3:1:SYNTH-IMG-99"]
    assert parsed["collections"] == ["Synthetic Empire Church Books, 1850-1917"]
    assert len(parsed["persons"]) == 2
    assert parsed["persons"][0]["person_ark"] == "1:1:SYNTH-P-01"
    assert parsed["relationships"][0] == {
        "type": "ParentChild",
        "person1": "p_father",
        "person2": "p_child",
        "facts": [],
    }
    # Canonical http:// ARK and 1:1 person-level citations are preserved
    assert extract_ark("http://familysearch.org/ark:/61903/1:1:SYNTH-P-02") == "1:1:SYNTH-P-02"
    p_doc = {
        "sourceDescriptions": [
            {
                "about": "http://familysearch.org/ark:/61903/1:1:SYNTH-P-02",
                "citations": [{"value": "Synthetic Parish Register Citation"}],
            }
        ]
    }
    assert parse_gedcomx(p_doc)["citations"] == ["Synthetic Parish Register Citation"]
