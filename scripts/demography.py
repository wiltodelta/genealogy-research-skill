#!/usr/bin/env python3
"""Peer-reviewed historical demography, age-heaping, and scalable pedigree DAG metrics.

Zero external runtime dependencies (Python stdlib only).

References:
- Fleury & Henry (1956), Des registres paroissiaux a l'histoire de la population (MF/MO/EF/EO).
- Wood (1994), Dynamics of Human Reproduction (non-twin inter-birth intervals).
- Eijkemans et al. (2014), Human Reproduction 29(6):1304-1312 (natural maternal age at last birth).
- Hajnal (1965, 1982), European Marriage Pattern (St. Petersburg-Trieste line).
- A'Hearn, Baten & Crayen (2009), JEH (Whipple's Index & ABCC); Myers' Blended Index.
- Woodfield et al. (2018), ER 2018 Tree Sweeper (crisp vs. fuzzy demographic constraints).
- Cazes & Cazes (1996), Population 51(1):117-140 (implex index I(g) & ancestral completeness).
- Colleau (2002) & Sargolzaei et al. (2005), GSE / JABG (O(n)-memory sparse inbreeding F).
"""

from __future__ import annotations

import heapq
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

if __package__:
    from . import julian_to_gregorian_date
else:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import julian_to_gregorian_date

_MONTH_MAP = {
    "JAN": 1,
    "FEB": 2,
    "MAR": 3,
    "APR": 4,
    "MAY": 5,
    "JUN": 6,
    "JUL": 7,
    "AUG": 8,
    "SEP": 9,
    "OCT": 10,
    "NOV": 11,
    "DEC": 12,
}
_EXACT_DATE_RE = re.compile(r"^\s*(?:@#D([A-Z]+)@\s+)?(\d{1,2})\s+([A-Z]{3})\s+(\d{3,4})\s*$")
NON_BIO_PEDI = frozenset({"ADOPTED", "ADOP", "FOSTER", "FOST", "SEALING", "STEP"})


def is_biological_famc(famc: Any) -> bool:
    """Return True unless a GEDCOM `FAMC` node declares a non-biological `PEDI`."""
    pedi_node = famc.find_first("PEDI")
    pedi = pedi_node.value.strip().upper() if pedi_node and pedi_node.value else "BIRTH"
    return pedi not in NON_BIO_PEDI


# Regional statutory surname-stabilization cutoffs (year, label, place keywords)
SURNAME_CUTOFFS: tuple[tuple[int, str, tuple[str, ...]], ...] = (
    (
        1787,
        "Habsburg/Galicia Jewish surnames (Joseph II Patent, 1787)",
        ("galicia", "galizien", "галиция", "lviv", "lemberg"),
    ),
    (
        1804,
        "Russian Empire Jewish surnames (1804 Polozhenie, enforced 1820s-1844)",
        ("pale", "бердичев", "витебск", "могилев", "минск", "гомель", "кишинев", "одесса"),
    ),
    (
        1861,
        "Russian Empire peasant surnames (Emancipation 1861-1897)",
        (
            "russia",
            "россия",
            "губерн",
            "уезд",
            "волост",
            "деревн",
            "село",
            "москов",
            "рязан",
            "тульск",
            "тверск",
            "калуж",
            "тамбов",
            "воронеж",
        ),
    ),
    (1875, "Japanese commoner surnames (Hissho Rei, 1875)", ("japan", "япония", "tokyo", "kyoto", "osaka", "edo")),
    (
        1909,
        "Korean commoner/nobi surnames (Minjeokbeop, 1909)",
        ("korea", "корея", "joseon", "seoul", "daegu", "busan"),
    ),
    (
        1934,
        "Turkish hereditary surnames (Soyadi Kanunu, 1934)",
        ("turkey", "ottoman", "турция", "осман", "istanbul", "constantinople", "anatolia", "trabzon", "trebizond"),
    ),
)

# Regions east of the Hajnal Line (St. Petersburg - Trieste): early/universal marriage
_EAST_HAJNAL_KEYWORDS = (
    "russia",
    "россия",
    "украин",
    "ukraine",
    "беларус",
    "belarus",
    "moldova",
    "молдов",
    "бессараб",
    "bessarab",
    "губерн",
    "уезд",
    "волост",
    "serbia",
    "серб",
    "bulgar",
    "болгар",
    "romania",
    "румын",
    "greece",
    "грец",
    "ottoman",
    "turkey",
    "турц",
    "georgia",
    "груз",
    "armenia",
    "армен",
    "kazakh",
    "казах",
    "siberia",
    "сибир",
)


def parse_exact_gedcom_date(raw: str | None) -> date | None:
    """Parse an exact (non-approximate) GEDCOM DD MON YYYY date into Gregorian datetime.date."""
    if not raw:
        return None
    m = _EXACT_DATE_RE.match(raw.strip().upper())
    if not m:
        return None
    cal, day, mon_s, yr = m.group(1) or "GREGORIAN", int(m.group(2)), m.group(3), int(m.group(4))
    mon = _MONTH_MAP.get(mon_s)
    if mon is None or yr < 1:
        return None
    if cal == "JULIAN":
        return julian_to_gregorian_date(yr, mon, day)
    if cal != "GREGORIAN":
        return None
    try:
        return date(yr, mon, day)
    except ValueError:
        return None


def compute_age_heaping_metrics(ages_or_years: list[int], *, is_ages: bool = True) -> dict[str, Any]:
    """Compute Whipple's Index, ABCC numeracy proxy, and Myers' Blended Index.

    For adult ages (is_ages=True), Whipple uses ages 23-62 inclusive.
    For birth years (is_ages=False), computes terminal-digit 0/5 heaping across all years.
    """
    whipple_sample = [a for a in ages_or_years if 23 <= a <= 62] if is_ages else list(ages_or_years)

    n_w = len(whipple_sample)
    whipple: float | None = None
    abcc: float | None = None
    if n_w >= 10:
        end_05 = sum(1 for v in whipple_sample if v % 10 in (0, 5))
        whipple = round(500.0 * end_05 / n_w, 1)
        raw_abcc = 100.0 * (1.0 - (whipple - 100.0) / 400.0)
        abcc = round(max(0.0, min(100.0, raw_abcc)), 1)

    # Myers' Blended Index across terminal digits 0-9 (ages 10-79 when is_ages=True, else all)
    myers_sample = [a for a in ages_or_years if 10 <= a <= 79] if is_ages else list(ages_or_years)
    myers: float | None = None
    if len(myers_sample) >= 20:
        if is_ages:
            # Standard Myers blended population over 10-79: weights 1..10 for 10..19, 10 for 20..69, 9..0 for 70..79
            blended = [0.0] * 10
            for v in myers_sample:
                d = v % 10
                if 10 <= v <= 19:
                    w = d + 1
                elif 20 <= v <= 69:
                    w = 10
                else:
                    w = 9 - d
                blended[d] += w
            total_b = sum(blended)
            if total_b > 0:
                myers = round(0.5 * sum(abs(100.0 * b / total_b - 10.0) for b in blended), 1)
        else:
            digit_counts = Counter(v % 10 for v in myers_sample)
            total_n = len(myers_sample)
            myers = round(0.5 * sum(abs(100.0 * digit_counts[d] / total_n - 10.0) for d in range(10)), 1)

    severity = "insufficient_data"
    recommended_tolerance_years = 2
    if whipple is not None:
        if whipple < 105:
            severity = "highly_accurate"
            recommended_tolerance_years = 1
        elif whipple < 110:
            severity = "fairly_accurate"
            recommended_tolerance_years = 2
        elif whipple < 125:
            severity = "approximate"
            recommended_tolerance_years = 3
        elif whipple < 175:
            severity = "rough"
            recommended_tolerance_years = 5
        else:
            severity = "very_rough"
            recommended_tolerance_years = 5

    return {
        "sample_size": n_w,
        "whipple_index": whipple,
        "abcc_index": abcc,
        "myers_blended_index": myers,
        "severity": severity,
        "recommended_birth_year_tolerance": recommended_tolerance_years,
    }


def _place_text(node: Any) -> str:
    parts: list[str] = []
    for tag in ("BIRT", "CHR", "DEAT", "BURI", "MARR", "RESI"):
        for ev in node.find_all(tag):
            p = ev.find_first("PLAC")
            if p and p.value:
                parts.append(p.value.lower())
    return " ".join(parts)


def audit_demography_and_biobounds(
    doc: Any,
    *,
    event_year_fn: Any,
    event_year_bounds_fn: Any,
    normalize_name_fn: Any,
) -> dict[str, Any]:
    """Run peer-reviewed demographic, biological-bound, age-heaping, and completeness checks."""
    crisp_errors: list[str] = []
    fuzzy_warnings: list[str] = []
    archival_warnings: list[str] = []

    individuals = doc.records_by_tag("INDI")
    families = doc.records_by_tag("FAM")

    # 1. Check >2 biological parents (multiple biological FAMCs)
    for indi in individuals:
        xref = indi.xref or "<indi>"
        bio_famcs = [famc.value for famc in indi.find_all("FAMC") if is_biological_famc(famc)]
        if len(set(bio_famcs)) > 1:
            crisp_errors.append(
                f"{xref}: multiple biological FAMC families ({', '.join(sorted(set(bio_famcs)))}); "
                "mark non-biological links with 2 PEDI ADOPTED/FOSTER/STEP"
            )

    # 2. Age-at-death & birth-year heaping, pre-1900 infant mortality, and sex ratio
    death_ages: list[int] = []
    birth_years: list[int] = []
    pre1900_births = 0
    pre1900_infant_deaths = 0
    pre1900_male = 0
    pre1900_female = 0
    cutoff_hits: dict[str, int] = Counter()

    for indi in individuals:
        by = event_year_fn(indi, "BIRT") or event_year_fn(indi, "CHR")
        dy = event_year_fn(indi, "DEAT") or event_year_fn(indi, "BURI")
        if by is not None:
            birth_years.append(by)
            if by < 1900:
                pre1900_births += 1
                sex_node = indi.find_first("SEX")
                sex = sex_node.value.strip().upper() if sex_node and sex_node.value else ""
                if sex == "M":
                    pre1900_male += 1
                elif sex == "F":
                    pre1900_female += 1
                if dy is not None and 0 <= dy - by <= 1:
                    pre1900_infant_deaths += 1

            place_blob = _place_text(indi)
            if place_blob:
                for cutoff_yr, label, keywords in SURNAME_CUTOFFS:
                    if by < cutoff_yr and any(kw in place_blob for kw in keywords):
                        cutoff_hits[label] += 1
                        break

        if by is not None and dy is not None and dy >= by:
            death_ages.append(dy - by)

    for label, cnt in sorted(cutoff_hits.items()):
        archival_warnings.append(
            f"Pre-surname-stabilization cohort ({cnt} individual(s) before {label}): "
            "link by household slot + patronymic + locality rather than surname alone"
        )

    # 3. Family-level Fleury-Henry classification, IBI, maternal bounds, Hajnal marriage age, homonymous siblings
    fam_classes: Counter[str] = Counter()
    for fam in families:
        fxref = fam.xref or "<fam>"
        husb_node = fam.find_first("HUSB")
        wife_node = fam.find_first("WIFE")
        husb = doc.by_xref.get(husb_node.value) if husb_node else None
        wife = doc.by_xref.get(wife_node.value) if wife_node else None

        marr_ev = fam.find_first("MARR")
        has_local_marr = marr_ev is not None and (
            marr_ev.find_first("DATE") is not None or marr_ev.find_first("PLAC") is not None
        )
        husb_death = event_year_fn(husb, "DEAT") if husb is not None else None
        wife_death = event_year_fn(wife, "DEAT") if wife is not None else None
        is_closed = (husb_death is not None) or (wife_death is not None)
        fclass = ("M" if has_local_marr else "E") + ("F" if is_closed else "O")
        fam_classes[fclass] += 1

        # Hoist parent bounds once per family instead of recomputing per child
        wb_min, wb_max = event_year_bounds_fn(wife, "BIRT") if wife is not None else (None, None)
        hd_ev = husb.find_first("DEAT") if husb is not None else None
        hd_date_node = hd_ev.find_first("DATE") if hd_ev is not None else None
        hd_date = parse_exact_gedcom_date(hd_date_node.value if hd_date_node is not None else None)

        # Hajnal-zone marriage age check (use conservative upper/lower bounds for uncertain dates)
        m_min, m_max = event_year_bounds_fn(fam, "MARR")
        if m_min is not None and m_min < 1920 and wife is not None:
            fam_places = _place_text(fam) + " " + _place_text(wife)
            east_hajnal = any(kw in fam_places for kw in _EAST_HAJNAL_KEYWORDS)
            if wb_min is not None and m_max is not None and 12 <= m_max - wb_min < 15:
                fuzzy_warnings.append(
                    f"{fxref}: WIFE {wife.xref} married young (age {m_max - wb_min}, {wb_min}->{m_max})"
                )
            elif wb_max is not None and m_min - wb_max > (35 if east_hajnal else 45):
                zone = "East-of-Hajnal" if east_hajnal else "West-of-Hajnal"
                fuzzy_warnings.append(
                    f"{fxref}: WIFE {wife.xref} late marriage for {zone} pre-1920 cohort "
                    f"(age {m_min - wb_max}); check for second marriage or missing generation"
                )

        # Collect children with exact dates and years for IBI & homonymous sibling checks
        # Exclude non-biological (ADOPTED/FOSTER/STEP/SEALING) children from biological IBI/posthumous checks
        child_records: list[tuple[date | None, int | None, int | None, str, str, bool]] = []
        for cref in fam.find_all("CHIL"):
            child = doc.by_xref.get(cref.value)
            if child is None or not child.xref:
                continue
            is_bio_child = all(is_biological_famc(cfamc) for cfamc in child.find_all("FAMC") if cfamc.value == fxref)
            b_ev = child.find_first("BIRT")
            b_date_node = b_ev.find_first("DATE") if b_ev else None
            exact_d = parse_exact_gedcom_date(b_date_node.value if b_date_node else None)
            by = event_year_fn(child, "BIRT") or event_year_fn(child, "CHR")
            dy = event_year_fn(child, "DEAT") or event_year_fn(child, "BURI")
            name_node = child.find_first("NAME")
            given_parts = normalize_name_fn(name_node.value)[0].split() if name_node and name_node.value else []
            given = given_parts[0] if given_parts else ""
            child_records.append((exact_d, by, dy, child.xref, given, is_bio_child))

            # Eijkemans (2014) maternal age fuzzy tail (13-14 or 49-55) — biological children only
            if is_bio_child and wife is not None and by is not None:
                if wb_min is not None and 13 <= by - wb_min < 15:
                    fuzzy_warnings.append(
                        f"{fxref}: mother {wife.xref} age {by - wb_min} (<15) at child {child.xref} birth"
                    )
                elif wb_max is not None and 48 < by - wb_max <= 55:
                    fuzzy_warnings.append(
                        f"{fxref}: mother {wife.xref} age {by - wb_max} (>48, near natural sterility) "
                        f"at child {child.xref} birth; verify not grandmother/second wife"
                    )

            # Exact posthumous father check (>290 days) — biological children only
            if (
                is_bio_child
                and husb is not None
                and exact_d is not None
                and hd_date is not None
                and (exact_d - hd_date).days > 290
            ):
                crisp_errors.append(
                    f"{fxref}: child {child.xref} born {(exact_d - hd_date).days} days (>290) "
                    f"after father {husb.xref} death ({hd_date.isoformat()})"
                )

        # Inter-Birth Interval (IBI) check on exact dates (biological children only)
        dated_children = sorted(
            [(d, x) for d, _, _, x, _, is_bio in child_records if d is not None and is_bio],
            key=lambda item: item[0],
        )
        for (d1, x1), (d2, x2) in zip(dated_children, dated_children[1:], strict=False):
            gap_days = (d2 - d1).days
            if 10 < gap_days < 240:
                crisp_errors.append(
                    f"{fxref}: non-twin inter-birth interval {gap_days} days (<240) between {x1} and {x2}"
                )
            elif 240 <= gap_days < 300:
                fuzzy_warnings.append(
                    f"{fxref}: short inter-birth interval {gap_days} days (240-299) between {x1} and {x2}; "
                    "verify birth vs. baptism date lag"
                )
            elif gap_days > 1825 and d1.year < 1920:
                fuzzy_warnings.append(
                    f"{fxref}: long inter-birth gap {gap_days // 30} months (>60m) between {x1} and {x2} "
                    "in pre-1920 family; probable unrecorded infant death or missing child"
                )

        # Homonymous sibling reuse without intervening death
        by_given: dict[str, list[tuple[int, int | None, str]]] = {}
        for _, by, dy, cxref, given, _ in child_records:
            if given and len(given) >= 2 and by is not None:
                by_given.setdefault(given, []).append((by, dy, cxref))
        for given, entries in by_given.items():
            if len(entries) < 2:
                continue
            entries.sort(key=lambda item: item[0])
            for (by1, dy1, x1), (by2, _, x2) in zip(entries, entries[1:], strict=False):
                if by2 > by1 and (dy1 is None or dy1 > by2):
                    fuzzy_warnings.append(
                        f"{fxref}: homonymous siblings {x1} ({by1}) and {x2} ({by2}) share given name '{given}' "
                        "without recorded death of elder before younger's birth"
                    )

    # 4. Completeness & ascertainment checks (infant mortality q0 & sex ratio)
    completeness_warnings: list[str] = []
    q0_pct: float | None = None
    if pre1900_births >= 20:
        q0_pct = round(100.0 * pre1900_infant_deaths / pre1900_births, 1)
        if q0_pct < 5.0:
            completeness_warnings.append(
                f"Pre-1900 infant mortality q0={q0_pct}% ({pre1900_infant_deaths}/{pre1900_births} births) is <5%: "
                "indicates systematic infant burial omission or survivorship-only ascertainment"
            )
    sex_ratio: float | None = None
    if pre1900_male + pre1900_female >= 30 and pre1900_female > 0:
        sex_ratio = round(pre1900_male / pre1900_female, 2)
        if not (0.85 <= sex_ratio <= 1.25):
            completeness_warnings.append(
                f"Pre-1900 sex ratio M/F={sex_ratio} ({pre1900_male}M/{pre1900_female}F) outside [0.85, 1.25]: "
                "indicates patrilineal female under-registration"
            )

    age_heaping = compute_age_heaping_metrics(death_ages, is_ages=True)
    birth_year_heaping = compute_age_heaping_metrics(birth_years, is_ages=False)
    if age_heaping["whipple_index"] is not None and age_heaping["whipple_index"] > 150:
        archival_warnings.append(
            f"High age-heaping detected (Whipple={age_heaping['whipple_index']}, "
            f"ABCC={age_heaping['abcc_index']}%): widen birth-year matching tolerance to +/-5 years"
        )

    return {
        "crisp_errors": crisp_errors,
        "fuzzy_warnings": fuzzy_warnings,
        "archival_warnings": archival_warnings,
        "completeness_warnings": completeness_warnings,
        "age_heaping": age_heaping,
        "birth_year_heaping": birth_year_heaping,
        "family_classes": {k: fam_classes.get(k, 0) for k in ("MF", "MO", "EF", "EO")},
        "completeness": {
            "pre1900_births": pre1900_births,
            "pre1900_infant_deaths": pre1900_infant_deaths,
            "pre1900_q0_pct": q0_pct,
            "pre1900_sex_ratio_mf": sex_ratio,
        },
    }


def compute_inbreeding_colleau(parents_map: dict[str, tuple[str | None, str | None]]) -> dict[str, float]:
    """Compute exact Wright's inbreeding coefficient F for every node in a DAG.

    Uses topological ordering with Meuwissen-Luo / Colleau sparse lower-triangular
    accumulation (O(n) memory, never materializing dense A). Raises ValueError on cycles.
    """
    nodes = sorted(set(parents_map) | {p for pair in parents_map.values() for p in pair if p})
    indeg: dict[str, int] = {n: 0 for n in nodes}
    children: dict[str, list[str]] = {n: [] for n in nodes}
    for n in nodes:
        fa, mo = parents_map.get(n, (None, None))
        for p in (fa, mo):
            if p is not None:
                indeg[n] += 1
                children[p].append(n)

    # Kahn topological sort (ancestors before descendants)
    queue = [n for n in nodes if indeg[n] == 0]
    order: list[str] = []
    idx = 0
    while idx < len(queue):
        cur = queue[idx]
        idx += 1
        order.append(cur)
        for ch in children[cur]:
            indeg[ch] -= 1
            if indeg[ch] == 0:
                queue.append(ch)
    if len(order) != len(nodes):
        raise ValueError("Ancestor cycle detected in pedigree DAG")

    rank = {n: i for i, n in enumerate(order)}
    f_val: dict[str, float] = {}
    d_val: dict[str, float] = {}

    for n in order:
        fa, mo = parents_map.get(n, (None, None))
        if fa is None or mo is None:
            f_val[n] = 0.0
            d_val[n] = 1.0 - 0.25 * (
                (1.0 + f_val[fa] if fa is not None else 0.0) + (1.0 + f_val[mo] if mo is not None else 0.0)
            )
            continue

        # Sparse row accumulation of L[n, :] over active ancestor set (Meuwissen-Luo 1992)
        l_row: dict[str, float] = {n: 1.0}
        active: list[tuple[int, str]] = [(-rank[n], n)]
        in_heap: set[str] = {n}
        processed: set[str] = set()
        a_nn = 0.0
        while active:
            _, j = heapq.heappop(active)
            if j in processed:
                continue
            processed.add(j)
            lj = l_row[j]
            if j != n:
                a_nn += lj * lj * d_val[j]
            j_fa, j_mo = parents_map.get(j, (None, None))
            for p in (j_fa, j_mo):
                if p is not None:
                    l_row[p] = l_row.get(p, 0.0) + 0.5 * lj
                    if p not in in_heap:
                        in_heap.add(p)
                        heapq.heappush(active, (-rank[p], p))

        # A_nn = 1 + F_n = d_n + sum_{j<n} L[n,j]^2 * d_j
        # Since d_n = 1 - 0.25*(A_fa + A_mo) = 0.5 - 0.25*(F_fa + F_mo),
        # F_n = A_nn - 1 = (d_n + sum) - 1
        d_n = 1.0 - 0.25 * ((1.0 + f_val[fa]) + (1.0 + f_val[mo]))
        d_val[n] = d_n
        f_val[n] = max(0.0, round(d_n + a_nn - 1.0, 10))

    return f_val


def compute_implex_by_generation(
    parents_map: dict[str, tuple[str | None, str | None]],
    root_xref: str,
    *,
    max_generations: int = 10,
) -> list[dict[str, Any]]:
    """Compute Cazes & Cazes (1996) implex index I(g) and ancestral completeness per generation."""
    rows: list[dict[str, Any]] = []
    # Track slot counts per ancestor at each generation (supports pedigree collapse)
    current_gen: dict[str, int] = {root_xref: 1}
    for g in range(1, max_generations + 1):
        next_gen: dict[str, int] = {}
        for pid, mult in current_gen.items():
            fa, mo = parents_map.get(pid, (None, None))
            if fa is not None:
                next_gen[fa] = next_gen.get(fa, 0) + mult
            if mo is not None:
                next_gen[mo] = next_gen.get(mo, 0) + mult
        if not next_gen:
            break
        theoretical_max = 1 << g
        known_slots = sum(next_gen.values())
        distinct_ancestors = len(next_gen)
        completeness = round(known_slots / theoretical_max, 4)
        # Implex among known slots: (known_slots - distinct) / known_slots
        known_implex = round((known_slots - distinct_ancestors) / known_slots, 4) if known_slots > 0 else 0.0
        rows.append(
            {
                "generation": g,
                "theoretical_slots": theoretical_max,
                "known_slots": known_slots,
                "distinct_ancestors": distinct_ancestors,
                "completeness": completeness,
                "implex": known_implex,
            }
        )
        current_gen = next_gen
    return rows
