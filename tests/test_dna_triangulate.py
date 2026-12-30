from __future__ import annotations

import gzip
import json
from pathlib import Path

from scripts.dna_triangulate import (
    check_haplogroup_compatibility,
    cluster_icw_matches,
    estimate_roh_vcf,
    load_ibd_csv,
    main,
    normalize_chrom,
    phase_trio_vcf,
    triangulate_ibd,
    verify_trio_vcf,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_ibd_triangulation_exact_3way_overlap_chrom_norm_and_vendor_headers(tmp_path: Path) -> None:
    assert normalize_chrom("chr07") == "7"
    assert normalize_chrom("23") == "X"
    assert normalize_chrom("26") == "MT"

    segs = load_ibd_csv(FIXTURES / "sample_dna_segments.csv")
    result = triangulate_ibd(segs, proband="PROBAND_01", min_cm=10.0)
    by_pair = {tuple(c["matches"]): c for c in result["clusters"]}
    tri = by_pair[("COUSIN_A", "COUSIN_B")]
    assert tri["triangulated"] is True
    # Exact 3-way intersection is 14.5-27.5 Mb (not wider 14-28 Mb)
    assert tri["overlap_start_bp"] == 14_500_000
    assert tri["overlap_end_bp"] == 27_500_000
    assert by_pair[("COUSIN_A", "COUSIN_C")]["triangulated"] is False

    # Native MyHeritage-style header + chr6 HLA pileup warning
    mh_csv = tmp_path / "myheritage.csv"
    mh_csv.write_text(
        "DNA Match,Match Name,Chromosome,Start Location,End Location,Centimorgans\n"
        "PROBAND,MATCH_1,chr6,26000000,34000000,12.0\n"
        "PROBAND,MATCH_2,06,27000000,35000000,11.0\n"
        "MATCH_1,MATCH_2,6,27500000,33500000,8.0\n",
        encoding="utf-8",
    )
    mh_segs = load_ibd_csv(mh_csv, fmt="auto")
    mh_res = triangulate_ibd(mh_segs, proband="PROBAND", min_cm=10.0)
    assert mh_res["clusters"][0]["triangulated"] is True
    assert mh_res["clusters"][0]["pileup_warnings"]


def test_icw_and_haplogroup() -> None:
    edges = [("K1", "K2", 45.0), ("K2", "K3", 30.0), ("K4", "K5", 25.0), ("K1", "K4", 8.0)]
    res = cluster_icw_matches(edges, min_shared_cm=20.0)
    assert res["cluster_count"] == 2
    assert res["clusters"][0]["members"] == ["K1", "K2", "K3"]

    path = "R1a>R-M417>R-Z280>R-CTS1211>R-Y35"
    assert check_haplogroup_compatibility(path, "R-CTS1211", "R-Y35", "y-dna")["compatible_on_path"] is True
    assert check_haplogroup_compatibility(path, "R-CTS1211", "I2a-Y3120", "y-dna")["compatible_on_path"] is False


def test_trio_vcf_insufficient_data_vcf_gz_het_phasing_and_roh_span(tmp_path: Path) -> None:
    # Only 4 sites in fixture -> default min_sites=20 MUST return insufficient-data
    small = verify_trio_vcf(FIXTURES / "sample_trio.vcf")
    assert small["verdict"] == "insufficient-data"
    assert small["trio_consistent"] is False

    # With explicit min_sites=4 -> mendelian-consistent
    ok = verify_trio_vcf(FIXTURES / "sample_trio.vcf", min_sites=4)
    assert ok["verdict"] == "mendelian-consistent"
    assert ok["trio_consistent"] is True

    # .vcf.gz support + heterozygous-only phasing
    gz_vcf = tmp_path / "trio.vcf.gz"
    with gzip.open(gz_vcf, "wt", encoding="utf-8") as handle:
        handle.write((FIXTURES / "sample_trio.vcf").read_text(encoding="utf-8"))
    phased = phase_trio_vcf(gz_vcf)
    # Only heterozygous sites (chr1:1000 and chr2:4000) returned by default, with ref/alt
    assert phased["phased_count"] == 2
    assert phased["phased_sites"][0] == {
        "chrom": "1",
        "pos": 1000,
        "ref": "A",
        "alt": "G",
        "paternal": "0",
        "maternal": "1",
    }

    # ROH requires both site count AND physical span
    roh_vcf = tmp_path / "roh.vcf"
    roh_vcf.write_text(
        "##fileformat=VCFv4.2\n"
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\n"
        "1\t1000\trs1\tA\tG\t99\tPASS\t.\tGT\t0/0\n"
        "1\t600000\trs2\tC\tT\t99\tPASS\t.\tGT\t1/1\n"
        "1\t1500000\trs3\tG\tA\t99\tPASS\t.\tGT\t0/0\n"
        "1\t1600000\trs4\tT\tC\t99\tPASS\t.\tGT\t0/1\n",
        encoding="utf-8",
    )
    assert estimate_roh_vcf(roh_vcf, min_run_sites=3, min_span_bp=2_000_000)["roh_count"] == 0
    assert estimate_roh_vcf(roh_vcf, min_run_sites=3, min_span_bp=1_000_000)["roh_count"] == 1

    assert main(["trio-vcf", str(gz_vcf), "--min-sites", "4"]) == 0


def test_parental_subtraction_partitions_matches(tmp_path: Path) -> None:
    from scripts.dna_triangulate import parental_subtract

    edges = [
        ("CHILD", "PARENT_F", 3480.0),
        ("CHILD", "COUSIN_PAT", 45.0),
        ("PARENT_F", "COUSIN_PAT", 92.0),
        ("CHILD", "COUSIN_MAT", 72.0),
        ("CHILD", "DISTANT_MAT", 12.0),
    ]
    res = parental_subtract(edges, child_kit="CHILD", tested_parent_kit="PARENT_F", min_child_cm=15.0)
    assert [m["kit"] for m in res["tested_parent_side"]] == ["COUSIN_PAT"]
    assert [m["kit"] for m in res["untested_parent_candidates"]] == ["COUSIN_MAT"]

    csv_path = tmp_path / "edges.csv"
    csv_path.write_text(
        "kit_a,kit_b,cm\nCHILD,COUSIN_PAT,45\nPARENT_F,COUSIN_PAT,92\nCHILD,COUSIN_MAT,72\n",
        encoding="utf-8",
    )
    assert main(["subtract", str(csv_path), "--child", "CHILD", "--parent", "PARENT_F"]) == 0


def test_familio_json_subtract_filters_close_relatives_and_icw_leeds_window(tmp_path: Path) -> None:
    from scripts.dna_triangulate import cluster_icw_matches, load_match_edges, parental_subtract

    fam_json = tmp_path / "familio.json"
    fam_json.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "kits": [
                    {
                        "kit_id": "CHILD",
                        "matches": [
                            {"uuid": "PARENT_M", "cm_sum": "3479 сМ", "cm_max": "280 сМ"},
                            {"uuid": "COUSIN_A", "cm_sum": "18 сМ", "cm_max": "18 сМ"},
                            {"uuid": "NOISE_B", "cm_sum": "16 сМ", "cm_max": "8 сМ"},
                        ],
                    },
                    {
                        "kit_id": "PARENT_F",
                        "matches": [
                            {"uuid": "PARENT_M", "cm_sum": "11 сМ", "cm_max": "11 сМ"},
                            {"uuid": "COUSIN_A", "cm_sum": "17 сМ", "cm_max": "17 сМ"},
                        ],
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    edges = load_match_edges(fam_json)
    sub = parental_subtract(edges, child_kit="CHILD", tested_parent_kit="PARENT_F", min_child_cm=15.0, min_max_cm=15.0)
    assert [m["kit"] for m in sub["excluded_close_relatives"]] == ["PARENT_M"]
    assert [m["kit"] for m in sub["tested_parent_side"]] == ["COUSIN_A"]
    assert sub["untested_parent_candidates"] == []

    # Leeds Method 90-400 cM window + --exclude
    icw_edges = [("PROBAND", "M1", 150.0), ("M1", "M2", 120.0), ("PROBAND", "PARENT", 3480.0)]
    icw = cluster_icw_matches(icw_edges, min_shared_cm=90.0, max_shared_cm=400.0, exclude_kits={"PROBAND"})
    assert icw["cluster_count"] == 1
    assert icw["clusters"][0]["members"] == ["M1", "M2"]
    assert main(["subtract", str(fam_json), "--child", "CHILD", "--parent", "PARENT_F", "--min-max-cm", "15"]) == 0


def test_ftdna_single_kit_csv_reciprocal_dedup_and_proband_leeds(tmp_path: Path) -> None:
    from scripts.dna_triangulate import cluster_icw_matches, load_ibd_csv, triangulate_ibd

    # FTDNA single-kit format (Match Name without Name column) + European decimal comma + reciprocal duplicate
    ftdna_csv = tmp_path / "ftdna.csv"
    ftdna_csv.write_text(
        "Match Name,Chromosome,Start Location,End Location,Centimorgans,Matching SNPs\n"
        '"Cousin B",3,10000000,25000000,"14,2",1100\n'
        '"Cousin B",3,10000000,25000000,"14,2",1100\n'
        '"Cousin C",3,12000000,27000000,"13,5",1050\n',
        encoding="utf-8",
    )
    segs = load_ibd_csv(ftdna_csv)
    assert len(segs) == 3
    assert segs[0].kit_a == "PROBAND" and segs[0].kit_b == "Cousin B"
    tri = triangulate_ibd(segs, proband="PROBAND", min_cm=10.0)
    assert len(tri["clusters"]) == 1

    # Proband-anchored Leeds Method: two 180 cM cousins who are siblings (2600 cM to each other) still cluster
    leeds_edges = [
        ("PROBAND", "SIB_1", 180.0),
        ("PROBAND", "SIB_2", 175.0),
        ("SIB_1", "SIB_2", 2600.0),
        ("PROBAND", "PARENT", 3480.0),
    ]
    leeds = cluster_icw_matches(
        leeds_edges, proband="PROBAND", min_shared_cm=90.0, max_shared_cm=400.0, min_icw_cm=20.0
    )
    assert leeds["cluster_count"] == 1
    assert leeds["clusters"][0]["members"] == ["SIB_1", "SIB_2"]


def test_parse_cm_thousands_csv_whitespace_and_vcf_guards(tmp_path: Path) -> None:
    import pytest

    from scripts.dna_triangulate import _parse_cm, estimate_roh_vcf, load_ibd_csv, verify_trio_vcf

    assert _parse_cm("3,485 cM") == pytest.approx(3485.0)
    assert _parse_cm("1,750.2 cM") == pytest.approx(1750.2)
    assert _parse_cm("15,5 cM") == pytest.approx(15.5)

    # Leading/trailing whitespace in standard IBD CSV header is handled cleanly
    spaced_csv = tmp_path / "spaced.csv"
    spaced_csv.write_text(
        " kit_a , kit_b , chr , start_bp , end_bp , cm \nA,B,1,1000000,15000000,14.5\n",
        encoding="utf-8",
    )
    segs = load_ibd_csv(spaced_csv)
    assert len(segs) == 1 and segs[0].cm == pytest.approx(14.5)

    # Both-parents violation counted under both_parents_incompatible (not double-counted in *_only)
    vcf = tmp_path / "trio.vcf"
    vcf.write_text(
        "##fileformat=VCFv4.2\n"
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tPROBAND\tDAD\tMOM\n"
        "1\t1000\t.\tA\tG\t.\tPASS\t.\tGT\t1/1\t0/0\t0/0\n"
        "1\t2000\t.\tA\tG\t.\tPASS\t.\tGT\t0/1\t0/0\n",  # truncated line ignored cleanly
        encoding="utf-8",
    )
    trio = verify_trio_vcf(vcf, min_sites=1)
    assert trio["both_parents_incompatible"] == 1
    assert trio["father_only_incompatible"] == 0
    assert trio["mother_only_incompatible"] == 0
    assert trio["verdict"] == "mendelian-inconsistent"

    # Sites-only VCF raises clean ValueError instead of IndexError
    sites_only = tmp_path / "sites.vcf"
    sites_only.write_text(
        "##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="at least 1 sample"):
        estimate_roh_vcf(sites_only)
