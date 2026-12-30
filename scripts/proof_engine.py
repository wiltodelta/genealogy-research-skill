#!/usr/bin/env python3
"""Deterministic proof-chain auditor, relationship/kinship calculator, interview generator,
lossless GEDCOM patcher, and multi-calendar/Cyrillic-numeral utilities.

Zero external dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

import difflib
import heapq
import os
import re
import shutil
import stat
import tempfile
import unicodedata
from collections import deque
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

if __package__:
    from . import normalize_xref as _norm_xref
    from .demography import is_biological_famc
    from .gedcom_tool import (
        GedcomDocument,
        GedcomNode,
        _event_year_bounds,
        _source_independence_groups,
        is_living,
        parse_gedcom,
    )
else:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from scripts import normalize_xref as _norm_xref
    from scripts.demography import is_biological_famc
    from scripts.gedcom_tool import (
        GedcomDocument,
        GedcomNode,
        _event_year_bounds,
        _source_independence_groups,
        is_living,
        parse_gedcom,
    )

# Compact Shared cM Project v4 (Blaine Bettinger, 2020) reference ranges (avg, low, high)
SHARED_CM_V4: dict[str, tuple[float, float, float]] = {
    "Parent/Child": (3485.0, 2376.0, 3720.0),
    "Full Sibling": (2613.0, 1613.0, 3488.0),
    "Half Sibling": (1759.0, 1160.0, 2436.0),
    "Grandparent/Grandchild": (1754.0, 984.0, 2462.0),
    "Aunt/Uncle": (1741.0, 1201.0, 2282.0),
    "Half Aunt/Uncle": (871.0, 492.0, 1315.0),
    "Great-Grandparent": (887.0, 485.0, 1486.0),
    "Great-Aunt/Uncle": (850.0, 330.0, 1467.0),
    "1st Cousin": (866.0, 396.0, 1397.0),
    "Half 1st Cousin": (449.0, 156.0, 979.0),
    "1st Cousin 1x Removed": (433.0, 102.0, 980.0),
    "Half 1st Cousin 1x Removed": (224.0, 62.0, 469.0),
    "2nd Great-Grandparent": (444.0, 176.0, 712.0),
    "2nd Cousin": (229.0, 41.0, 592.0),
    "Half 2nd Cousin": (120.0, 10.0, 325.0),
    "2nd Cousin 1x Removed": (122.0, 14.0, 353.0),
    "3rd Cousin": (73.0, 0.0, 234.0),
    "3rd Cousin 1x Removed": (48.0, 0.0, 192.0),
    "4th Cousin": (35.0, 0.0, 139.0),
}

# Proof grade rank: higher is stronger
PROOF_RANK = {"weak": 0, "single-source": 1, "proved": 2}


def _display_name(indi: GedcomNode) -> str:
    n = indi.find_first("NAME")
    return (n.value if n else (indi.xref or "")).replace("/", "").strip()


def _parent_edges(
    doc: GedcomDocument,
    *,
    biological_only: bool = False,
    primary_family_only: bool = False,
) -> dict[str, list[tuple[str, str, GedcomNode]]]:
    """Map child_xref -> list of (parent_xref, role_label, fam_node), optionally filtering PEDI and primary FAMC."""
    edges: dict[str, list[tuple[str, str, GedcomNode]]] = {}
    for indi in doc.records_by_tag("INDI"):
        if not indi.xref:
            continue
        out: list[tuple[str, str, GedcomNode]] = []
        for famc in indi.find_all("FAMC"):
            if biological_only and not is_biological_famc(famc):
                continue
            fam = doc.by_xref.get(famc.value)
            if fam is None or fam.tag != "FAM":
                continue
            for role, label in (("HUSB", "father"), ("WIFE", "mother")):
                pnode = fam.find_first(role)
                if pnode and pnode.value in doc.by_xref:
                    out.append((pnode.value, label, fam))
            if primary_family_only and out:
                break
        edges[indi.xref] = out
    return edges


def _primary_parents(edges_list: list[tuple[str, str, GedcomNode]]) -> tuple[str | None, str | None]:
    """Extract (father_xref, mother_xref) strictly from the first/primary FAMC in an edge list."""
    if not edges_list:
        return None, None
    primary_fam = edges_list[0][2]
    same_fam = [item for item in edges_list if item[2] is primary_fam]
    fa = next((p for p, role, _ in same_fam if role == "father"), None)
    mo = next((p for p, role, _ in same_fam if role == "mother"), None)
    return fa, mo


def _grade_parent_edge(
    child: GedcomNode,
    fam: GedcomNode,
    indep_groups: dict[str, str],
    known_sources: set[str] | None = None,
) -> tuple[str, int]:
    """Grade child -> parent proof link by distinct resolved independence_group count on birth/christening/family."""
    sour_ids: list[str] = []
    for ev_tag in ("BIRT", "CHR"):
        for ev in child.find_all(ev_tag):
            sour_ids.extend(s.value for s in ev.find_all("SOUR"))
    sour_ids.extend(s.value for s in fam.find_all("SOUR"))
    if known_sources is not None:
        sour_ids = [sid for sid in sour_ids if sid in known_sources]
    groups = {indep_groups.get(sid, sid) for sid in sour_ids if sid}
    if len(groups) >= 2:
        return ("proved", len(groups))
    if len(groups) == 1:
        return ("single-source", 1)
    return ("weak", 0)


def check_proof_chains(doc: GedcomDocument, root_xref: str, *, max_generations: int = 10) -> dict[str, Any]:
    """Grade child->parent edges and rank weakest links by blast radius (ancestors behind each edge)."""
    root = _norm_xref(root_xref)
    if root not in doc.by_xref or doc.by_xref[root].tag != "INDI":
        raise ValueError(f"Root individual {root} not found in GEDCOM.")

    indep_groups = _source_independence_groups(doc)
    known_sources = {s.xref for s in doc.records_by_tag("SOUR") if s.xref}
    pedges = _parent_edges(doc)

    # Dijkstra over strongest-route proof quality: state = (-min_rank_so_far, gen, pid, first_weak_edge)
    best_rank: dict[str, int] = {root: 2}
    best_first_weak: dict[str, tuple[str, str, str] | None] = {root: None}
    best_gen: dict[str, int] = {root: 0}
    heap: list[tuple[int, int, str, tuple[str, str, str] | None]] = [(-2, 0, root, None)]
    edge_grades: dict[tuple[str, str], dict[str, Any]] = {}

    while heap:
        neg_rank, gen, pid, first_weak = heapq.heappop(heap)
        cur_rank = -neg_rank
        if cur_rank < best_rank.get(pid, -1) or gen >= max_generations:
            continue
        child_node = doc.by_xref[pid]
        for parent_id, role, fam in pedges.get(pid, ()):
            grade, n_groups = _grade_parent_edge(child_node, fam, indep_groups, known_sources)
            e_rank = PROOF_RANK[grade]
            edge_grades[(pid, parent_id)] = {
                "child_id": pid,
                "child_name": _display_name(child_node),
                "parent_id": parent_id,
                "parent_name": _display_name(doc.by_xref[parent_id]),
                "role": role,
                "grade": grade,
                "independent_groups": n_groups,
                "generation": gen + 1,
            }
            next_rank = min(cur_rank, e_rank)
            next_weak = first_weak if first_weak is not None else ((pid, parent_id, grade) if e_rank < 2 else None)
            prev_rank = best_rank.get(parent_id, -1)
            if next_rank > prev_rank or (next_rank == prev_rank and gen + 1 < best_gen.get(parent_id, 999)):
                best_rank[parent_id] = next_rank
                best_gen[parent_id] = gen + 1
                best_first_weak[parent_id] = next_weak
                heapq.heappush(heap, (-next_rank, gen + 1, parent_id, next_weak))

    # Compute upstream ancestors behind every non-proved edge (so deeper weak links are never masked)
    def _upstream_ancestors(start: str, remaining_gens: int) -> set[str]:
        found: set[str] = {start}
        q: deque[tuple[str, int]] = deque([(start, 0)])
        while q:
            cur, d = q.popleft()
            if d >= remaining_gens:
                continue
            for p_id, _r, _f in pedges.get(cur, ()):
                if p_id not in found:
                    found.add(p_id)
                    q.append((p_id, d + 1))
        return found

    first_weak_counts: dict[tuple[str, str], list[str]] = {}
    for anc_id, fw in best_first_weak.items():
        if fw is not None:
            first_weak_counts.setdefault((fw[0], fw[1]), []).append(anc_id)

    weak_steps: list[dict[str, Any]] = []
    for (cid, pid), meta_orig in edge_grades.items():
        if meta_orig["grade"] == "proved":
            continue
        meta = dict(meta_orig)
        upstream = _upstream_ancestors(pid, max(0, max_generations - meta["generation"]))
        meta["ancestors_behind"] = len(upstream)
        meta["exclusively_blocked"] = len(first_weak_counts.get((cid, pid), []))
        meta["blocked_ids"] = sorted(upstream)
        weak_steps.append(meta)
    weak_steps.sort(key=lambda x: (-x["ancestors_behind"], x["generation"], x["child_id"]))

    grade_counts = {"proved": 0, "single-source": 0, "weak": 0}
    for meta in edge_grades.values():
        grade_counts[meta["grade"]] += 1

    # Compute Cazes & Cazes (1996) implex I(g) and Colleau/Meuwissen-Luo inbreeding F on biological ancestors of root
    from scripts.demography import compute_implex_by_generation, compute_inbreeding_colleau

    bio_pedges = _parent_edges(doc, biological_only=True, primary_family_only=True)
    bio_parents: dict[str, tuple[str | None, str | None]] = {}
    q_bio: deque[str] = deque([root])
    seen_bio: set[str] = {root}
    while q_bio:
        cur = q_bio.popleft()
        fa, mo = _primary_parents(bio_pedges.get(cur, []))
        if fa or mo:
            bio_parents[cur] = (fa, mo)
            for p in (fa, mo):
                if p and p not in seen_bio:
                    seen_bio.add(p)
                    q_bio.append(p)
    implex_rows = compute_implex_by_generation(bio_parents, root, max_generations=max_generations)
    try:
        f_map = compute_inbreeding_colleau(bio_parents)
        root_f = f_map.get(root, 0.0)
    except ValueError:
        root_f = None

    return {
        "root": root,
        "root_name": _display_name(doc.by_xref[root]),
        "root_inbreeding_F": root_f,
        "ancestors_reached": len(best_rank) - 1,
        "edges_checked": len(edge_grades),
        "grade_counts": grade_counts,
        "implex_by_generation": implex_rows,
        "weak_steps": weak_steps,
    }


def generate_relative_questions(
    doc: GedcomDocument,
    root_xref: str,
    *,
    max_generations: int = 6,
    reference_year: int | None = None,
) -> str:
    """Generate a living-safe, maternal/paternal-balanced interview question sheet from GEDCOM gaps."""
    root = _norm_xref(root_xref)
    if root not in doc.by_xref or doc.by_xref[root].tag != "INDI":
        raise ValueError(f"Root individual {root} not found in GEDCOM.")

    living_ids = {
        indi.xref for indi in doc.records_by_tag("INDI") if indi.xref and is_living(indi, reference_year, doc)
    }
    pedges = _parent_edges(doc)
    proof = check_proof_chains(doc, root, max_generations=max_generations)
    weak_set = {(w["child_id"], w["parent_id"]) for w in proof["weak_steps"]}

    # Collect ancestors tagged by side ("paternal", "maternal", "root")
    queue: list[tuple[str, int, str]] = [(root, 0, "root")]
    visited: set[str] = {root}
    by_side: dict[str, list[str]] = {"paternal": [], "maternal": []}

    while queue:
        pid, gen, side = queue.pop(0)
        if gen >= max_generations:
            continue
        for parent_id, role, _fam in pedges.get(pid, ()):
            if parent_id in visited:
                continue
            visited.add(parent_id)
            next_side = ("paternal" if role == "father" else "maternal") if gen == 0 else side
            queue.append((parent_id, gen + 1, next_side))
            if parent_id in living_ids:
                continue
            pnode = doc.by_xref[parent_id]
            pname = _display_name(pnode)
            b_min, _ = _event_year_bounds(pnode, "BIRT")
            d_min, _ = _event_year_bounds(pnode, "DEAT")
            lifespan = f"({b_min or '?'} - {d_min or '?'})"
            birt = pnode.find_first("BIRT")
            b_plac = birt.find_first("PLAC") if birt else None
            p_parents = pedges.get(parent_id, [])
            questions_for_person: list[str] = []
            if (pid, parent_id) in weak_set:
                if pid in living_ids and gen == 1 and side in ("paternal", "maternal"):
                    child_ref = "your father" if side == "paternal" else "your mother"
                elif pid in living_ids:
                    child_ref = "a living family member"
                else:
                    child_ref = f"**{_display_name(doc.by_xref[pid])}**"
                questions_for_person.append(
                    f"Do you have any document or family memory confirming that **{pname}** {lifespan} "
                    f"was the {role} of {child_ref}?"
                )
            if len(p_parents) < 2:
                questions_for_person.append(
                    f"Who were the parents (including mother's maiden surname) of **{pname}** {lifespan}?"
                )
            if b_min is None or b_plac is None:
                questions_for_person.append(
                    f"Where and when exactly was **{pname}** {lifespan} born, "
                    "and which village/parish did the family come from?"
                )
            if pnode.find_first("OCCU") is None and gen >= 1:
                questions_for_person.append(f"What was **{pname}**'s occupation, workplace, or military service?")
            for q in questions_for_person[:2]:
                by_side[next_side if next_side in by_side else "paternal"].append(q)

    root_heading = "Living Root" if root in living_ids else _display_name(doc.by_xref[root])
    lines = [f"# Family Interview Questions (for {root_heading})", ""]
    for heading, key in (("Paternal Line", "paternal"), ("Maternal Line", "maternal")):
        if by_side[key]:
            lines.extend([f"## {heading}", ""])
            for idx, q in enumerate(by_side[key][:10], 1):
                lines.append(f"{idx}. {q}")
            lines.append("")

    lines.extend(
        [
            "## Closing Open Questions",
            "",
            "1. Are there any old photo albums, letters, passports, labor books, "
            "or documents with writing on the back?",
            "2. Which cemeteries and family plots are grandparents and great-grandparents buried in?",
            "3. Are there any family migration stories, surname spelling changes, "
            "or cousins in other cities/countries we should talk to?",
            "",
        ]
    )
    return "\n".join(lines)


def _format_relationship_label(d1: int, d2: int, shared_parents_at_lca: int) -> str:
    """Human-readable English relationship label from LCA distances (d1, d2)."""
    lo, hi = min(d1, d2), max(d1, d2)
    removed = hi - lo
    half = "Half " if shared_parents_at_lca == 1 and lo >= 1 else ""
    if lo == 0:
        if hi == 0:
            return "Self"
        if hi == 1:
            return "Parent/Child"
        if hi == 2:
            return "Grandparent/Grandchild"
        if hi == 3:
            return "Great-Grandparent"
        gg_n = hi - 2
        ord_g = {2: "2nd", 3: "3rd"}.get(gg_n, f"{gg_n}th")
        return f"{ord_g} Great-Grandparent"
    if lo == 1 and removed == 0:
        return "Full Sibling" if shared_parents_at_lca >= 2 else "Half Sibling"
    if lo == 1:
        if removed == 1:
            return f"{half}Aunt/Uncle"
        if removed == 2:
            return f"{half}Great-Aunt/Uncle"
        return f"{half}{removed - 1}x Great-Aunt/Uncle"
    cousin_n = lo - 1
    ord_suffix = {1: "1st", 2: "2nd", 3: "3rd"}.get(cousin_n, f"{cousin_n}th")
    rem_str = "" if removed == 0 else f" {removed}x Removed"
    return f"{half}{ord_suffix} Cousin{rem_str}"


def calculate_relationship(
    doc: GedcomDocument,
    id1: str,
    id2: str,
    *,
    observed_cm: float | None = None,
) -> dict[str, Any]:
    """Compute exact DAG relationship, Wright's inbreeding F, kinship f(a,b), and Shared cM v4 check."""
    a, b = _norm_xref(id1), _norm_xref(id2)
    for x in (a, b):
        if x not in doc.by_xref or doc.by_xref[x].tag != "INDI":
            raise ValueError(f"Individual {x} not found in GEDCOM.")

    # Build biological parent map from a single biological FAMC per person (never mixing two FAMCs)
    parents_map: dict[str, tuple[str | None, str | None]] = {}
    for indi in doc.records_by_tag("INDI"):
        if not indi.xref:
            continue
        for famc in indi.find_all("FAMC"):
            if not is_biological_famc(famc):
                continue
            fam = doc.by_xref.get(famc.value)
            if fam is None or fam.tag != "FAM":
                continue
            h_node = fam.find_first("HUSB")
            w_node = fam.find_first("WIFE")
            fa = h_node.value if h_node and h_node.value in doc.by_xref else None
            mo = w_node.value if w_node and w_node.value in doc.by_xref else None
            if fa or mo:
                parents_map[indi.xref] = (fa, mo)
                break

    # Reject ancestor cycles explicitly before recursion
    topo_cache: dict[str, int] = {}

    def topo_rank(pid: str, visiting: set[str] | None = None) -> int:
        if pid in topo_cache:
            return topo_cache[pid]
        vis = visiting if visiting is not None else set()
        if pid in vis:
            raise ValueError(f"Ancestor cycle detected involving {pid}")
        vis.add(pid)
        fa, mo = parents_map.get(pid, (None, None))
        r = 0
        if fa:
            r = max(r, topo_rank(fa, vis) + 1)
        if mo:
            r = max(r, topo_rank(mo, vis) + 1)
        vis.remove(pid)
        topo_cache[pid] = r
        return r

    topo_rank(a)
    topo_rank(b)

    kin_cache: dict[tuple[str, str], Fraction] = {}

    def kinship(x: str | None, y: str | None) -> Fraction:
        if x is None or y is None:
            return Fraction(0)
        key = (x, y) if x <= y else (y, x)
        if key in kin_cache:
            return kin_cache[key]
        if x == y:
            fa, mo = parents_map.get(x, (None, None))
            val = Fraction(1, 2) * (Fraction(1) + kinship(fa, mo))
        else:
            # Always expand the topologically younger node
            rx, ry = topo_rank(x), topo_rank(y)
            young, old = (x, y) if (rx > ry or (rx == ry and x > y)) else (y, x)
            fa, mo = parents_map.get(young, (None, None))
            val = Fraction(1, 2) * (kinship(fa, old) + kinship(mo, old))
        kin_cache[key] = val
        return val

    def all_ancestors(start: str) -> dict[str, int]:
        dist: dict[str, int] = {start: 0}
        q: list[tuple[str, int]] = [(start, 0)]
        while q:
            cur, d = q.pop(0)
            for p in parents_map.get(cur, (None, None)):
                if p and (p not in dist or d + 1 < dist[p]):
                    dist[p] = d + 1
                    q.append((p, d + 1))
        return dist

    anc_a = all_ancestors(a)
    anc_b = all_ancestors(b)
    common = set(anc_a) & set(anc_b)

    # Filter to Lowest Common Ancestors (LCAs whose children are not also common ancestors)
    lcas = []
    for c in sorted(common):
        # Check if any descendant of c is in common with smaller total distance
        fa_children_in_common = False
        for other in common:
            if other == c:
                continue
            if c in parents_map.get(other, (None, None)):
                fa_children_in_common = True
                break
        if not fa_children_in_common:
            lcas.append((anc_a[c] + anc_b[c], anc_a[c], anc_b[c], c))
    lcas.sort()

    # Group paired LCA couples at the same (d1, d2)
    primary_label = "Unrelated (no common ancestor in GEDCOM)"
    if lcas:
        _, d1, d2, first_lca = lcas[0]
        same_dist_lcas = [c for _, x1, x2, c in lcas if (x1, x2) == (d1, d2)]
        primary_label = _format_relationship_label(d1, d2, len(same_dist_lcas))

    f_ab = kinship(a, b)
    fa_a, mo_a = parents_map.get(a, (None, None))
    fa_b, mo_b = parents_map.get(b, (None, None))
    inbreeding_a = kinship(fa_a, mo_a)
    inbreeding_b = kinship(fa_b, mo_b)

    cm_range = SHARED_CM_V4.get(primary_label)
    use_v4_range = bool(cm_range and len(lcas) <= 2 and inbreeding_a == 0 and inbreeding_b == 0)
    expected_cm = (
        round(cm_range[0], 1)
        if (use_v4_range and cm_range is not None)
        else round(min(3485.0, float(4 * f_ab) * 3485.0), 1)
    )
    dna_assessment: dict[str, Any] | None = None
    if observed_cm is not None:
        if use_v4_range and cm_range is not None:
            avg_cm, low_cm, high_cm = cm_range
            status = "consistent" if low_cm <= observed_cm <= high_cm else "outlier"
            dna_assessment = {
                "observed_cm": observed_cm,
                "expected_range_v4": [low_cm, high_cm],
                "expected_avg_v4": avg_cm,
                "status": status,
                "note": (
                    "Within Shared cM Project v4 99% range."
                    if status == "consistent"
                    else "Outside Shared cM v4 range; check for half-relationship, pedigree collapse, endogamy, or NPE."
                ),
            }
        else:
            dna_assessment = {
                "observed_cm": observed_cm,
                "expected_from_kinship_cm": expected_cm,
                "status": "estimated",
            }

    return {
        "person_a": {"id": a, "name": _display_name(doc.by_xref[a]), "inbreeding_F": str(inbreeding_a)},
        "person_b": {"id": b, "name": _display_name(doc.by_xref[b]), "inbreeding_F": str(inbreeding_b)},
        "relationship": primary_label,
        "kinship_coefficient": str(f_ab),
        "expected_shared_cm": expected_cm,
        "lcas": [{"id": c, "name": _display_name(doc.by_xref[c]), "dist_a": x1, "dist_b": x2} for _, x1, x2, c in lcas],
        "dna_assessment": dna_assessment,
    }


_VALID_GED_TAG_RE = re.compile(r"^[A-Z0-9_]+$")
_REPEATABLE_SUBTAGS = frozenset({"SOUR", "NOTE", "OBJE"})


def _detect_codec_and_bom(raw: bytes) -> tuple[str, bytes]:
    if raw.startswith(b"\xef\xbb\xbf"):
        return ("utf-8", b"\xef\xbb\xbf")
    if raw.startswith(b"\xff\xfe"):
        return ("utf-16-le", b"\xff\xfe")
    if raw.startswith(b"\xfe\xff"):
        return ("utf-16-be", b"\xfe\xff")
    head = raw[:512].upper()
    if b"1 CHAR WINDOWS-1251" in head or b"1 CHAR CP1251" in head:
        return ("cp1251", b"")
    if b"1 CHAR ANSI" in head or b"1 CHAR WINDOWS-1252" in head:
        try:
            raw.decode("utf-8")
            return ("utf-8", b"")
        except UnicodeDecodeError:
            return ("cp1252", b"")
    try:
        raw.decode("utf-8")
        return ("utf-8", b"")
    except UnicodeDecodeError:
        return ("cp1251", b"")


def patch_gedcom_lossless(
    gedcom_path: Path,
    *,
    person_xref: str,
    tag: str,
    value: str,
    subtag: str | None = None,
    apply: bool = False,
    force_risk: bool = False,
) -> dict[str, Any]:
    """Lossless byte-preserving GEDCOM patcher with unified diff preview and two-tier backups."""
    target = _norm_xref(person_xref)
    tag_up = tag.strip().upper()
    if not _VALID_GED_TAG_RE.match(tag_up):
        raise ValueError(f"Invalid GEDCOM tag: {tag!r}")
    sub_up = subtag.strip().upper() if subtag else None
    if sub_up is not None and not _VALID_GED_TAG_RE.match(sub_up):
        raise ValueError(f"Invalid GEDCOM subtag: {subtag!r}")

    raw_bytes = gedcom_path.read_bytes()
    codec, bom = _detect_codec_and_bom(raw_bytes)
    original_text = raw_bytes[len(bom) :].decode(codec)
    lines = re.findall(r"[^\r\n]*(?:\r\n|\r|\n)?", original_text)
    if lines and lines[-1] == "":
        lines.pop()
    newline = "\r\n" if "\r\n" in original_text else "\n"

    # Locate the target 0 @IX@ INDI record block verbatim
    start_idx = next(
        (i for i, ln in enumerate(lines) if ln.startswith(f"0 {target} INDI")),
        None,
    )
    if start_idx is None:
        raise ValueError(f"INDI record {target} not found in {gedcom_path}")
    end_idx = next((i for i in range(start_idx + 1, len(lines)) if lines[i].startswith("0 ")), len(lines))

    updated_lines = list(lines)
    clean_val = re.sub(r"\s+", " ", value).strip()

    def _ensure_prev_newline(insert_idx: int) -> None:
        if insert_idx > 0 and not updated_lines[insert_idx - 1].endswith(("\n", "\r")):
            updated_lines[insert_idx - 1] = updated_lines[insert_idx - 1] + newline

    if sub_up:
        ev_idx = next(
            (
                i
                for i in range(start_idx + 1, end_idx)
                if updated_lines[i].strip() == f"1 {tag_up}" or updated_lines[i].startswith(f"1 {tag_up} ")
            ),
            None,
        )
        if ev_idx is not None:
            if updated_lines[ev_idx].strip() == f"1 {tag_up} Y":
                updated_lines[ev_idx] = f"1 {tag_up}{newline}"
            ev_end = next(
                (i for i in range(ev_idx + 1, end_idx) if updated_lines[i].startswith("1 ")),
                end_idx,
            )
            if sub_up in _REPEATABLE_SUBTAGS:
                # Never clobber existing citations/notes and orphan their 3 PAGE children
                _ensure_prev_newline(ev_end)
                updated_lines.insert(ev_end, f"2 {sub_up} {clean_val}{newline}")
            else:
                sub_idx = next(
                    (
                        i
                        for i in range(ev_idx + 1, ev_end)
                        if updated_lines[i].startswith(f"2 {sub_up} ") or updated_lines[i].strip() == f"2 {sub_up}"
                    ),
                    None,
                )
                if sub_idx is not None:
                    # Drop any level-3+ children belonging to the replaced subtag (e.g. 3 MAP / 3 TIME)
                    sub_end = sub_idx + 1
                    while sub_end < ev_end:
                        m_lvl = re.match(r"^(\d+)\s+", updated_lines[sub_end])
                        if m_lvl and int(m_lvl.group(1)) > 2:
                            sub_end += 1
                        else:
                            break
                    updated_lines[sub_idx:sub_end] = [f"2 {sub_up} {clean_val}{newline}"]
                else:
                    _ensure_prev_newline(ev_end)
                    updated_lines.insert(ev_end, f"2 {sub_up} {clean_val}{newline}")
        else:
            _ensure_prev_newline(end_idx)
            updated_lines.insert(end_idx, f"1 {tag_up}{newline}")
            updated_lines.insert(end_idx + 1, f"2 {sub_up} {clean_val}{newline}")
    else:
        _ensure_prev_newline(end_idx)
        updated_lines.insert(end_idx, f"1 {tag_up} {clean_val}{newline}")

    new_text = "".join(updated_lines)
    new_bytes = bom + new_text.encode(codec)
    # Validate syntax and compute Merge/Edit Risk Gate delta only when content actually changed
    if new_bytes == raw_bytes:
        risk_gate = {"new_errors": [], "new_warnings": [], "blocked": False, "overridden": False}
    else:
        before_doc = parse_gedcom(original_text)
        after_doc = parse_gedcom(new_text)
        from scripts.gedcom_tool import validate_gedcom

        before_val = validate_gedcom(before_doc)
        after_val = validate_gedcom(after_doc)
        new_errors = sorted(
            e
            for e in (set(after_val["errors"]) - set(before_val["errors"]))
            if "broken SOUR pointer" not in e and "broken OBJE pointer" not in e
        )
        new_demo_warnings = sorted(
            w for w in (set(after_val["warnings"]) - set(before_val["warnings"])) if "has no SOUR citation" not in w
        )
        risk_blocked = bool(new_errors or len(new_demo_warnings) >= 2)
        risk_gate = {
            "new_errors": new_errors,
            "new_warnings": new_demo_warnings,
            "blocked": risk_blocked and not force_risk,
            "overridden": bool(risk_blocked and force_risk),
        }

    diff_text = "".join(
        difflib.unified_diff(
            lines,
            updated_lines,
            fromfile=f"a/{gedcom_path.name}",
            tofile=f"b/{gedcom_path.name}",
            n=2,
        )
    )
    backups: list[str] = []
    if apply and new_bytes != raw_bytes and not risk_gate["blocked"]:
        orig_mode = stat.S_IMODE(gedcom_path.stat().st_mode)
        imm_backup = gedcom_path.with_name(f"{gedcom_path.stem}.before-patch{gedcom_path.suffix}")
        if not imm_backup.exists():
            shutil.copy2(gedcom_path, imm_backup)
            backups.append(str(imm_backup))
        rolling_bak = gedcom_path.with_suffix(gedcom_path.suffix + ".bak")
        shutil.copy2(gedcom_path, rolling_bak)
        backups.append(str(rolling_bak))
        fd, tmp_name = tempfile.mkstemp(dir=str(gedcom_path.parent), prefix=f".{gedcom_path.name}.", suffix=".tmp")
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(new_bytes)
            os.chmod(tmp_path, orig_mode)
            os.replace(tmp_path, gedcom_path)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise

    return {
        "applied": bool(apply and new_bytes != raw_bytes and not risk_gate["blocked"]),
        "diff": diff_text,
        "backups": backups,
        "risk_gate": risk_gate,
    }


# --- Multi-Calendar Utilities (Hebrew, French Republican, Church Slavonic Numerals) ---

_FRENCH_MONTHS = (
    "Vendemiaire",
    "Brumaire",
    "Frimaire",
    "Nivose",
    "Pluviose",
    "Ventose",
    "Germinal",
    "Floreal",
    "Prairial",
    "Messidor",
    "Thermidor",
    "Fructidor",
    "Sansculottides",
)
_FRENCH_EPOCH = date(1792, 9, 22)

_HEBREW_GEMATRIA: dict[str, int] = {
    "א": 1,
    "ב": 2,
    "ג": 3,
    "ד": 4,
    "ה": 5,
    "ו": 6,
    "ז": 7,
    "ח": 8,
    "ט": 9,
    "י": 10,
    "כ": 20,
    "ך": 20,
    "ל": 30,
    "מ": 40,
    "ם": 40,
    "נ": 50,
    "ן": 50,
    "ס": 60,
    "ע": 70,
    "פ": 80,
    "ף": 80,
    "צ": 90,
    "ץ": 90,
    "ק": 100,
    "ר": 200,
    "ש": 300,
    "ת": 400,
}

_CYRILLIC_NUMERALS: dict[str, int] = {
    "а": 1,
    "в": 2,
    "г": 3,
    "д": 4,
    "е": 5,
    "є": 5,
    "ѕ": 6,
    "з": 7,
    "и": 8,
    "ѳ": 9,
    "і": 10,
    "ї": 10,
    "к": 20,
    "л": 30,
    "м": 40,
    "н": 50,
    "ѯ": 60,
    "о": 70,
    "п": 80,
    "ч": 90,
    "ҁ": 90,
    "р": 100,
    "с": 200,
    "т": 300,
    "у": 400,
    "ѵ": 400,
    "ф": 500,
    "х": 600,
    "ѱ": 700,
    "ѡ": 800,
    "ѿ": 800,
    "ц": 900,
}

_FRENCH_YEAR_STARTS = (
    date(1792, 9, 22),
    date(1793, 9, 22),
    date(1794, 9, 22),
    date(1795, 9, 23),
    date(1796, 9, 22),
    date(1797, 9, 22),
    date(1798, 9, 22),
    date(1799, 9, 23),
    date(1800, 9, 23),
    date(1801, 9, 23),
    date(1802, 9, 23),
    date(1803, 9, 24),
    date(1804, 9, 23),
    date(1805, 9, 23),
    date(1806, 9, 23),
)
_FRENCH_END = date(1805, 12, 31)
_ROMAN_YEARS: dict[str, int] = {
    "i": 1,
    "ii": 2,
    "iii": 3,
    "iv": 4,
    "v": 5,
    "vi": 6,
    "vii": 7,
    "viii": 8,
    "ix": 9,
    "x": 10,
    "xi": 11,
    "xii": 12,
    "xiii": 13,
    "xiv": 14,
}


def gregorian_to_french_republican(iso_date: str) -> dict[str, Any]:
    """Convert Gregorian YYYY-MM-DD (1792-09-22..1805-12-31) to French Republican calendar."""
    dt = date.fromisoformat(iso_date)
    if dt < _FRENCH_EPOCH or dt > _FRENCH_END:
        raise ValueError("Date outside official French Republican calendar span (1792-09-22 to 1805-12-31).")
    rep_year = 0
    day_of_year = 0
    for idx in range(len(_FRENCH_YEAR_STARTS) - 1):
        if _FRENCH_YEAR_STARTS[idx] <= dt < _FRENCH_YEAR_STARTS[idx + 1]:
            rep_year = idx + 1
            day_of_year = (dt - _FRENCH_YEAR_STARTS[idx]).days
            break
    month_idx = min(day_of_year // 30, 12)
    day_num = (day_of_year % 30) + 1 if month_idx < 12 else (day_of_year - 360) + 1
    return {
        "input_date": iso_date,
        "calendar": "french-republican",
        "year": rep_year,
        "month": _FRENCH_MONTHS[month_idx],
        "day": day_num,
        "formatted": f"{day_num} {_FRENCH_MONTHS[month_idx]} An {rep_year}",
    }


def french_republican_to_gregorian(text: str) -> dict[str, Any]:
    """Convert a French Republican date (e.g. '18 Brumaire An 8' or '18 Brumaire Year VIII') to Gregorian YYYY-MM-DD."""
    folded = "".join(ch for ch in unicodedata.normalize("NFKD", text.strip().lower()) if not unicodedata.combining(ch))
    m = re.match(r"^(\d{1,2})\s+([a-z]+)\s+(?:an|year|yr)?\s*([ivx]+|\d{1,2})$", folded)
    if not m:
        raise ValueError(f"Unrecognized French Republican date format: {text!r}")
    day_num = int(m.group(1))
    month_raw = m.group(2)
    year_raw = m.group(3)
    month_idx = next((i for i, mn in enumerate(_FRENCH_MONTHS) if mn.lower() == month_raw), None)
    if month_idx is None:
        raise ValueError(f"Unknown French Republican month: {month_raw!r}")
    rep_year = int(year_raw) if year_raw.isdigit() else _ROMAN_YEARS.get(year_raw, 0)
    if not (1 <= rep_year <= 14):
        raise ValueError(f"French Republican year must be between 1 and 14 (got {year_raw!r}).")
    if month_idx == 12:
        if rep_year < len(_FRENCH_YEAR_STARTS):
            max_day = (_FRENCH_YEAR_STARTS[rep_year] - _FRENCH_YEAR_STARTS[rep_year - 1]).days - 360
        else:
            max_day = 5
    else:
        max_day = 30
    if not (1 <= day_num <= max_day):
        raise ValueError(f"Invalid day {day_num} for {_FRENCH_MONTHS[month_idx]} An {rep_year}.")
    offset = month_idx * 30 + (day_num - 1)
    dt = _FRENCH_YEAR_STARTS[rep_year - 1] + timedelta(days=offset)
    if dt > _FRENCH_END:
        raise ValueError(f"Date {text!r} falls after official abolition (1805-12-31).")
    return {
        "input_date": text,
        "calendar": "gregorian",
        "gregorian_date": dt.isoformat(),
    }


def decode_hebrew_gematria_year(text: str, *, minor_era: bool = True) -> dict[str, Any]:
    """Decode a Hebrew gravestone gematria year (handles ה׳ thousands prefix and לפ״ק/לפ״ג suffix)."""
    raw = text.strip()
    is_major_era = bool(re.search(r'לפ["״\']?ג\s*$', raw))
    s = re.sub(r'לפ["״\']?[קג]\s*$', "", raw).strip()
    thousands = 0
    m_thou = re.match(r"^([א-ה])[׳']", s)
    if m_thou:
        thousands = _HEBREW_GEMATRIA[m_thou.group(1)] * 1000
        s = s[m_thou.end() :]
    cleaned = re.sub(r'["״׳\'\s-]', "", s)
    # In explicit major era (לפ״ג) without geresh, a leading ה followed by hundreds/tens denotes 5000
    if thousands == 0 and is_major_era and len(cleaned) >= 2 and cleaned[0] in {"א", "ב", "ג", "ד", "ה"}:
        thousands = _HEBREW_GEMATRIA[cleaned[0]] * 1000
        cleaned = cleaned[1:]
    if not cleaned:
        raise ValueError(f"No Hebrew numeral letters found in {text!r}")
    total = 0
    for ch in cleaned:
        if ch not in _HEBREW_GEMATRIA:
            raise ValueError(f"Unknown Hebrew numeral character {ch!r} in {text!r}")
        total += _HEBREW_GEMATRIA[ch]
    hebrew_year = thousands + total if thousands else (total + 5000 if (minor_era and total < 1000) else total)
    ce_end = hebrew_year - 3760
    return {
        "input": text,
        "hebrew_year": hebrew_year,
        "gregorian_span": f"{ce_end - 1}/{ce_end}",
        "note": "Hebrew year starts in Tishrei (Sep/Oct); exact day/month requires full Hebrew date.",
    }


def decode_cyrillic_numeral(text: str, *, byzantine_era: bool = True) -> dict[str, Any]:
    """Decode Church Slavonic Cyrillic numeral (e.g. ҂зрчз -> 7197 AM -> 1688/1689 CE)."""
    # Strip combining titlo diacritics (\u0483-\u0487) and whitespace/punctuation
    s = re.sub(r"[\u0483-\u0487\s.\-]", "", text.strip().lower())
    total = 0
    i = 0
    while i < len(s):
        if s[i] == "҂" and i + 1 < len(s) and s[i + 1] in _CYRILLIC_NUMERALS:
            total += _CYRILLIC_NUMERALS[s[i + 1]] * 1000
            i += 2
        elif s[i] in _CYRILLIC_NUMERALS:
            total += _CYRILLIC_NUMERALS[s[i]]
            i += 1
        else:
            raise ValueError(f"Unknown Church Slavonic numeral character {s[i]!r} in {text!r}")
    if total == 0:
        raise ValueError(f"No Church Slavonic numeral characters decoded from {text!r}")
    out: dict[str, Any] = {"input": text, "numeric_value": total}
    if byzantine_era and total >= 5509:
        out["ce_jan_aug"] = total - 5508
        out["ce_sep_dec"] = total - 5509
        out["gregorian_span"] = f"{total - 5509}/{total - 5508}"
    return out


# --- Self-Contained SVG Ancestor Fan Chart (with gaps / xdna / collapse overlays) ---


def _compact_fan_lines(indi: GedcomNode, *, is_living_person: bool, max_chars: int) -> tuple[str, str]:
    """Return (line1, line2) preserving surname + given name without overflowing wedge bounds."""
    if is_living_person:
        return ("Living", "")
    full = _display_name(indi)
    parts = full.split()
    if len(parts) >= 3:
        given, surname = parts[0], parts[-1]
    elif len(parts) == 2:
        given, surname = parts[0], parts[1]
    else:
        given, surname = full, ""
    b_min, _ = _event_year_bounds(indi, "BIRT")
    d_min, _ = _event_year_bounds(indi, "DEAT")
    years = f"{b_min or '?'}-{d_min or '?'}" if (b_min or d_min) else ""
    line1 = (f"{given} {surname}" if surname else given)[:max_chars]
    if len(given) + len(surname) + 1 > max_chars and surname:
        return (given[:max_chars], surname[:max_chars])
    return (line1, years[:max_chars])


def render_fan_chart_svg(
    doc: GedcomDocument,
    root_xref: str,
    *,
    generations: int = 5,
    overlay: str = "gaps",
    include_living: bool = False,
    reference_year: int | None = None,
) -> str:
    """Render a self-contained print-ready radial SVG ancestor fan chart.

    Overlays:
      - "gaps": solid emerald = proved, amber = single-source, crimson = weak, dashed slate = missing
      - "xdna": highlights Fibonacci X-DNA eligible ancestors (blocks M -> M)
      - "collapse": highlights pedigree-collapse duplicate ancestors in violet
    """
    import html
    import math

    root = _norm_xref(root_xref)
    if root not in doc.by_xref or doc.by_xref[root].tag != "INDI":
        raise ValueError(f"Root individual {root} not found in GEDCOM.")
    gens = max(2, min(generations, 6))
    pedges = _parent_edges(doc, biological_only=(overlay == "xdna"), primary_family_only=(overlay == "xdna"))
    indep = _source_independence_groups(doc)
    known_sources = {s.xref for s in doc.records_by_tag("SOUR") if s.xref}
    living_ids = (
        set()
        if include_living
        else {indi.xref for indi in doc.records_by_tag("INDI") if indi.xref and is_living(indi, reference_year, doc)}
    )

    # Map Ahnentafel number -> (xref, proof_grade_from_child, xdna_eligible)
    slots: dict[int, tuple[str, str, bool]] = {1: (root, "proved", True)}
    xref_counts: dict[str, int] = {root: 1}
    root_sex_node = doc.by_xref[root].find_first("SEX")
    root_sex = (root_sex_node.value if root_sex_node and root_sex_node.value else "U").upper()[:1]
    slot_sex: dict[int, str] = {1: root_sex}

    for ahn in range(1, 2 ** (gens - 1)):
        if ahn not in slots:
            continue
        cid, _grade, c_xdna = slots[ahn]
        c_node = doc.by_xref[cid]
        c_sex = slot_sex.get(ahn, "U")
        for pid, role, fam in pedges.get(cid, ()):
            child_ahn = ahn * 2 if role == "father" else ahn * 2 + 1
            if child_ahn in slots:
                continue
            grade, _ = _grade_parent_edge(c_node, fam, indep, known_sources)
            p_xdna = c_xdna and (role == "mother" or c_sex == "F")
            slots[child_ahn] = (pid, grade, p_xdna)
            xref_counts[pid] = xref_counts.get(pid, 0) + 1
            slot_sex[child_ahn] = "M" if role == "father" else "F"

    r_inner = 64.0
    ring_w = 78.0 if gens <= 5 else 66.0
    r_outer = r_inner + (gens - 1) * ring_w
    cx = 480.0
    cy = 68.0 + r_outer
    svg_h = int(cy + 74)
    root_label = "Living" if root in living_ids else _display_name(doc.by_xref[root])
    chart_title = f"Ancestor Fan Chart ({root_label} - overlay: {overlay})"
    legends = {
        "gaps": (
            "Legend (gaps): Solid Emerald = Proved (2+ independent sources) | "
            "Dashed Amber = Single-source | Dashed Red = Weak | Dashed Slate = Missing"
        ),
        "xdna": (
            "Legend (xdna): Solid Teal = Fibonacci X-DNA Eligible Ancestor | "
            "Dashed Slate = Ineligible (M -> M blocked) or Missing"
        ),
        "collapse": (
            "Legend (collapse): Solid Violet = Pedigree-Collapse Duplicate Ancestor | "
            "Solid Blue = Unique Ancestor | Dashed Slate = Missing"
        ),
    }
    legend_text = legends.get(overlay, legends["gaps"])
    svg_parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 {svg_h}" '
        'role="img" aria-labelledby="fan-title fan-desc" '
        'font-family="system-ui,-apple-system,sans-serif">',
        f'<title id="fan-title">{html.escape(chart_title)}</title>',
        f'<desc id="fan-desc">{html.escape(legend_text)}</desc>',
        f'<rect width="960" height="{svg_h}" fill="#0f172a"/>',
        f'<text x="480" y="36" text-anchor="middle" fill="#f8fafc" font-size="18" font-weight="600">'
        f"{html.escape(chart_title)}"
        "</text>",
    ]

    def _fill_and_stroke(ahn: int) -> tuple[str, str, str]:
        if ahn not in slots:
            return ("#1e293b", "#475569", "4,3")
        pid, grade, xdna_ok = slots[ahn]
        if overlay == "xdna":
            return ("#0d9488", "#99f6e4", "") if xdna_ok else ("#1e293b", "#475569", "3,3")
        if overlay == "collapse":
            return ("#7c3aed", "#ddd6fe", "") if xref_counts.get(pid, 0) > 1 else ("#1e3a5f", "#93c5fd", "")
        if grade == "proved":
            return ("#065f46", "#34d399", "")
        if grade == "single-source":
            return ("#92400e", "#fbbf24", "5,3")
        return ("#7f1d1d", "#f87171", "3,3")

    svg_parts.append(
        f'<path d="M {cx - r_inner:.1f} {cy:.1f} A {r_inner:.1f} {r_inner:.1f} 0 0 1 {cx + r_inner:.1f} {cy:.1f} Z" '
        f'fill="#1d4ed8" stroke="#bfdbfe" stroke-width="1.5"/>'
    )
    svg_parts.append(
        f'<text x="{cx:.1f}" y="{cy - 18:.1f}" text-anchor="middle" fill="#ffffff" font-size="10.5" font-weight="600">'
        f"{html.escape(root_label[:18])}</text>"
    )

    for g in range(1, gens):
        count = 2**g
        r0 = r_inner + (g - 1) * ring_w
        r1 = r0 + ring_w
        step = math.pi / count
        for idx in range(count):
            ahn = count + idx
            a0 = math.pi + idx * step
            a1 = a0 + step
            x0o, y0o = cx + r1 * math.cos(a0), cy + r1 * math.sin(a0)
            x1o, y1o = cx + r1 * math.cos(a1), cy + r1 * math.sin(a1)
            x1i, y1i = cx + r0 * math.cos(a1), cy + r0 * math.sin(a1)
            x0i, y0i = cx + r0 * math.cos(a0), cy + r0 * math.sin(a0)
            fill, stroke, dash = _fill_and_stroke(ahn)
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            d_path = (
                f"M {x0o:.1f} {y0o:.1f} A {r1:.1f} {r1:.1f} 0 0 1 {x1o:.1f} {y1o:.1f} "
                f"L {x1i:.1f} {y1i:.1f} A {r0:.1f} {r0:.1f} 0 0 0 {x0i:.1f} {y0i:.1f} Z"
            )
            svg_parts.append(f'<path d="{d_path}" fill="{fill}" stroke="{stroke}" stroke-width="1.2"{dash_attr}/>')
            if ahn in slots:
                pid = slots[ahn][0]
                mid_a = 0.5 * (a0 + a1)
                rm = 0.5 * (r0 + r1)
                tx, ty = cx + rm * math.cos(mid_a), cy + rm * math.sin(mid_a)
                if g >= 4:
                    deg = math.degrees(mid_a)
                    if 90.0 < deg % 360.0 < 270.0:
                        deg += 180.0
                    l1, l2 = _compact_fan_lines(doc.by_xref[pid], is_living_person=pid in living_ids, max_chars=12)
                    font_sz = 8.0 if g == 4 else 6.5
                else:
                    deg = math.degrees(mid_a) + 90.0
                    max_c = 18 if g <= 2 else 13
                    l1, l2 = _compact_fan_lines(doc.by_xref[pid], is_living_person=pid in living_ids, max_chars=max_c)
                    font_sz = 10.0 if g <= 2 else 8.5
                if l2:
                    svg_parts.append(
                        f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="middle" fill="#f8fafc" '
                        f'font-size="{font_sz}" transform="rotate({deg:.1f} {tx:.1f} {ty:.1f})">'
                        f'<tspan x="{tx:.1f}" dy="-0.3em">{html.escape(l1)}</tspan>'
                        f'<tspan x="{tx:.1f}" dy="1.15em" fill="#cbd5e1" font-size="{max(font_sz - 1.0, 6.0):.1f}">'
                        f"{html.escape(l2)}</tspan></text>"
                    )
                else:
                    svg_parts.append(
                        f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="middle" dominant-baseline="middle" '
                        f'fill="#f8fafc" font-size="{font_sz}" transform="rotate({deg:.1f} {tx:.1f} {ty:.1f})">'
                        f"{html.escape(l1)}</text>"
                    )

    svg_parts.append(
        f'<text x="480" y="{int(cy + 46)}" text-anchor="middle" fill="#94a3b8" font-size="11">'
        f"{html.escape(legend_text)}</text>"
    )
    svg_parts.append("</svg>\n")
    return "\n".join(svg_parts)


def audit_factoids(factoids: list[dict[str, Any]]) -> dict[str, Any]:
    """Audit a Factoid/Persona evidence layer for source independence, cycles, and conflicts.

    Implements the two-layer Factoid Prosopography (Pasin & Bradley 2015) + CRMinf / RiC-O
    dependency model:
      - Each factoid links a document-scoped persona & source locus to a person claim.
      - Circular derived_from chains are detected and flagged as errors.
      - user_tree / derivative copies inherit their root primary source (or get 0 weight if
        they trace only to unsourced user trees), preventing circular-citation echo chambers.
      - Competing non-deprecated values for the same (person_id, claim_type) are flagged as
        unresolved conflicts requiring a written GPS proof argument.
    """
    errors: list[str] = []
    warnings: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}
    for idx, f in enumerate(factoids):
        fid = str(f.get("factoid_id") or f"F{idx + 1}")
        if fid in by_id:
            errors.append(f"Duplicate factoid_id {fid!r}")
            continue
        by_id[fid] = f

    # Resolve ultimate independent root source for each factoid, catching derived_from cycles & dangling refs
    root_source: dict[str, str | None] = {}

    def _resolve_root(fid: str, visiting: set[str]) -> str | None:
        if fid in root_source:
            return root_source[fid]
        if fid in visiting:
            errors.append(f"Circular derived_from dependency cycle involving factoid {fid}")
            for cyc_id in visiting:
                root_source[cyc_id] = None
            return None
        f = by_id.get(fid)
        if f is None:
            return None
        kind = str(f.get("source_kind") or "primary").strip().lower()
        derived = f.get("derived_from")
        if derived:
            derived_id = str(derived)
            if derived_id not in by_id:
                warnings.append(f"Factoid {fid}: derived_from references unknown factoid_id {derived_id!r}")
                root_source[fid] = None
                return None
            visiting.add(fid)
            parent_root = _resolve_root(derived_id, visiting)
            visiting.remove(fid)
            root_source[fid] = parent_root
            return parent_root
        if kind == "user_tree":
            # Unsourced user tree carries zero independent corroboration weight
            root_source[fid] = None
            return None
        src = str(f.get("source_id") or fid).strip()
        root_source[fid] = src
        return src

    for fid in by_id:
        _resolve_root(fid, set())

    # Aggregate by (person_id, claim_type)
    claims: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for fid, f in by_id.items():
        pid = str(f.get("person_id") or f.get("persona_id") or "<unknown>")
        ctype = str(f.get("claim_type") or "unknown").strip().lower()
        cval = str(f.get("claim_value") or "").strip()
        status = str(f.get("belief_status") or "normal").strip().lower()
        if status not in ("preferred", "normal", "deprecated"):
            warnings.append(f"Factoid {fid}: unknown belief_status {status!r}; treating as 'normal'")
            status = "normal"
        bucket = claims.setdefault((pid, ctype), {}).setdefault(
            cval, {"factoid_ids": [], "independent_roots": set(), "statuses": set()}
        )
        bucket["factoid_ids"].append(fid)
        bucket["statuses"].add(status)
        rsrc = root_source.get(fid)
        if rsrc is not None and status != "deprecated":
            bucket["independent_roots"].add(rsrc)

    claim_summaries: list[dict[str, Any]] = []
    unresolved_conflicts: list[dict[str, Any]] = []
    for (pid, ctype), val_map in sorted(claims.items()):
        active_vals = [
            (val, info)
            for val, info in val_map.items()
            if "deprecated" not in info["statuses"] or len(info["statuses"]) > 1
        ]
        # Multiple active competing values without deprecating the rejected ones -> conflict
        if len(active_vals) > 1:
            preferred_vals = [v for v, info in active_vals if "preferred" in info["statuses"]]
            unresolved_conflicts.append(
                {
                    "person_id": pid,
                    "claim_type": ctype,
                    "competing_values": [v for v, _ in active_vals],
                    "preferred": preferred_vals,
                }
            )
            warnings.append(
                f"{pid} {ctype}: conflicting active claims ({', '.join(v for v, _ in active_vals)}); "
                "deprecate rejected claim(s) with a written proof argument"
            )
        for val, info in sorted(val_map.items()):
            n_indep = len(info["independent_roots"])
            if info["statuses"] == {"deprecated"}:
                grade = "deprecated"
            elif n_indep >= 2:
                grade = "proved"
            elif n_indep == 1:
                grade = "single-source"
            else:
                grade = "unverified-derivative"
            claim_summaries.append(
                {
                    "person_id": pid,
                    "claim_type": ctype,
                    "claim_value": val,
                    "factoid_count": len(info["factoid_ids"]),
                    "independent_primary_sources": sorted(info["independent_roots"]),
                    "independent_count": n_indep,
                    "grade": grade,
                }
            )

    return {
        "valid": len(errors) == 0,
        "factoid_count": len(by_id),
        "claims": claim_summaries,
        "unresolved_conflicts": unresolved_conflicts,
        "errors": errors,
        "warnings": warnings,
    }
