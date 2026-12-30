#!/usr/bin/env python3
"""Integrated DNA genealogy helpers: IBD triangulation, Familio/ICW clustering, ROH, haplogroups, and VCF trio phasing.

Subcommands:
- `ibd`: Find overlapping autosomal IBD segment clusters from CSV (standard, Familio,
  MyHeritage, FTDNA, GEDmatch, 23andMe headers), normalize chromosomes, compute exact
  3-way intersections, and flag HLA/excess-IBD pileup regions.
- `icw`: Cluster shared DNA matches (In Common With) into connected genetic communities.
- `haplogroup`: Check whether two Y-SNP or mtDNA haplogroups are compatible along a phylogenetic path.
- `trio-vcf`: Screen Mendelian inheritance consistency on a raw `.vcf` or `.vcf.gz` trio
  (returns `insufficient-data` below `--min-sites` and splits father vs mother violations).
- `phase-trio`: Perform Mendelian phasing of heterozygous proband sites into paternal/maternal bases.
- `roh`: Detect Runs of Homozygosity (ROH) requiring both minimum site count and physical span (`--min-span-bp`).
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import logging
import re
import sys
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

if __package__:
    from . import configure_utf8_stdio
    from .dna_advanced import EXCESS_IBD_PILEUP_WINDOWS, normalize_chrom_id
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import configure_utf8_stdio
    from scripts.dna_advanced import EXCESS_IBD_PILEUP_WINDOWS, normalize_chrom_id

log = logging.getLogger(__name__)

# Single source of truth for excess-IBD pileup regions (GRCh37/38 bp coordinates)
PILEUP_REGIONS: dict[str, list[tuple[int, int, str]]] = {}
for _p_chr, _p_s_mb, _p_e_mb, _p_lbl in EXCESS_IBD_PILEUP_WINDOWS:
    PILEUP_REGIONS.setdefault(_p_chr, []).append((int(_p_s_mb * 1_000_000), int(_p_e_mb * 1_000_000), _p_lbl))


@dataclass(frozen=True)
class IbdSegment:
    kit_a: str
    kit_b: str
    chromosome: str
    start_bp: int
    end_bp: int
    cm: float
    branch_hint: str = ""


def normalize_chrom(raw: str) -> str:
    """Normalize chromosome identifiers (`chr7`, `07`, `23`->`X`, `24`/`25`->`Y`, `26`/`M`->`MT`)."""
    return normalize_chrom_id(raw)


def _to_bp(raw: str, allow_mb: bool = True) -> int:
    stripped = re.sub(r"\s+", "", raw.strip())
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", stripped):
        cleaned = stripped.replace(",", "")
    else:
        cleaned = stripped.replace(",", ".")
    val = float(cleaned)
    # Some vendor exports (e.g. 23andMe/GEDmatch summaries) report megabases (< 500 with decimals or > 0)
    return int(round(val * 1_000_000)) if (allow_mb and 0.0 < val < 500.0) else int(round(val))


def load_ibd_csv(path: Path, fmt: str = "auto") -> list[IbdSegment]:
    """Load IBD segments from standard, Familio, MyHeritage, FTDNA, GEDmatch, or 23andMe CSV."""
    segments: list[IbdSegment] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("Empty IBD CSV file")
        raw_cols = {c.strip(): c for c in reader.fieldnames}
        lower_cols = {c.strip().casefold(): c for c in reader.fieldnames}

        def pick(row: dict[str, str], *candidates: str) -> str:
            for cand in candidates:
                col = lower_cols.get(cand.casefold())
                if col is not None and row.get(col) is not None:
                    return row[col].strip()
            return ""

        is_familio = fmt == "familio" or (
            fmt == "auto" and {"kit_id", "match_id", "chromosome", "start", "end", "cm"} <= set(lower_cols)
        )
        is_vendor = fmt == "auto" and (
            {"chromosome", "start location", "end location"} <= set(lower_cols)
            or {"chr", "start position", "end position"} <= set(lower_cols)
            or {"chromosome", "start point", "end point"} <= set(lower_cols)
            or {"chr", "b37 start", "b37 end"} <= set(lower_cols)
            or {"chr", "start pos", "end pos"} <= set(lower_cols)
        )

        for row in reader:
            if is_familio:
                kit_a = pick(row, "kit_id")
                kit_b = pick(row, "match_id")
                chrom = normalize_chrom(pick(row, "chromosome"))
                start_bp = _to_bp(pick(row, "start"))
                end_bp = _to_bp(pick(row, "end"))
                cm = _parse_cm(pick(row, "cm"))
                hint = pick(row, "ancestral_surname", "branch_hint")
            elif is_vendor:
                kit_a = pick(row, "kit_a", "name", "dna match", "kit1") or "PROBAND"
                kit_b = pick(row, "kit_b", "match name", "match", "kit2")
                if not kit_b and kit_a != "PROBAND":
                    kit_b = kit_a
                    kit_a = "PROBAND"
                chrom = normalize_chrom(pick(row, "chromosome", "chr"))
                start_bp = _to_bp(
                    pick(
                        row,
                        "start location",
                        "start position",
                        "start point",
                        "b37 start",
                        "start pos",
                        "start_bp",
                        "start",
                    )
                )
                end_bp = _to_bp(
                    pick(row, "end location", "end position", "end point", "b37 end", "end pos", "end_bp", "end")
                )
                cm = _parse_cm(pick(row, "centimorgans", "cm", "shared cm", "genetic distance"))
                hint = pick(row, "branch_hint", "ancestral surnames", "notes")
            else:
                required = {"kit_a", "kit_b", "chr", "start_bp", "end_bp", "cm"}
                if not required <= set(raw_cols):
                    raise ValueError(
                        f"CSV must include columns: {sorted(required)} (or supported vendor/Familio headers)"
                    )
                kit_a = (row.get(raw_cols["kit_a"]) or "").strip()
                kit_b = (row.get(raw_cols["kit_b"]) or "").strip()
                chrom = normalize_chrom(row.get(raw_cols["chr"]) or "")
                start_bp = _to_bp(row.get(raw_cols["start_bp"]) or "", allow_mb=False)
                end_bp = _to_bp(row.get(raw_cols["end_bp"]) or "", allow_mb=False)
                cm = _parse_cm(row.get(raw_cols["cm"]) or "")
                hint_col = raw_cols.get("branch_hint")
                hint = (row.get(hint_col) or "").strip() if hint_col else ""

            if not kit_a or not kit_b or kit_a == kit_b or start_bp >= end_bp:
                continue
            segments.append(IbdSegment(kit_a, kit_b, chrom, start_bp, end_bp, cm, hint))
    return segments


def _pileup_notes(chrom: str, start_bp: int, end_bp: int) -> list[str]:
    notes: list[str] = []
    for p_start, p_end, label in PILEUP_REGIONS.get(chrom, ()):
        if min(end_bp, p_end) > max(start_bp, p_start):
            notes.append(label)
    return notes


def triangulate_ibd(
    segments: list[IbdSegment],
    proband: str | None = None,
    min_cm: float = 7.0,
    min_mutual_cm: float | None = None,
    min_overlap_bp: int = 2_000_000,
) -> dict[str, Any]:
    """Identify overlapping IBD segment clusters, exact 3-way intersections, and mutual B-C triangulation."""
    mutual_floor = min_mutual_cm if min_mutual_cm is not None else min(5.0, min_cm * 0.5)
    if proband is None and segments:
        proband = segments[0].kit_a

    # Deduplicate reciprocal/duplicate segment rows from concatenated multi-kit CSV exports
    dedup: dict[tuple[str, str, str, int, int], IbdSegment] = {}
    for seg in segments:
        pair = (seg.kit_a, seg.kit_b) if seg.kit_a <= seg.kit_b else (seg.kit_b, seg.kit_a)
        key = (pair[0], pair[1], seg.chromosome, seg.start_bp, seg.end_bp)
        prev = dedup.get(key)
        if prev is None:
            dedup[key] = seg
        else:
            dedup[key] = IbdSegment(
                prev.kit_a,
                prev.kit_b,
                prev.chromosome,
                prev.start_bp,
                prev.end_bp,
                max(prev.cm, seg.cm),
                prev.branch_hint or seg.branch_hint,
            )

    proband_segs: list[IbdSegment] = []
    mutual_segs: list[IbdSegment] = []
    for seg in dedup.values():
        if proband and (seg.kit_a == proband or seg.kit_b == proband):
            if seg.cm >= min_cm:
                other = seg.kit_b if seg.kit_a == proband else seg.kit_a
                proband_segs.append(
                    IbdSegment(proband, other, seg.chromosome, seg.start_bp, seg.end_bp, seg.cm, seg.branch_hint)
                )
        elif seg.cm >= mutual_floor:
            mutual_segs.append(seg)

    by_chr: dict[str, list[IbdSegment]] = defaultdict(list)
    for seg in proband_segs:
        by_chr[seg.chromosome].append(seg)

    clusters: list[dict[str, Any]] = []
    for chrom, chrom_segs in sorted(by_chr.items()):
        chrom_segs.sort(key=lambda s: (s.start_bp, s.end_bp))
        for idx, seg_1 in enumerate(chrom_segs):
            for seg_2 in chrom_segs[idx + 1 :]:
                if seg_1.kit_b == seg_2.kit_b:
                    continue
                ov_start = max(seg_1.start_bp, seg_2.start_bp)
                ov_end = min(seg_1.end_bp, seg_2.end_bp)
                if ov_end - ov_start < min_overlap_bp:
                    continue
                pair = {seg_1.kit_b, seg_2.kit_b}
                tri_start = ov_start
                tri_end = ov_end
                mutual_confirmed = False
                for m in mutual_segs:
                    if m.chromosome == chrom and {m.kit_a, m.kit_b} == pair:
                        s3 = max(ov_start, m.start_bp)
                        e3 = min(ov_end, m.end_bp)
                        if e3 - s3 >= min_overlap_bp:
                            mutual_confirmed = True
                            tri_start, tri_end = s3, e3
                            break
                pileups = _pileup_notes(chrom, tri_start, tri_end)
                clusters.append(
                    {
                        "proband": proband,
                        "chromosome": chrom,
                        "matches": sorted(pair),
                        "overlap_start_bp": tri_start,
                        "overlap_end_bp": tri_end,
                        "overlap_bp": tri_end - tri_start,
                        "approx_overlap_cm": round((tri_end - tri_start) / 1_000_000.0, 2),
                        "triangulated": mutual_confirmed,
                        "pileup_warnings": pileups,
                        "branch_hints": sorted({h for h in (seg_1.branch_hint, seg_2.branch_hint) if h}),
                    }
                )

    return {
        "proband": proband,
        "min_cm": min_cm,
        "min_mutual_cm": mutual_floor,
        "segments_evaluated": len(proband_segs) + len(mutual_segs),
        "clusters": clusters,
    }


def _parse_cm(raw: Any) -> float:
    """Parse numeric cM strings (thousands commas like '3,485 cM' and decimal commas like '15,5 cM')."""
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    # Strip thousands commas (e.g. '3,485' or '1,750.2') before normalizing decimal commas ('15,5')
    text = re.sub(r"(?<=\d),(?=\d{3}(?:\.\d+)?(?:\D|$))", "", text).replace(",", ".")
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        raise ValueError(f"Could not parse centiMorgan value from {raw!r}")
    return float(match.group(0))


def load_match_edges(path: Path) -> list[tuple[str, str, float, float | None]]:
    """Load match edges (kit_a, kit_b, cm, cm_max) from CSV or Familio JSON export."""
    if path.suffix.lower() == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        kits = payload.get("kits") if isinstance(payload, dict) else None
        if not isinstance(kits, list):
            raise ValueError("Unsupported JSON match format: expected top-level 'kits' array")
        edges: list[tuple[str, str, float, float | None]] = []
        for kit in kits:
            kit_id = str(kit.get("kit_id") or "").strip()
            if not kit_id:
                continue
            for m in kit.get("matches") or []:
                other = str(m.get("uuid") or m.get("other_id") or "").strip()
                if not other or m.get("cm_sum") is None:
                    continue
                cm_val = _parse_cm(m["cm_sum"])
                cm_max = _parse_cm(m["cm_max"]) if m.get("cm_max") is not None else None
                edges.append((kit_id, other, cm_val, cm_max))
        return edges

    edges = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            norm = {k.strip().casefold(): (v or "").strip() for k, v in row.items() if k}
            kit_a = norm.get("kit_a") or norm.get("kit_id") or ""
            kit_b = norm.get("kit_b") or norm.get("match_id") or norm.get("uuid") or ""
            cm_raw = norm.get("cm") or norm.get("cm_sum") or norm.get("shared_cm") or ""
            max_raw = norm.get("cm_max") or norm.get("longest_segment") or norm.get("max_cm") or ""
            if not kit_a or not kit_b or not cm_raw:
                continue
            edges.append((kit_a, kit_b, _parse_cm(cm_raw), _parse_cm(max_raw) if max_raw else None))
    return edges


def cluster_icw_matches(
    edges: list[tuple[str, str, float]] | list[tuple[str, str, float, float | None]],
    min_shared_cm: float = 20.0,
    max_shared_cm: float | None = None,
    exclude_kits: set[str] | None = None,
    proband: str | None = None,
    min_icw_cm: float = 20.0,
) -> dict[str, Any]:
    """Group In-Common-With (ICW) shared matches into connected components.

    When `proband` is provided (Leeds Method mode), candidate cousins are selected by their cM
    to `proband` within `[min_shared_cm, max_shared_cm]`, and pairs of candidates are linked
    whenever their mutual edge is >= `min_icw_cm` (with no upper cap on mutual sibling/1C links).
    """
    excluded = set(exclude_kits or set())
    adj: dict[str, set[str]] = defaultdict(set)
    warning = ""

    if proband:
        excluded.add(proband)
        candidates: set[str] = set()
        for edge in edges:
            kit_a, kit_b, cm = edge[0], edge[1], edge[2]
            if kit_a == kit_b:
                continue
            other = kit_b if kit_a == proband else (kit_a if kit_b == proband else None)
            if other is None or other in excluded:
                continue
            if cm >= min_shared_cm and (max_shared_cm is None or cm <= max_shared_cm):
                candidates.add(other)

        mutual_edges_found = 0
        for edge in edges:
            kit_a, kit_b, cm = edge[0], edge[1], edge[2]
            if kit_a != kit_b and kit_a in candidates and kit_b in candidates and cm >= min_icw_cm:
                adj[kit_a].add(kit_b)
                adj[kit_b].add(kit_a)
                mutual_edges_found += 1
        if candidates and mutual_edges_found == 0:
            warning = (
                "No mutual match-to-match edges found among proband candidates; "
                "Leeds/ICW clustering requires pairwise cousin-to-cousin shared-match edges."
            )
    else:
        for edge in edges:
            kit_a, kit_b, cm = edge[0], edge[1], edge[2]
            if kit_a == kit_b or kit_a in excluded or kit_b in excluded:
                continue
            if cm < min_shared_cm:
                continue
            if max_shared_cm is not None and cm > max_shared_cm:
                continue
            adj[kit_a].add(kit_b)
            adj[kit_b].add(kit_a)

    visited: set[str] = set()
    components: list[list[str]] = []
    for node in sorted(adj):
        if node in visited:
            continue
        stack = [node]
        comp: list[str] = []
        while stack:
            curr = stack.pop()
            if curr in visited:
                continue
            visited.add(curr)
            comp.append(curr)
            stack.extend(sorted(adj[curr] - visited))
        components.append(sorted(comp))

    components.sort(key=lambda c: (-len(c), c[0]))
    result: dict[str, Any] = {
        "proband": proband,
        "min_shared_cm": min_shared_cm,
        "max_shared_cm": max_shared_cm,
        "min_icw_cm": min_icw_cm if proband else None,
        "excluded_kits": sorted(excluded),
        "cluster_count": len(components),
        "clusters": [{"cluster_id": f"ICW-{i}", "members": c, "size": len(c)} for i, c in enumerate(components, 1)],
    }
    if warning:
        result["warning"] = warning
    return result


def parental_subtract(
    edges: list[tuple[str, str, float]] | list[tuple[str, str, float, float | None]],
    child_kit: str,
    tested_parent_kit: str,
    min_child_cm: float = 15.0,
    min_parent_cm: float = 7.0,
    min_max_cm: float = 0.0,
    max_child_cm: float = 2000.0,
) -> dict[str, Any]:
    """Partition a child's DNA matches into tested-parent side vs untested-parent candidates."""
    if child_kit == tested_parent_kit:
        raise ValueError("Child and tested parent kit IDs must be distinct")

    child_matches: dict[str, tuple[float, float | None]] = {}
    parent_matches: dict[str, float] = {}
    for edge in edges:
        kit_a, kit_b, cm = edge[0], edge[1], edge[2]
        cm_max = edge[3] if len(edge) >= 4 else None
        if kit_a == kit_b:
            continue
        if kit_a == child_kit and kit_b != tested_parent_kit:
            prev_cm, prev_max = child_matches.get(kit_b, (0.0, None))
            vals = [v for v in (prev_max, cm_max) if v is not None]
            child_matches[kit_b] = (max(prev_cm, cm), max(vals) if vals else None)
        elif kit_b == child_kit and kit_a != tested_parent_kit:
            prev_cm, prev_max = child_matches.get(kit_a, (0.0, None))
            vals = [v for v in (prev_max, cm_max) if v is not None]
            child_matches[kit_a] = (max(prev_cm, cm), max(vals) if vals else None)

        if kit_a == tested_parent_kit and kit_b != child_kit:
            parent_matches[kit_b] = max(parent_matches.get(kit_b, 0.0), cm)
        elif kit_b == tested_parent_kit and kit_a != child_kit:
            parent_matches[kit_a] = max(parent_matches.get(kit_a, 0.0), cm)

    tested_side: list[dict[str, Any]] = []
    untested_candidates: list[dict[str, Any]] = []
    excluded_close: list[dict[str, Any]] = []
    for match_kit, (child_cm, child_max_cm) in sorted(child_matches.items(), key=lambda kv: (-kv[1][0], kv[0])):
        if child_cm < min_child_cm:
            continue
        if child_cm > max_child_cm:
            excluded_close.append({"kit": match_kit, "child_cm": round(child_cm, 2)})
            continue
        if min_max_cm > 0.0 and child_max_cm is not None and child_max_cm < min_max_cm:
            continue
        parent_cm = parent_matches.get(match_kit, 0.0)
        entry: dict[str, Any] = {
            "kit": match_kit,
            "child_cm": round(child_cm, 2),
            "parent_cm": round(parent_cm, 2),
        }
        if child_max_cm is not None:
            entry["child_max_cm"] = round(child_max_cm, 2)
        if parent_cm >= min_parent_cm:
            tested_side.append(entry)
        else:
            untested_candidates.append(entry)

    return {
        "child_kit": child_kit,
        "tested_parent_kit": tested_parent_kit,
        "min_child_cm": min_child_cm,
        "min_parent_cm": min_parent_cm,
        "min_max_cm": min_max_cm,
        "max_child_cm": max_child_cm,
        "excluded_close_relatives": excluded_close,
        "tested_parent_side_count": len(tested_side),
        "untested_parent_candidate_count": len(untested_candidates),
        "tested_parent_side": tested_side,
        "untested_parent_candidates": untested_candidates,
        "caveat": (
            "Parental subtraction assumes the two parents are not closely related (no double endogamy) "
            "and requires chromosome triangulation or shared-match verification before final branch assignment."
        ),
    }


def check_haplogroup_compatibility(lineage_path: str, tester_a: str, tester_b: str, dna_type: str) -> dict[str, Any]:
    """Check whether tester_a and tester_b lie on the same phylogenetic path (ancestor/descendant)."""
    nodes = [part.strip() for part in lineage_path.split(">") if part.strip()]
    if len(nodes) < 2:
        raise ValueError("Lineage path must contain at least two '>' separated clades")
    idx_a = nodes.index(tester_a) if tester_a in nodes else -1
    idx_b = nodes.index(tester_b) if tester_b in nodes else -1
    compatible = idx_a != -1 and idx_b != -1
    if compatible:
        relation = (
            "same-clade"
            if idx_a == idx_b
            else ("tester_b-downstream-of-tester_a" if idx_b > idx_a else "tester_a-downstream-of-tester_b")
        )
    else:
        relation = "divergent-or-unplaced"
    return {
        "type": dna_type,
        "tester_a": tester_a,
        "tester_b": tester_b,
        "compatible_on_path": compatible,
        "relation": relation,
    }


@contextmanager
def _open_vcf(path: Path) -> Iterator[TextIO]:
    if path.suffix.lower() == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            yield handle
    else:
        with path.open("r", encoding="utf-8") as handle:
            yield handle


def _is_non_autosomal(chrom: str) -> bool:
    return normalize_chrom(chrom) in {"X", "Y", "MT"}


def _parse_gt(sample_field: str) -> tuple[str, str] | None:
    gt = sample_field.split(":", 1)[0]
    sep = "/" if "/" in gt else ("|" if "|" in gt else "")
    if not sep:
        return None
    alleles = gt.split(sep)
    if len(alleles) != 2 or "." in alleles:
        return None
    return alleles[0], alleles[1]


def _resolve_trio_vcf_indices(
    header_line: str,
    proband_col: str | None,
    father_col: str | None,
    mother_col: str | None,
) -> tuple[int, int, int]:
    """Resolve (proband, father, mother) column indices from a VCF `#CHROM` header line."""
    cols = header_line.strip().split("\t")
    if len(cols) < 12:
        raise ValueError("Trio VCF must contain at least 3 sample columns")
    samples = cols[9:]
    p_name = proband_col or samples[0]
    f_name = father_col or samples[1]
    m_name = mother_col or samples[2]
    if len({p_name, f_name, m_name}) != 3:
        raise ValueError("Proband, father, and mother sample columns must be distinct")
    for name in (p_name, f_name, m_name):
        if name not in samples:
            raise ValueError(f"Sample {name!r} not found in VCF header: {samples}")
    return 9 + samples.index(p_name), 9 + samples.index(f_name), 9 + samples.index(m_name)


def verify_trio_vcf(
    vcf_path: Path,
    proband_col: str | None = None,
    father_col: str | None = None,
    mother_col: str | None = None,
    min_sites: int = 500,
) -> dict[str, Any]:
    """Screen Mendelian inheritance consistency across autosomal sites in a `.vcf` or `.vcf.gz` trio."""
    if min_sites <= 0:
        raise ValueError("min_sites must be a positive integer")
    idx_p = idx_f = idx_m = -1
    evaluated = 0
    father_only_violations = 0
    mother_only_violations = 0
    both_violations = 0
    violations: list[dict[str, Any]] = []

    with _open_vcf(vcf_path) as handle:
        max_idx = -1
        for line in handle:
            if line.startswith("##"):
                continue
            if line.startswith("#CHROM"):
                idx_p, idx_f, idx_m = _resolve_trio_vcf_indices(line, proband_col, father_col, mother_col)
                max_idx = max(idx_p, idx_f, idx_m)
                continue
            if idx_p < 0 or not line.strip():
                continue
            cols = line.strip().split("\t")
            if len(cols) <= max_idx:
                continue
            chrom = cols[0]
            if _is_non_autosomal(chrom):
                continue
            gt_p = _parse_gt(cols[idx_p])
            gt_f = _parse_gt(cols[idx_f])
            gt_m = _parse_gt(cols[idx_m])
            if gt_p is None or gt_f is None or gt_m is None:
                continue
            evaluated += 1
            possible = {tuple(sorted((a, b))) for a in gt_f for b in gt_m}
            if tuple(sorted(gt_p)) not in possible:
                father_bad = not (set(gt_p) & set(gt_f))
                mother_bad = not (set(gt_p) & set(gt_m))
                if father_bad and mother_bad:
                    both_violations += 1
                elif father_bad:
                    father_only_violations += 1
                elif mother_bad:
                    mother_only_violations += 1
                violations.append(
                    {
                        "chrom": normalize_chrom(chrom),
                        "pos": int(cols[1]),
                        "proband": "/".join(gt_p),
                        "father": "/".join(gt_f),
                        "mother": "/".join(gt_m),
                    }
                )

    error_rate = (len(violations) / evaluated) if evaluated else 0.0
    if evaluated < min_sites:
        verdict = "insufficient-data"
    elif error_rate <= 0.01:
        verdict = "mendelian-consistent"
    else:
        verdict = "mendelian-inconsistent"

    return {
        "vcf": str(vcf_path),
        "autosomal_sites_evaluated": evaluated,
        "min_sites_required": min_sites,
        "mendelian_violations": len(violations),
        "father_only_incompatible": father_only_violations,
        "mother_only_incompatible": mother_only_violations,
        "both_parents_incompatible": both_violations,
        "violation_rate": round(error_rate, 6),
        "verdict": verdict,
        "trio_consistent": verdict == "mendelian-consistent",
        "sample_violations": violations[:20],
        "notice": (
            "Inheritance consistency screen only; requires sufficient informative sites and sample-identity checks."
        ),
    }


def phase_trio_vcf(
    vcf_path: Path,
    proband_col: str | None = None,
    father_col: str | None = None,
    mother_col: str | None = None,
    include_homozygous: bool = False,
) -> dict[str, Any]:
    """Phase proband autosomal sites into (paternal, maternal) alleles (heterozygous only by default)."""
    idx_p = idx_f = idx_m = -1
    phased_sites: list[dict[str, Any]] = []
    ambiguous = 0
    violations = 0

    with _open_vcf(vcf_path) as handle:
        max_idx = -1
        for line in handle:
            if line.startswith("##"):
                continue
            if line.startswith("#CHROM"):
                idx_p, idx_f, idx_m = _resolve_trio_vcf_indices(line, proband_col, father_col, mother_col)
                max_idx = max(idx_p, idx_f, idx_m)
                continue
            if idx_p < 0 or not line.strip():
                continue
            cols = line.strip().split("\t")
            if len(cols) <= max_idx:
                continue
            chrom = cols[0]
            if _is_non_autosomal(chrom):
                continue
            gt_p = _parse_gt(cols[idx_p])
            gt_f = _parse_gt(cols[idx_f])
            gt_m = _parse_gt(cols[idx_m])
            if gt_p is None or gt_f is None or gt_m is None:
                continue
            if not include_homozygous and gt_p[0] == gt_p[1]:
                continue
            ordered = {(a, b) for a in gt_f for b in gt_m if tuple(sorted((a, b))) == tuple(sorted(gt_p))}
            if not ordered:
                violations += 1
            elif len(ordered) == 1:
                pat, mat = next(iter(ordered))
                phased_sites.append(
                    {
                        "chrom": normalize_chrom(chrom),
                        "pos": int(cols[1]),
                        "ref": cols[3],
                        "alt": cols[4],
                        "paternal": pat,
                        "maternal": mat,
                    }
                )
            else:
                ambiguous += 1

    return {
        "vcf": str(vcf_path),
        "phased_count": len(phased_sites),
        "ambiguous_het_count": ambiguous,
        "mendelian_violations": violations,
        "phased_sites": phased_sites,
    }


def estimate_roh_vcf(
    vcf_path: Path,
    sample_col: str | None = None,
    min_run_sites: int = 50,
    min_span_bp: int = 1_000_000,
) -> dict[str, Any]:
    """Detect consecutive homozygous runs (ROH) exceeding both site-count and physical-span thresholds."""
    idx_s = -1
    runs: list[dict[str, Any]] = []
    curr_chr = ""
    curr_start = 0
    curr_end = 0
    curr_count = 0

    def flush() -> None:
        nonlocal curr_count
        span = curr_end - curr_start
        if curr_count >= min_run_sites and span >= min_span_bp:
            runs.append(
                {
                    "chrom": curr_chr,
                    "start_bp": curr_start,
                    "end_bp": curr_end,
                    "span_bp": span,
                    "homozygous_sites": curr_count,
                }
            )
        curr_count = 0

    with _open_vcf(vcf_path) as handle:
        for line in handle:
            if line.startswith("##"):
                continue
            if line.startswith("#CHROM"):
                cols = line.strip().split("\t")
                samples = cols[9:]
                if not samples:
                    raise ValueError("VCF must contain at least 1 sample column")
                name = sample_col or samples[0]
                if name not in samples:
                    raise ValueError(f"Sample {name!r} not found in VCF header: {samples}")
                idx_s = 9 + samples.index(name)
                continue
            if idx_s < 0 or not line.strip():
                continue
            cols = line.strip().split("\t")
            if len(cols) <= idx_s:
                continue
            chrom = normalize_chrom(cols[0])
            if chrom in {"X", "Y", "MT"}:
                continue
            gt = _parse_gt(cols[idx_s])
            if gt is None:
                continue
            pos = int(cols[1])
            if chrom != curr_chr:
                flush()
                curr_chr = chrom
            if gt[0] == gt[1]:
                if curr_count == 0:
                    curr_start = pos
                curr_end = pos
                curr_count += 1
            else:
                flush()
    flush()
    total_bp = sum(r["span_bp"] for r in runs)
    return {
        "vcf": str(vcf_path),
        "min_run_sites": min_run_sites,
        "min_span_bp": min_span_bp,
        "roh_count": len(runs),
        "total_roh_mb": round(total_bp / 1_000_000.0, 3),
        "roh_runs": runs,
    }


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_ibd = sub.add_parser("ibd", help="Find overlapping and triangulated IBD segment clusters")
    p_ibd.add_argument("csv_file", type=Path)
    p_ibd.add_argument("--format", choices=["auto", "standard", "familio"], default="auto")
    p_ibd.add_argument("--proband", default=None)
    p_ibd.add_argument("--min-cm", type=float, default=7.0)
    p_ibd.add_argument("--min-mutual-cm", type=float, default=None)
    p_ibd.add_argument("--min-overlap-bp", type=int, default=2_000_000)

    p_icw = sub.add_parser("icw", help="Cluster In-Common-With shared matches from CSV or Familio JSON")
    p_icw.add_argument("csv_file", type=Path, help="Match edges CSV or Familio JSON export")
    p_icw.add_argument("--proband", default=None, help="Proband kit ID for Leeds Method candidate selection")
    p_icw.add_argument("--min-cm", type=float, default=20.0)
    p_icw.add_argument("--max-cm", type=float, default=None, help="Optional upper cM bound (e.g. 400 for Leeds Method)")
    p_icw.add_argument(
        "--min-icw-cm", type=float, default=20.0, help="Minimum mutual cousin-to-cousin cM with --proband"
    )
    p_icw.add_argument("--exclude", action="append", default=[], help="Kit ID to exclude (repeatable)")

    p_sub = sub.add_parser("subtract", help="Parental subtraction: isolate matches absent from one tested parent")
    p_sub.add_argument("csv_file", type=Path, help="Match edges CSV or Familio JSON export")
    p_sub.add_argument("--child", required=True, help="Child/proband kit ID")
    p_sub.add_argument("--parent", required=True, help="Tested parent kit ID")
    p_sub.add_argument("--min-cm", type=float, default=15.0)
    p_sub.add_argument("--parent-min-cm", type=float, default=7.0)
    p_sub.add_argument("--min-max-cm", type=float, default=0.0, help="Optional minimum longest-segment cM filter")
    p_sub.add_argument(
        "--max-child-cm", type=float, default=2000.0, help="Exclude immediate parent/child kits above this cM"
    )

    p_hap = sub.add_parser("haplogroup", help="Check Y-SNP or mtDNA haplogroup compatibility")
    p_hap.add_argument("--type", choices=["y-dna", "mtdna"], required=True)
    p_hap.add_argument("--lineage", required=True, help="Phylotree path separated by '>'")
    p_hap.add_argument("--tester-a", required=True)
    p_hap.add_argument("--tester-b", required=True)

    p_vcf = sub.add_parser("trio-vcf", help="Screen Mendelian inheritance on a raw .vcf or .vcf.gz trio")
    p_vcf.add_argument("vcf_file", type=Path)
    p_vcf.add_argument("--proband", default=None)
    p_vcf.add_argument("--father", default=None)
    p_vcf.add_argument("--mother", default=None)
    p_vcf.add_argument("--min-sites", type=int, default=500)

    p_phase = sub.add_parser("phase-trio", help="Phase heterozygous proband alleles into paternal/maternal haplotypes")
    p_phase.add_argument("vcf_file", type=Path)
    p_phase.add_argument("--proband", default=None)
    p_phase.add_argument("--father", default=None)
    p_phase.add_argument("--mother", default=None)
    p_phase.add_argument("--include-homozygous", action="store_true")

    p_roh = sub.add_parser("roh", help="Detect Runs of Homozygosity (ROH) on a .vcf or .vcf.gz")
    p_roh.add_argument("vcf_file", type=Path)
    p_roh.add_argument("--sample", default=None)
    p_roh.add_argument("--min-run-sites", type=int, default=50)
    p_roh.add_argument("--min-span-bp", type=int, default=1_000_000)

    p_ban = sub.add_parser("banyan", help="BanyanDNA-lite 22-chr simulator + sqrt(f) Cholesky MVN hypothesis scorer")
    p_ban.add_argument("spec_json", type=Path, help="JSON with hypotheses, target, and observed_cm")
    p_ban.add_argument("--trials", type=int, default=80)
    p_ban.add_argument("--seed", type=int, default=42)

    p_lei = sub.add_parser("leiden-icw", help="Louvain+CC-refined ICW clustering with resolution gamma")
    p_lei.add_argument("csv_file", type=Path)
    p_lei.add_argument(
        "--proband", default=None, help="Proband kit ID (excluded from graph; selects candidate matches)"
    )
    p_lei.add_argument("--exclude", action="append", default=[], help="Kit ID to exclude (repeatable)")
    p_lei.add_argument("--resolution", type=float, default=1.0)
    p_lei.add_argument("--min-cm", type=float, default=20.0)
    p_lei.add_argument("--max-cm", type=float, default=400.0)
    p_lei.add_argument("--min-icw-cm", type=float, default=20.0)

    p_xdna = sub.add_parser("xdna-filter", help="Fibonacci X-DNA eligible ancestor filter (blocks M -> M)")
    p_xdna.add_argument(
        "pedigree_json", type=Path, nargs="?", default=None, help="JSON mapping id -> [father, mother, sex]"
    )
    p_xdna.add_argument("--gedcom", type=Path, default=None, help="Optional GEDCOM 5.5.1 file (replaces pedigree_json)")
    p_xdna.add_argument("--root", required=True)
    p_xdna.add_argument("--max-generations", type=int, default=8)

    p_yt = sub.add_parser("ydna-tmrca", help="Y-DNA Poisson-Gamma TMRCA estimator with 95% CI")
    p_yt.add_argument("--snps-a", type=int, required=True)
    p_yt.add_argument("--snps-b", type=int, required=True)
    p_yt.add_argument("--preset", choices=["bigy700", "yfull"], default="bigy700")
    p_yt.add_argument("--years-per-snp", type=float, default=None)
    p_yt.add_argument("--callable-bp", type=int, default=None, help="Intersected callable X-degenerate MSY length (bp)")
    p_yt.add_argument("--palindromic-bp", type=int, default=0, help="Palindromic MSY bp within callable_bp")

    p_cr = sub.add_parser("crest-2nd", help="CREST/Bonsai 2nd-degree classifier (~1750 cM: MHS/PHS/GP/AV)")
    p_cr.add_argument("--cm", type=float, required=True)
    p_cr.add_argument("--segments", type=int, required=True)
    p_cr.add_argument("--age-diff", type=float, default=None)

    p_fi = sub.add_parser("filter-ibd", help="ERSA 2.0 / ancIBD segment quality gate & pile-up mask")
    p_fi.add_argument("segments_json", type=Path)
    p_fi.add_argument("--min-cm", type=float, default=7.0)
    p_fi.add_argument("--min-snps-per-cm", type=float, default=220.0)
    p_fi.add_argument("--endogamy-bg-cm", type=float, default=0.0)

    p_an = sub.add_parser("ancestor-ibd", help="DRUID-style union of descendant IBD segments for ungenotyped ancestor")
    p_an.add_argument("segments_json", type=Path)

    p_ra = sub.add_parser("roh-audit", help="hapROH consanguinity vs endogamy classifier from ROH segment lengths (cM)")
    p_ra.add_argument("roh_cm", type=float, nargs="+")

    p_np = sub.add_parser("npe-prior", help="Stratified NPE divergence probability over M meioses (Larmuseau 2019)")
    p_np.add_argument("--meioses", type=int, required=True)
    p_np.add_argument("--lineage", choices=["ydna", "mtdna"], default="ydna")
    p_np.add_argument(
        "--stratum", choices=["rural_baseline", "general_historical", "urban_19c_low_ses"], default="rural_baseline"
    )

    p_vp = sub.add_parser("visual-phase", help="Viterbi HMM Visual Phasing for 3 siblings")
    p_vp.add_argument("windows_json", type=Path, help="JSON list of {pos_cm, ab, ac, bc} windows")
    p_vp.add_argument(
        "--recomb-prob",
        type=float,
        default=None,
        help="Optional fixed per-step recombination probability (default: distance-scaled Haldane)",
    )

    args = parser.parse_args(argv)
    try:
        if args.command == "ibd":
            segs = load_ibd_csv(args.csv_file, fmt=args.format)
            result = triangulate_ibd(
                segs,
                proband=args.proband,
                min_cm=args.min_cm,
                min_mutual_cm=args.min_mutual_cm,
                min_overlap_bp=args.min_overlap_bp,
            )
        elif args.command == "icw":
            edges = load_match_edges(args.csv_file)
            result = cluster_icw_matches(
                edges,
                min_shared_cm=args.min_cm,
                max_shared_cm=args.max_cm,
                exclude_kits=set(args.exclude),
                proband=args.proband,
                min_icw_cm=args.min_icw_cm,
            )
        elif args.command == "subtract":
            sub_edges = load_match_edges(args.csv_file)
            result = parental_subtract(
                sub_edges,
                child_kit=args.child,
                tested_parent_kit=args.parent,
                min_child_cm=args.min_cm,
                min_parent_cm=args.parent_min_cm,
                min_max_cm=args.min_max_cm,
                max_child_cm=args.max_child_cm,
            )
        elif args.command == "haplogroup":
            result = check_haplogroup_compatibility(args.lineage, args.tester_a, args.tester_b, args.type)
        elif args.command == "trio-vcf":
            result = verify_trio_vcf(args.vcf_file, args.proband, args.father, args.mother, min_sites=args.min_sites)
        elif args.command == "phase-trio":
            result = phase_trio_vcf(
                args.vcf_file,
                args.proband,
                args.father,
                args.mother,
                include_homozygous=args.include_homozygous,
            )
        elif args.command == "roh":
            result = estimate_roh_vcf(
                args.vcf_file,
                sample_col=args.sample,
                min_run_sites=args.min_run_sites,
                min_span_bp=args.min_span_bp,
            )
        elif args.command == "banyan":
            from scripts.dna_advanced import banyan_score_hypotheses

            spec = json.loads(args.spec_json.read_text(encoding="utf-8"))
            hyps = {name: {k: (v[0], v[1]) for k, v in ped.items()} for name, ped in spec["hypotheses"].items()}
            result = banyan_score_hypotheses(
                hyps,
                target=spec["target"],
                observed_cm=spec["observed_cm"],
                trials=args.trials,
                seed=args.seed,
            )
        elif args.command == "leiden-icw":
            from scripts.dna_advanced import leiden_cluster_icw

            raw_edges = [(a, b, w) for a, b, w, _ in load_match_edges(args.csv_file)]
            result = leiden_cluster_icw(
                raw_edges,
                resolution=args.resolution,
                min_cm=args.min_cm,
                max_cm=args.max_cm,
                proband=args.proband,
                exclude_kits=set(args.exclude),
                min_icw_cm=args.min_icw_cm,
            )
        elif args.command == "xdna-filter":
            from scripts.dna_advanced import xdna_eligible_ancestors

            if args.gedcom is not None:
                from scripts.gedcom_tool import parse_gedcom, read_gedcom_text
                from scripts.proof_engine import _norm_xref, _parent_edges, _primary_parents

                doc = parse_gedcom(read_gedcom_text(args.gedcom))
                pedges = _parent_edges(doc, biological_only=True, primary_family_only=True)
                ped: dict[str, tuple[str | None, str | None, str]] = {}
                for indi in doc.records_by_tag("INDI"):
                    if not indi.xref:
                        continue
                    fa, mo = _primary_parents(pedges.get(indi.xref, []))
                    sx_node = indi.find_first("SEX")
                    sx = sx_node.value.upper()[:1] if sx_node and sx_node.value else "U"
                    ped[indi.xref] = (fa, mo, sx)
                result = xdna_eligible_ancestors(ped, _norm_xref(args.root), max_generations=args.max_generations)
            elif args.pedigree_json is not None:
                raw_ped = json.loads(args.pedigree_json.read_text(encoding="utf-8"))
                ped = {k: (v[0], v[1], str(v[2])) for k, v in raw_ped.items()}
                result = xdna_eligible_ancestors(ped, args.root, max_generations=args.max_generations)
            else:
                raise ValueError("xdna-filter requires either pedigree_json or --gedcom <tree.ged>")
        elif args.command == "ydna-tmrca":
            from scripts.dna_advanced import ydna_tmrca

            result = ydna_tmrca(
                args.snps_a,
                args.snps_b,
                preset=args.preset,
                years_per_snp=args.years_per_snp,
                callable_bp=args.callable_bp,
                palindromic_bp=args.palindromic_bp,
            )
        elif args.command == "crest-2nd":
            from scripts.dna_advanced import classify_2nd_degree_crest

            result = classify_2nd_degree_crest(args.cm, args.segments, age_diff=args.age_diff)
        elif args.command == "filter-ibd":
            from scripts.dna_advanced import filter_ibd_segments

            segs = json.loads(args.segments_json.read_text(encoding="utf-8"))
            result = filter_ibd_segments(
                segs,
                min_cm=args.min_cm,
                min_snps_per_cm=args.min_snps_per_cm,
                endogamy_bg_cm=args.endogamy_bg_cm,
            )
        elif args.command == "ancestor-ibd":
            from scripts.dna_advanced import aggregate_ancestor_ibd_druid

            segs = json.loads(args.segments_json.read_text(encoding="utf-8"))
            result = aggregate_ancestor_ibd_druid(segs)
        elif args.command == "roh-audit":
            from scripts.dna_advanced import audit_roh_consanguinity

            result = audit_roh_consanguinity(args.roh_cm)
        elif args.command == "npe-prior":
            from scripts.dna_advanced import npe_divergence_probability

            result = npe_divergence_probability(args.meioses, lineage=args.lineage, stratum=args.stratum)
        else:
            from scripts.dna_advanced import visual_phase_siblings

            windows = json.loads(args.windows_json.read_text(encoding="utf-8"))
            result = visual_phase_siblings(windows, recomb_prob=args.recomb_prob)
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, csv.Error, json.JSONDecodeError) as exc:
        log.error("DNA tool failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
