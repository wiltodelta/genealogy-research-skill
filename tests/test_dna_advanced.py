from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.dna_advanced import (
    banyan_score_hypotheses,
    leiden_cluster_icw,
    visual_phase_siblings,
    xdna_eligible_ancestors,
    ydna_tmrca,
)


def test_banyan_dna_lite_distinguishes_full_vs_half_sibling() -> None:
    ped_full = {
        "F": (None, None),
        "M": (None, None),
        "A": ("F", "M"),
        "B": ("F", "M"),
    }
    ped_half = {
        "F": (None, None),
        "M1": (None, None),
        "M2": (None, None),
        "A": ("F", "M1"),
        "B": ("F", "M2"),
    }
    # Observed 2600 cM strongly favors full sibling over half sibling (~1750 cM)
    res = banyan_score_hypotheses(
        {"full_sibling": ped_full, "half_sibling": ped_half},
        target="A",
        observed_cm={"B": 2600.0},
        trials=60,
        seed=7,
    )
    assert res["ranked"][0]["hypothesis"] == "full_sibling"
    assert res["ranked"][0]["posterior_probability"] > 0.85


def test_leiden_icw_clustering_splits_communities() -> None:
    edges = [
        ("A1", "A2", 95.0),
        ("A2", "A3", 85.0),
        ("A1", "A3", 90.0),
        ("B1", "B2", 110.0),
        ("B2", "B3", 105.0),
        ("B1", "B3", 100.0),
        ("A1", "B1", 22.0),  # weak bridge
    ]
    res = leiden_cluster_icw(edges, resolution=1.2, min_cm=20.0)
    assert res["cluster_count"] == 2
    member_sets = [set(c["members"]) for c in res["clusters"]]
    assert {"A1", "A2", "A3"} in member_sets
    assert {"B1", "B2", "B3"} in member_sets


def test_fibonacci_xdna_filter_blocks_male_to_male() -> None:
    # Complete 3-generation binary pedigree for a female tester (F) and male tester (M)
    ped = {
        "F_ROOT": ("DAD", "MOM", "F"),
        "M_ROOT": ("DAD", "MOM", "M"),
        "DAD": ("PGF", "PGM", "M"),
        "MOM": ("MGF", "MGM", "F"),
        "PGF": ("PGGF1", "PGGM1", "M"),
        "PGM": ("PGGF2", "PGGM2", "F"),
        "MGF": ("MGGF1", "MGGM1", "M"),
        "MGM": ("MGGF2", "MGGM2", "F"),
        "PGGF1": (None, None, "M"),
        "PGGM1": (None, None, "F"),
        "PGGF2": (None, None, "M"),
        "PGGM2": (None, None, "F"),
        "MGGF1": (None, None, "M"),
        "MGGM1": (None, None, "F"),
        "MGGF2": (None, None, "M"),
        "MGGM2": (None, None, "F"),
    }
    f_res = xdna_eligible_ancestors(ped, "F_ROOT", max_generations=3)
    # Female tester Fibonacci counts: gen1=2, gen2=3, gen3=5
    assert f_res["count_by_generation"] == {1: 2, 2: 3, 3: 5}
    f_ids = {a["id"] for a in f_res["ancestors"]}
    assert "PGF" not in f_ids  # DAD (M) cannot inherit X from PGF (M)

    m_res = xdna_eligible_ancestors(ped, "M_ROOT", max_generations=3)
    # Male tester Fibonacci counts: gen1=1, gen2=2, gen3=3
    assert m_res["count_by_generation"] == {1: 1, 2: 2, 3: 3}
    m_ids = {a["id"] for a in m_res["ancestors"]}
    assert "DAD" not in m_ids


def test_ydna_poisson_gamma_tmrca_and_viterbi_visual_phasing() -> None:
    y = ydna_tmrca(3, 5, preset="bigy700")
    assert 200.0 < y["tmrca_mean_years"] < 550.0
    assert y["ci95_years"][0] < y["tmrca_mean_years"] < y["ci95_years"][1]

    # 3 siblings: first 4 windows ALL_IDENTICAL (2,2,2), then recombination to A_OPP_BC_IDENTICAL (0,0,2)
    windows = [
        {"pos_cm": 0.0, "ab": 2, "ac": 2, "bc": 2},
        {"pos_cm": 10.0, "ab": 2, "ac": 2, "bc": 2},
        {"pos_cm": 20.0, "ab": 1, "ac": 2, "bc": 2},  # single noisy window smoothed out by Viterbi
        {"pos_cm": 30.0, "ab": 2, "ac": 2, "bc": 2},
        {"pos_cm": 40.0, "ab": 0, "ac": 0, "bc": 2},
        {"pos_cm": 50.0, "ab": 0, "ac": 0, "bc": 2},
        {"pos_cm": 60.0, "ab": 0, "ac": 0, "bc": 2},
    ]
    phased = visual_phase_siblings(windows)
    assert len(phased["blocks"]) == 2
    assert phased["blocks"][0]["state"] == "IBD_2_2_2"
    assert phased["blocks"][1]["state"] == "IBD_0_0_2"
    assert phased["breakpoints_cm"] == [35.0]


def test_dna_triangulate_advanced_cli_entrypoints(tmp_path: Path) -> None:
    from scripts.dna_triangulate import main

    assert main(["ydna-tmrca", "--snps-a", "3", "--snps-b", "4", "--preset", "yfull"]) == 0
    wf = tmp_path / "win.json"
    wf.write_text(
        json.dumps([{"pos_cm": 0.0, "ab": 2, "ac": 2, "bc": 2}, {"pos_cm": 10.0, "ab": 0, "ac": 0, "bc": 2}]),
        encoding="utf-8",
    )
    assert main(["visual-phase", str(wf)]) == 0


def test_multidimensional_banyan_leiden_edge_cases_and_cli_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import pytest

    from scripts.dna_triangulate import main

    # 3-relative BanyanDNA-lite (exercises 3x3 covariance matrix and Cholesky decomposition)
    ped_branch_a = {
        "GF": (None, None),
        "GM": (None, None),
        "U1": ("GF", "GM"),
        "U2": ("GF", "GM"),
        "P1": ("GF", "GM"),
        "C1": ("U1", None),
        "C2": ("U2", None),
        "TARGET": ("P1", None),
    }
    ped_unrelated = {
        "GF": (None, None),
        "GM": (None, None),
        "U1": ("GF", "GM"),
        "U2": ("GF", "GM"),
        "C1": ("U1", None),
        "C2": ("U2", None),
        "TARGET": (None, None),
    }
    res3 = banyan_score_hypotheses(
        {"first_cousin_branch": ped_branch_a, "unrelated": ped_unrelated},
        target="TARGET",
        observed_cm={"U1": 1720.0, "C1": 850.0, "C2": 820.0},
        trials=60,
        seed=11,
    )
    assert res3["ranked"][0]["hypothesis"] == "first_cousin_branch"
    assert res3["ranked"][0]["posterior_probability"] > 0.95

    # Empty graph and zero/negative SNP guards
    empty_icw = leiden_cluster_icw([])
    assert empty_icw["cluster_count"] == 0
    assert ydna_tmrca(0, 0, preset="yfull")["tmrca_mean_years"] > 0.0
    with pytest.raises(ValueError):
        ydna_tmrca(-1, 2)

    # CLI JSON stdout verification for banyan, xdna-filter, and ydna-tmrca
    spec_f = tmp_path / "banyan.json"
    spec_f.write_text(
        json.dumps(
            {
                "hypotheses": {
                    "branch": {k: list(v) for k, v in ped_branch_a.items()},
                    "unrelated": {k: list(v) for k, v in ped_unrelated.items()},
                },
                "target": "TARGET",
                "observed_cm": {"U1": 1720.0, "C1": 850.0, "C2": 820.0},
            }
        ),
        encoding="utf-8",
    )
    capsys.readouterr()
    assert main(["banyan", str(spec_f), "--trials", "40", "--seed", "7"]) == 0
    out_b = json.loads(capsys.readouterr().out)
    assert out_b["ranked"][0]["hypothesis"] == "branch"

    ped_f = tmp_path / "ped.json"
    ped_f.write_text(json.dumps({"R": ["F", "M", "M"], "F": [None, None, "M"], "M": [None, None, "F"]}))
    capsys.readouterr()
    assert main(["xdna-filter", str(ped_f), "--root", "R"]) == 0
    out_x = json.loads(capsys.readouterr().out)
    assert [a["id"] for a in out_x["ancestors"]] == ["M"]


def test_leiden_modularity_proband_and_16_state_visual_phasing() -> None:
    # 1. Single-edge modularity MUST be 0.0 (not 0.5)
    single = leiden_cluster_icw([("M1", "M2", 100.0)], resolution=1.0, min_cm=20.0)
    assert single["modularity"] == 0.0
    assert single["algorithm"] == "louvain_cc_refinement"

    # 2. Proband hub excluded & mutual close-relative edge > 400 cM preserved
    edges = [
        ("ME", "M1", 120.0),
        ("ME", "M2", 110.0),
        ("M1", "M2", 1800.0),  # M1 and M2 are parent/child to each other (>400 cM)
    ]
    res_p = leiden_cluster_icw(edges, proband="ME", min_cm=20.0, max_cm=400.0, min_icw_cm=20.0)
    assert res_p["cluster_count"] == 1
    assert set(res_p["clusters"][0]["members"]) == {"M1", "M2"}

    # 3. 16-state visual phasing covers previously missing (2,1,1) triple
    win_211 = [
        {"pos_cm": 0.0, "ab": 2, "ac": 1, "bc": 1},
        {"pos_cm": 10.0, "ab": 2, "ac": 1, "bc": 1},
        {"pos_cm": 20.0, "ab": 1, "ac": 0, "bc": 1},
        {"pos_cm": 30.0, "ab": 1, "ac": 0, "bc": 1},
    ]
    vp = visual_phase_siblings(win_211)
    assert [b["state"] for b in vp["blocks"]] == ["IBD_2_1_1", "IBD_1_0_1"]

    # 4. Y-DNA TMRCA weak prior no longer shrinks YFull 8 SNPs by 200 years
    y = ydna_tmrca(3, 5, preset="yfull")
    assert y["mle_years"] == 577.6
    assert abs(y["tmrca_mean_years"] - 649.8) < 2.0

    # 5. Banyan bf_best_vs_candidate >= 1.0 and auto-registers implicit founder
    ped_imp: dict[str, tuple[str | None, str | None]] = {"A": ("UNKEYED_F", None), "B": ("UNKEYED_F", None)}
    ped_unr: dict[str, tuple[str | None, str | None]] = {"A": (None, None), "B": (None, None)}
    b_res = banyan_score_hypotheses(
        {"half_sib": ped_imp, "unrelated": ped_unr}, target="A", observed_cm={"B": 1750.0}, trials=40, seed=5
    )
    assert b_res["ranked"][0]["hypothesis"] == "half_sib"
    assert b_res["ranked"][0]["bf_best_vs_candidate"] == 1.0
    assert b_res["ranked"][1]["bf_best_vs_candidate"] > 10.0


def test_xdna_filter_direct_gedcom_ingestion(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from scripts.dna_triangulate import main

    ged = (
        "0 HEAD\n1 GEDC\n2 VERS 5.5.1\n1 CHAR UTF-8\n"
        "0 @I1@ INDI\n1 NAME Son /V/\n1 SEX M\n1 FAMC @F1@\n"
        "0 @I2@ INDI\n1 NAME Dad /V/\n1 SEX M\n1 FAMS @F1@\n"
        "0 @I3@ INDI\n1 NAME Mom /V/\n1 SEX F\n1 FAMS @F1@\n"
        "0 @F1@ FAM\n1 HUSB @I2@\n1 WIFE @I3@\n1 CHIL @I1@\n0 TRLR\n"
    )
    gf = tmp_path / "tree.ged"
    gf.write_text(ged, encoding="utf-8")
    capsys.readouterr()
    assert main(["xdna-filter", "--gedcom", str(gf), "--root", "@I1@"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [a["id"] for a in out["ancestors"]] == ["@I3@"]


def test_crest_2nd_degree_ersa_pileup_druid_haproh_helgason_and_npe_priors() -> None:
    from scripts.dna_advanced import (
        aggregate_ancestor_ibd_druid,
        audit_roh_consanguinity,
        classify_2nd_degree_crest,
        filter_ibd_segments,
        npe_divergence_probability,
    )

    # CREST + Bonsai: 37 segs/4y -> paternal HS; 52 segs/4y -> maternal HS; 30 segs/55y -> GP
    assert classify_2nd_degree_crest(1750.0, 37, age_diff=4.0)["best_class"] == "paternal_half_sibling"
    assert classify_2nd_degree_crest(1750.0, 52, age_diff=4.0)["best_class"] == "maternal_half_sibling"
    assert classify_2nd_degree_crest(1750.0, 30, age_diff=55.0)["best_class"] == "grandparent_grandchild"

    # ERSA 2.0 pile-up mask + Durand <7cM filter
    flt = filter_ibd_segments(
        [
            {"chr": "6", "start_bp": 28_000_000, "end_bp": 32_000_000, "cm": 12.0, "snps": 3000},  # HLA pileup
            {"chr": "1", "start_bp": 10_000_000, "end_bp": 14_000_000, "cm": 4.0, "snps": 1000},  # <7 cM
            {"chr": "3", "start_bp": 50_000_000, "end_bp": 70_000_000, "cm": 18.0, "snps": 4500},  # clean
        ],
        endogamy_bg_cm=5.0,
    )
    assert flt["kept_count"] == 1
    assert flt["rejected_count"] == 2
    assert flt["endogamy_adjusted_cm"] == 13.0

    # DRUID ancestor IBD union merges overlapping intervals
    druid = aggregate_ancestor_ibd_druid(
        [
            {"chr": "1", "start_bp": 10_000_000, "end_bp": 20_000_000, "cm": 10.0, "kit": "sib1"},
            {"chr": "1", "start_bp": 15_000_000, "end_bp": 25_000_000, "cm": 10.0, "kit": "sib2"},
        ]
    )
    assert druid["reconstructed_segment_count"] == 1
    assert druid["reconstructed_total_cm"] == 15.0

    # hapROH: >50 cM in >20 cM blocks -> close consanguinity; 4-20 cM only -> historical endogamy
    assert audit_roh_consanguinity([28.0, 32.0])["classification"] == "recent_close_consanguinity"
    assert audit_roh_consanguinity([8.0, 12.0, 15.0, 18.0, 10.0])["classification"] == "historical_endogamy_small_ne"

    # Helgason 2015 callable-bp Y-DNA TMRCA
    yt = ydna_tmrca(4, 4, callable_bp=15_000_000, palindromic_bp=2_000_000)
    assert yt["preset"] == "callable-msy-helgason2015"
    assert yt["ci95_rate_adjusted_years"][1] > yt["ci95_years"][1]

    # Larmuseau 2019 / Kaplanis 2018 stratified NPE priors
    rural = npe_divergence_probability(10, stratum="rural_baseline")
    urban = npe_divergence_probability(10, stratum="urban_19c_low_ses")
    mtdna = npe_divergence_probability(10, lineage="mtdna")
    assert urban["divergence_probability"] > rural["divergence_probability"] > mtdna["divergence_probability"]

    # Regression guards: DRUID units, X-DNA 'U'/lowercase/cycle, Leiden zero-weight, trials<=0
    import pytest

    with pytest.raises(ValueError, match="missing required 'cm'"):
        aggregate_ancestor_ibd_druid([{"chr": "1", "start_bp": 10_000_000, "end_bp": 20_000_000}])
    with pytest.raises(ValueError, match="Mixed coordinate units"):
        aggregate_ancestor_ibd_druid(
            [
                {"chr": "1", "start_bp": 10_000_000, "end_bp": 20_000_000, "cm": 10.0},
                {"chr": "1", "start_cm": 15.0, "end_cm": 25.0, "cm": 10.0},
            ]
        )
    # Unknown sex 'U' and lowercase 'm' must NOT traverse paternal X-DNA edge
    ped_u = {"R": ("F", "M", "U"), "F": (None, None, "M"), "M": (None, None, "F")}
    assert [a["id"] for a in xdna_eligible_ancestors(ped_u, "R")["ancestors"]] == ["M"]
    ped_low = {"R": ("F", "M", "male"), "F": (None, None, "M"), "M": (None, None, "F")}
    assert [a["id"] for a in xdna_eligible_ancestors(ped_low, "R")["ancestors"]] == ["M"]
    with pytest.raises(ValueError, match="cycle"):
        xdna_eligible_ancestors({"A": (None, "B", "F"), "B": (None, "A", "F")}, "A")
    assert leiden_cluster_icw([("A", "B", 0.0)], min_cm=0.0)["modularity"] == 0.0
    with pytest.raises(ValueError, match="trials"):
        banyan_score_hypotheses({"h": {"A": (None, None)}}, "A", {"A": 0.0}, trials=0)
