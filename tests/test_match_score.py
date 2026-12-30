from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.match_score import (
    daitch_mokotoff,
    double_metaphone,
    jaro_winkler,
    main,
    normalize_surname,
    rank_candidates,
    score_pair,
)


def test_daitch_mokotoff_and_double_metaphone() -> None:
    # Classic Eastern European / Ashkenazi equivalences share a 6-digit D-M code
    dm_schwartz = set(daitch_mokotoff("Schwartz"))
    dm_shvarts = set(daitch_mokotoff("Shvarts"))
    dm_cyrillic = set(daitch_mokotoff("Шварц"))
    assert dm_schwartz & dm_shvarts
    assert dm_schwartz & dm_cyrillic
    assert all(len(code) == 6 and code.isdigit() for code in dm_schwartz)

    # Double Metaphone groups Schmidt / Schmitt and Meyer / Meier
    assert set(double_metaphone("Schmidt")) & set(double_metaphone("Schmitt"))
    assert set(double_metaphone("Smith")) & set(double_metaphone("Smyth"))
    assert jaro_winkler("Vetrov", "Vetroff") > 0.85


def test_ten_global_naming_systems() -> None:
    assert "vetrov" in normalize_surname("Ветрова", system="slavic")
    assert normalize_surname("García de la Cruz", system="hispanic") == ["garcia", "cruz"]
    assert "anders" in normalize_surname("Andersdotter", system="nordic")
    assert normalize_surname("von Müller", system="germanic") == ["muller"]
    assert "shvarts" in normalize_surname("Schwartz", system="ashkenazi") or "shwartz" in normalize_surname(
        "Schwartz", system="ashkenazi"
    )
    assert "macdonald" in normalize_surname("McDonald", system="scottish_irish")
    assert "hasan" in normalize_surname("al-Hasan", system="arabic")
    assert "zhang" in normalize_surname("Chang", system="east_asian")
    assert normalize_surname("van der Berg", system="dutch") == ["berg"]
    assert normalize_surname("Tremblay dit Luçon", system="french") == ["tremblay", "lucon"]


def test_fellegi_sunter_and_abe_homonym_margin(tmp_path: Path) -> None:
    query = {
        "surname": "Шварц",
        "given_name": "Иван",
        "birth_year": 1888,
        "birth_place": "Odessa",
        "sex": "M",
        "father_name": "Petr",
    }
    good = {
        "id": "rec_good",
        "surname": "Schwartz",
        "given_name": "Ivan",
        "birth_year": 1889,
        "birth_place": "Odessa, Kherson",
        "sex": "M",
        "father_name": "Petr",
    }
    bad = {
        "id": "rec_bad",
        "surname": "Orlov",
        "given_name": "Nikolay",
        "birth_year": 1860,
        "birth_place": "Tver",
        "sex": "M",
    }
    res_good = score_pair(query, good, name_system="ashkenazi")
    res_bad = score_pair(query, bad, name_system="ashkenazi")
    assert res_good["verdict"] == "strong-match"
    assert res_bad["verdict"] in ("non-match", "conflict")
    assert res_good["llr_bits"] > res_bad["llr_bits"] + 15.0

    # Rare surname carries strictly higher LLR than common surname
    rare_llr = score_pair(query, good, name_system="ashkenazi", surname_freq=0.0005)["llr_bits"]
    common_llr = score_pair(query, good, name_system="ashkenazi", surname_freq=0.05)["llr_bits"]
    assert rare_llr > common_llr

    # ABE homonym guard: two nearly identical candidates must return ambiguous-homonym
    twin = dict(good, id="rec_twin", birth_year=1888)
    ambiguous = rank_candidates(query, [good, twin], name_system="ashkenazi", min_margin=3.0)
    assert ambiguous["decision"] == "ambiguous-homonym"
    assert ambiguous["winner"] is None

    clear = rank_candidates(query, [good, bad], name_system="ashkenazi", min_margin=3.0)
    assert clear["decision"] == "accept"
    assert clear["winner"] == "rec_good"

    # CLI smoke test
    qf = tmp_path / "q.json"
    cf = tmp_path / "c.json"
    qf.write_text(json.dumps(query), encoding="utf-8")
    cf.write_text(json.dumps([good, bad]), encoding="utf-8")
    assert main(["phonetic", "Schwartz"]) == 0
    assert main(["normalize", "Ветрова", "--system", "slavic"]) == 0
    assert main(["rank", str(qf), str(cf), "--system", "ashkenazi"]) == 0


def test_match_score_conflicts_thresholds_and_cli_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    query = {"surname": "Vetrov", "given_name": "Ivan", "birth_year": 1885, "sex": "M"}
    sex_conflict = {"id": "c1", "surname": "Vetrov", "given_name": "Ivan", "birth_year": 1885, "sex": "F"}
    year_conflict = {"id": "c2", "surname": "Vetrov", "given_name": "Ivan", "birth_year": 1915, "sex": "M"}

    s_ok = score_pair(query, {"surname": "Vetrov", "given_name": "Ivan", "birth_year": 1885, "sex": "M"})
    s_sex = score_pair(query, sex_conflict)
    s_yr = score_pair(query, year_conflict)
    assert s_sex["fields"]["sex"]["status"] == "conflict"
    assert s_sex["llr_bits"] < s_ok["llr_bits"] - 6.0
    assert s_yr["fields"]["birth_year"]["status"].startswith("conflict_")
    assert s_yr["llr_bits"] < s_ok["llr_bits"] - 8.0

    assert rank_candidates(query, [])["decision"] == "no-candidates"
    rej = rank_candidates(query, [year_conflict], min_llr=8.0)
    assert rej["decision"] == "reject-conflict"
    assert rej["winner"] is None
    low_cand = {"id": "c3", "surname": "Orlov", "given_name": "Nikolay"}
    assert rank_candidates(query, [low_cand], min_llr=8.0)["decision"] == "reject-below-threshold"

    f_a = tmp_path / "a.json"
    f_b = tmp_path / "b.json"
    f_a.write_text(json.dumps(query), encoding="utf-8")
    f_b.write_text(json.dumps(sex_conflict), encoding="utf-8")
    capsys.readouterr()
    assert main(["score", str(f_a), str(f_b)]) == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["fields"]["sex"]["status"] == "conflict"


def test_multilingual_slavic_hispanic_and_accept_gate() -> None:
    # 1. Identical non-Latin (Hebrew / CJK) names score positive exact match, NOT -8.77 mismatch
    heb = score_pair({"surname": "כהן", "given_name": "דוד"}, {"surname": "כהן", "given_name": "דוד"})
    assert heb["fields"]["surname"]["status"] == "exact"
    assert heb["fields"]["given_name"]["status"] == "exact"
    assert heb["llr_bits"] > 10.0

    # 2. Slavic -ский / -ская exact match
    assert normalize_surname("Достоевский", system="slavic") == normalize_surname("Достоевская", system="slavic")

    # 3. Hispanic maternal-only overlap does NOT score exact
    hisp = score_pair(
        {"surname": "García López", "given_name": "Juan"},
        {"surname": "Pérez López", "given_name": "Juan"},
        name_system="hispanic",
    )
    assert hisp["fields"]["surname"]["status"] != "exact"

    # 4. Daitch-Mokotoff schd and tch reachable
    assert set(daitch_mokotoff("Tchaikovsky")) & set(daitch_mokotoff("Chaikovsky"))

    # 5. Shadowed initial branch reachable
    init_res = score_pair({"given_name": "I"}, {"given_name": "Ivan"})
    assert init_res["fields"]["given_name"]["status"] == "initial"

    # 6. Hard accept gate: lone name+year or sex conflict must NEVER auto-accept
    lone_name_only = rank_candidates(
        {"surname": "Vetrov", "given_name": "Ivan", "birth_year": 1885},
        [{"id": "c1", "surname": "Vetrov", "given_name": "Ivan", "birth_year": 1885}],
    )
    assert lone_name_only["decision"] == "insufficient-discriminators"
    assert lone_name_only["winner"] is None

    sex_bad = rank_candidates(
        {"surname": "Vetrov", "given_name": "Ivan", "birth_year": 1885, "birth_place": "Tver", "sex": "M"},
        [
            {
                "id": "c1",
                "surname": "Vetrov",
                "given_name": "Ivan",
                "birth_year": 1885,
                "birth_place": "Tver",
                "sex": "F",
            }
        ],
    )
    assert sex_bad["decision"] == "reject-conflict"
    assert sex_bad["winner"] is None


def test_bmpm_language_detection_polyphyletic_prior_and_household_linkage() -> None:
    from scripts.match_score import (
        bmpm_phonetic_tokens,
        detect_name_language,
        rank_household_candidates,
        score_household_pair,
    )

    assert detect_name_language("Кузнецов") == "cyrillic"
    assert detect_name_language("Szczepanski") == "polish"
    assert detect_name_language("Schneider") == "german"
    assert detect_name_language("Παπαδόπουλος") == "greek"
    assert set(bmpm_phonetic_tokens("Schwartz")) & set(bmpm_phonetic_tokens("Shvarts"))

    # Polyphyletic surname ("Ivanov") gets lower LLR weight than rare monophyletic surname ("Zarechnev")
    common_res = score_pair(
        {"surname": "Ivanov", "given_name": "Petr", "birth_year": 1880},
        {"surname": "Ivanov", "given_name": "Petr", "birth_year": 1880},
    )
    rare_res = score_pair(
        {"surname": "Zarechnev", "given_name": "Petr", "birth_year": 1880},
        {"surname": "Zarechnev", "given_name": "Petr", "birth_year": 1880},
    )
    assert common_res["fields"]["surname"]["polyphyletic_prior"] is True
    assert rare_res["fields"]["surname"]["polyphyletic_prior"] is False
    assert rare_res["fields"]["surname"]["weight"] > common_res["fields"]["surname"]["weight"]

    # 2-step household linkage resolves spouse maiden->married surname shift + co-resident children
    query_hh = {
        "head": {
            "given_name": "Dmitry",
            "surname": "Vetrov",
            "birth_year": 1898,
            "birth_place": "Sosnovka",
            "sex": "M",
        },
        "spouse": {"given_name": "Maria", "surname": "Gromova", "birth_year": 1900, "sex": "F"},
        "children": [
            {"given_name": "Nikolai", "birth_year": 1925},
            {"given_name": "Anna", "birth_year": 1928},
        ],
    }
    cand_true = {
        "id": "census_1939_match",
        "head": {
            "given_name": "Dmitry",
            "surname": "Vetrov",
            "birth_year": 1898,
            "birth_place": "Sosnovka",
            "sex": "M",
        },
        "spouse": {"given_name": "Maria", "surname": "Vetrova", "birth_year": 1900, "sex": "F"},
        "children": [
            {"given_name": "Nikolai", "birth_year": 1925},
            {"given_name": "Anna", "birth_year": 1928},
        ],
    }
    cand_decoy = {
        "id": "census_1939_other",
        "head": {
            "given_name": "Dmitry",
            "surname": "Vetrov",
            "birth_year": 1899,
            "birth_place": "Zarechnoe",
            "sex": "M",
        },
        "spouse": {"given_name": "Elena", "surname": "Vetrova", "birth_year": 1903, "sex": "F"},
        "children": [{"given_name": "Sergei", "birth_year": 1926}],
    }
    res = score_household_pair(query_hh, cand_true)
    assert res["stage1_anchor"] is True
    assert res["verdict"] == "strong-household-match"
    assert len(res["matched_children"]) == 2

    ranked = rank_household_candidates(query_hh, [cand_decoy, cand_true])
    assert ranked["decision"] == "accept"

    # Hispanic positional paternal-surname guard must not match maternal-to-paternal swaps
    hisp = score_pair(
        {"surname": "Garcia Lopez", "given_name": "Juan"},
        {"surname": "Lopez Martinez", "given_name": "Juan"},
        name_system="hispanic",
    )
    assert hisp["fields"]["surname"]["status"] == "mismatch"

    # Daitch-Mokotoff leading mn/nm preserves consonant code (e.g. Mniszek)
    from scripts.match_score import daitch_mokotoff

    assert all(code.startswith("66") for code in daitch_mokotoff("Mniszek"))

    # Generic geographic stopwords ("Russia") alone do not count as partial_overlap
    stop_res = score_pair(
        {"surname": "Vetrov", "birth_place": "Sosnovka, Russia"},
        {"surname": "Vetrov", "birth_place": "Zarechnoe, Russia"},
    )
    assert stop_res["fields"]["birth_place"]["status"] == "mismatch"

    # Non-finite surname_freq is rejected
    import pytest

    with pytest.raises(ValueError, match="finite"):
        score_pair({"surname": "Vetrov"}, {"surname": "Vetrov"}, surname_freq=float("nan"))
    assert ranked["winner"] == "census_1939_match"
