#!/usr/bin/env python3
"""Next-generation genetic genealogy math engines (stdlib Python 3.11+ only).

Implements:
1. BanyanDNA-lite: 22-autosome recombination simulator + sqrt(f) Cholesky MVN hypothesis scorer.
2. Louvain + Leiden-refined ICW clustering with resolution parameter gamma (endogamy-aware).
3. Fibonacci X-DNA ancestor filter (blocks M -> M transmissions).
4. Y-DNA Poisson-Gamma TMRCA estimator with 95% credible interval (YFull & Big Y-700 presets).
5. Viterbi Visual Phasing for 3+ siblings across chromosome windows.

Zero external dependencies (Python 3.11+ stdlib only).
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from typing import Any

# Sex-averaged autosomal chromosome genetic lengths in Morgans (Rutgers/Kong map, ~35.15 M total)
AUTOSOME_MORGANS: tuple[float, ...] = (
    2.86,
    2.69,
    2.23,
    2.14,
    2.04,
    1.92,
    1.87,
    1.68,
    1.66,
    1.81,
    1.58,
    1.75,
    1.26,
    1.20,
    1.42,
    1.34,
    1.29,
    1.18,
    1.08,
    1.08,
    0.62,
    0.74,
)
TOTAL_AUTOSOMAL_CM = sum(AUTOSOME_MORGANS) * 100.0  # ~3515 cM


# --- 1. BanyanDNA-lite: 22-autosome simulator + sqrt(f) Cholesky MVN ---


def _poisson(rng: random.Random, lam: float) -> int:
    """Knuth Poisson sampler."""
    limit = math.exp(-lam)
    k = 0
    prod = 1.0
    while prod > limit:
        k += 1
        prod *= rng.random()
    return k - 1


# Bhérer et al. (2017) sex-specific autosomal recombination ratio (~1.60x female / male)
MALE_MAP_SCALE = 0.77
FEMALE_MAP_SCALE = 1.23
# Housworth-Stahl / Gamma renewal crossover interference shape parameter (Caballero et al. 2019)
DEFAULT_INTERFERENCE_NU = 2.63

# Helgason et al. (2015, Nature Genetics) Y-MSY point mutation rates (mutations / bp / year)
YDNA_RATE_NON_PAL_PPPY = 8.71e-10
YDNA_RATE_PAL_PPPY = 7.37e-10
# Cross-study calibration uncertainty band (Karmin 2015: 0.74e-9 .. Helgason 2015: 0.871e-9)
YDNA_RATE_LOW_PPPY = 7.40e-10
YDNA_RATE_HIGH_PPPY = 8.71e-10

# ERSA 2.0 (Li et al. 2014) / Browning & Browning (2020) excess-IBD genomic pile-up windows (GRCh37 Mb)
EXCESS_IBD_PILEUP_WINDOWS: tuple[tuple[str, float, float, str], ...] = (
    ("2", 134.0, 138.0, "LCT/MCM6 selection sweep"),
    ("6", 25.0, 35.0, "HLA / MHC complex"),
    ("8", 7.0, 13.0, "8p23.1 polymorphic inversion"),
    ("15", 20.0, 29.0, "15q11-q13 low-recombination/Prader-Willi"),
    ("17", 41.0, 45.5, "17q21.31 inversion"),
)

# Stratified historical NPE / EPP priors per meiosis (Larmuseau et al. 2013, 2019; Kaplanis et al. 2018)
NPE_PRIORS_PER_MEIOSIS: dict[str, float] = {
    "rural_baseline": 0.0091,
    "general_historical": 0.016,
    "urban_19c_low_ses": 0.059,
    "mtdna": 0.003,
}


def _meiosis_gamete(
    rng: random.Random,
    hap0: list[tuple[float, float, int]],
    hap1: list[tuple[float, float, int]],
    chrom_len: float,
    *,
    sex: str = "avg",
    use_interference: bool = True,
    interference_nu: float = DEFAULT_INTERFERENCE_NU,
) -> list[tuple[float, float, int]]:
    """Recombine two parental haplotypes along one chromosome of length chrom_len (Morgans).

    Supports Bhérer et al. (2017) sex-specific map scaling (1.6x F/M) and Caballero et al. (2019)
    gamma-renewal crossover interference (reduces close-relative IBD SD by ~10.4% vs Poisson).
    """
    scale = FEMALE_MAP_SCALE if sex == "F" else (MALE_MAP_SCALE if sex == "M" else 1.0)
    eff_len = chrom_len * scale
    if use_interference and interference_nu > 1.0:
        # Stationary gamma-renewal crossover process along [0, eff_len] (size-biased first interval Gamma(nu+1, nu))
        cuts: list[float] = []
        pos = rng.random() * rng.gammavariate(interference_nu + 1.0, 1.0 / interference_nu)
        while pos < eff_len:
            cuts.append(pos / scale)
            pos += rng.gammavariate(interference_nu, 1.0 / interference_nu)
    else:
        n_xo = _poisson(rng, eff_len)
        cuts = sorted((rng.random() * eff_len) / scale for _ in range(n_xo))
    boundaries = [0.0, *cuts, chrom_len]
    src_idx = rng.randint(0, 1)
    haps = (hap0, hap1)
    out: list[tuple[float, float, int]] = []
    for seg_start, seg_end in zip(boundaries[:-1], boundaries[1:], strict=False):
        if seg_end <= seg_start:
            continue
        for a, b, founder_allele in haps[src_idx]:
            ov_a = max(a, seg_start)
            ov_b = min(b, seg_end)
            if ov_b > ov_a:
                if out and out[-1][2] == founder_allele and abs(out[-1][1] - ov_a) < 1e-12:
                    out[-1] = (out[-1][0], ov_b, founder_allele)
                else:
                    out.append((ov_a, ov_b, founder_allele))
        src_idx ^= 1
    return out


def _shared_cm_between_diploids(
    dip_a: list[tuple[list[tuple[float, float, int]], list[tuple[float, float, int]]]],
    dip_b: list[tuple[list[tuple[float, float, int]], list[tuple[float, float, int]]]],
) -> float:
    """Compute total IBD shared cM (IBD1 + IBD2 weighted as standard DNA testing companies report)."""
    total_morgans = 0.0
    for (a0, a1), (b0, b1) in zip(dip_a, dip_b, strict=False):
        # Collect unique coordinates across all 4 haplotypes on this chromosome
        pts = sorted({p for h in (a0, a1, b0, b1) for seg in h for p in (seg[0], seg[1])})
        if len(pts) < 2:
            continue

        def allele_at(hap: list[tuple[float, float, int]], mid: float) -> int:
            for s, e, al in hap:
                if s <= mid <= e:
                    return al
            return -1

        for s, e in zip(pts[:-1], pts[1:], strict=False):
            if e <= s:
                continue
            mid = 0.5 * (s + e)
            la0, la1 = allele_at(a0, mid), allele_at(a1, mid)
            lb0, lb1 = allele_at(b0, mid), allele_at(b1, mid)
            # Standard half-identical region (HIR / IBD >= 1) matching used by Ancestry/23andMe/GEDmatch
            if la0 in (lb0, lb1) or la1 in (lb0, lb1):
                total_morgans += e - s
    return total_morgans * 100.0


def simulate_pedigree_cm(
    pedigree: dict[str, tuple[str | None, str | None]],
    target: str,
    relatives: list[str],
    *,
    trials: int = 80,
    seed: int = 42,
) -> list[list[float]]:
    """Simulate shared cM vectors [cm(target, r) for r in relatives] across `trials` Monte Carlo draws.

    `pedigree` maps person_id -> (father_id_or_None, mother_id_or_None) in any order (topologically sorted internally).
    """
    rng = random.Random(seed)
    # Auto-register implicit founders referenced in parent tuples so siblings sharing an unkeyed parent stay related
    full_ped: dict[str, tuple[str | None, str | None]] = dict(pedigree)
    for f_id, m_id in list(full_ped.values()):
        if f_id and f_id not in full_ped:
            full_ped[f_id] = (None, None)
        if m_id and m_id not in full_ped:
            full_ped[m_id] = (None, None)
    if target not in full_ped:
        raise ValueError(f"Target {target!r} not found in pedigree.")
    for r in relatives:
        if r not in full_ped:
            raise ValueError(f"Relative {r!r} not found in pedigree.")

    # Topological sort (parents before children) with explicit cycle rejection
    order: list[str] = []
    state: dict[str, int] = {}  # 1 = visiting, 2 = visited

    def visit(pid: str) -> None:
        st = state.get(pid, 0)
        if st == 2:
            return
        if st == 1:
            raise ValueError(f"Cycle detected in pedigree at {pid!r}")
        state[pid] = 1
        f_id, m_id = full_ped[pid]
        if f_id:
            visit(f_id)
        if m_id:
            visit(m_id)
        state[pid] = 2
        order.append(pid)

    for pid in full_ped:
        visit(pid)

    samples: list[list[float]] = []
    for _ in range(trials):
        genomes: dict[str, list[tuple[list[tuple[float, float, int]], list[tuple[float, float, int]]]]] = {}
        next_allele = 1
        for pid in order:
            f_id, m_id = full_ped[pid]
            chroms: list[tuple[list[tuple[float, float, int]], list[tuple[float, float, int]]]] = []
            a0_id, a1_id = next_allele, next_allele + 1
            if f_id is None or m_id is None:
                next_allele += 2
            for c_idx, clen in enumerate(AUTOSOME_MORGANS):
                h0 = (
                    _meiosis_gamete(rng, genomes[f_id][c_idx][0], genomes[f_id][c_idx][1], clen, sex="M")
                    if f_id and f_id in genomes
                    else [(0.0, clen, a0_id)]
                )
                h1 = (
                    _meiosis_gamete(rng, genomes[m_id][c_idx][0], genomes[m_id][c_idx][1], clen, sex="F")
                    if m_id and m_id in genomes
                    else [(0.0, clen, a1_id)]
                )
                chroms.append((h0, h1))
            genomes[pid] = chroms
        samples.append([_shared_cm_between_diploids(genomes[target], genomes[r]) for r in relatives])
    return samples


def _cholesky(mat: list[list[float]]) -> list[list[float]]:
    """Lower-triangular Cholesky decomposition L such that L L^T = mat."""
    n = len(mat)
    L = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            s = sum(L[i][k] * L[j][k] for k in range(j))
            if i == j:
                val = mat[i][i] - s
                L[i][j] = math.sqrt(max(val, 1e-6))
            else:
                L[i][j] = (mat[i][j] - s) / L[j][j]
    return L


def _mvn_log_likelihood_sqrt(obs_cm: list[float], sim_samples: list[list[float]]) -> float:
    """Evaluate multivariate normal log-likelihood on sqrt(cM / TOTAL) transformed vectors."""
    d = len(obs_cm)
    n = len(sim_samples)
    if d == 0 or n < 2:
        return 0.0
    t_obs = [math.sqrt(max(x, 0.0) / TOTAL_AUTOSOMAL_CM) for x in obs_cm]
    t_sim = [[math.sqrt(max(x, 0.0) / TOTAL_AUTOSOMAL_CM) for x in row] for row in sim_samples]
    means = [sum(row[j] for row in t_sim) / n for j in range(d)]
    # Regularized sample covariance matrix (ridge = 1e-4 for numerical stability)
    cov = [[0.0] * d for _ in range(d)]
    for row in t_sim:
        for i in range(d):
            di = row[i] - means[i]
            for j in range(i, d):
                cov[i][j] += di * (row[j] - means[j])
    for i in range(d):
        for j in range(i, d):
            v = cov[i][j] / max(n - 1, 1)
            if i == j:
                v += 1e-4
            cov[i][j] = v
            cov[j][i] = v

    L = _cholesky(cov)
    diff = [t_obs[i] - means[i] for i in range(d)]
    # Solve L * y = diff by forward substitution
    y = [0.0] * d
    for i in range(d):
        y[i] = (diff[i] - sum(L[i][k] * y[k] for k in range(i))) / L[i][i]
    quad = sum(v * v for v in y)
    log_det = 2.0 * sum(math.log(L[i][i]) for i in range(d))
    return -0.5 * (d * math.log(2.0 * math.pi) + log_det + quad)


def banyan_score_hypotheses(
    hypotheses: dict[str, dict[str, tuple[str | None, str | None]]],
    target: str,
    observed_cm: dict[str, float],
    *,
    trials: int = 80,
    seed: int = 42,
) -> dict[str, Any]:
    """Rank competing pedigree hypotheses using BanyanDNA-lite 22-chr simulation + sqrt(f) Cholesky MVN."""
    if trials < 1:
        raise ValueError(f"trials must be >= 1 (got {trials})")
    relatives = sorted(observed_cm.keys())
    obs_vec = [float(observed_cm[r]) for r in relatives]
    raw_results: list[dict[str, Any]] = []
    for name, ped in hypotheses.items():
        sims = simulate_pedigree_cm(ped, target, relatives, trials=trials, seed=seed)
        ll = _mvn_log_likelihood_sqrt(obs_vec, sims)
        sim_means = {r: round(sum(row[i] for row in sims) / len(sims), 1) for i, r in enumerate(relatives)}
        raw_results.append({"hypothesis": name, "log_likelihood": round(ll, 3), "simulated_mean_cm": sim_means})
    raw_results.sort(key=lambda r: r["log_likelihood"], reverse=True)
    max_ll = raw_results[0]["log_likelihood"] if raw_results else 0.0
    exps = [math.exp(max(r["log_likelihood"] - max_ll, -500.0)) for r in raw_results]
    norm = sum(exps) or 1.0
    for r, ex in zip(raw_results, exps, strict=False):
        r["posterior_probability"] = round(ex / norm, 4)
        # Bayes factor of best hypothesis vs this candidate (>= 1.0; < 3.0 triggers Human Review Card)
        bf_best_vs_cand = math.exp(min(max_ll - r["log_likelihood"], 500.0))
        r["bf_best_vs_candidate"] = round(bf_best_vs_cand, 4)
        r["log10_bf_vs_best"] = round((r["log_likelihood"] - max_ll) / math.log(10.0), 3)
    return {"target": target, "observed_cm": observed_cm, "trials": trials, "ranked": raw_results}


# --- 2. Louvain + Connected-Component Refined ICW Clustering ---


def leiden_cluster_icw(
    edges: list[tuple[str, str, float]],
    *,
    resolution: float = 1.0,
    min_cm: float = 20.0,
    max_cm: float = 400.0,
    proband: str | None = None,
    exclude_kits: set[str] | None = None,
    min_icw_cm: float = 20.0,
    max_passes: int = 12,
) -> dict[str, Any]:
    """Community detection on In-Common-With (ICW) match graphs with modularity resolution gamma.

    When `proband` is supplied, excludes the proband hub from the graph, selects candidate matches
    sharing [min_cm, max_cm] with the proband, and keeps ALL mutual cousin edges >= min_icw_cm
    (never dropping close-relative links > max_cm between matches).
    """
    excluded = set(exclude_kits or set())
    if proband:
        excluded.add(proband)
        eligible: set[str] = set()
        for u, v, w in edges:
            if u == proband and v not in excluded and min_cm <= w <= max_cm:
                eligible.add(v)
            elif v == proband and u not in excluded and min_cm <= w <= max_cm:
                eligible.add(u)
    else:
        eligible = set()

    adj: dict[str, dict[str, float]] = defaultdict(dict)
    for u, v, w in edges:
        if u == v or u in excluded or v in excluded:
            continue
        if proband:
            if u not in eligible or v not in eligible or w < min_icw_cm:
                continue
        elif w < min_cm or w > max_cm:
            continue
        adj[u][v] = max(adj[u].get(v, 0.0), w)
        adj[v][u] = max(adj[v].get(u, 0.0), w)

    nodes = sorted(adj.keys())
    if not nodes:
        return {
            "algorithm": "louvain_cc_refinement",
            "resolution": resolution,
            "modularity": 0.0,
            "cluster_count": 0,
            "clusters": [],
        }

    deg = {u: sum(adj[u].values()) for u in nodes}
    two_m = sum(deg.values())
    if two_m <= 0.0:
        return {
            "algorithm": "louvain_cc_refinement",
            "resolution": resolution,
            "modularity": 0.0,
            "cluster_count": len(nodes),
            "clusters": [{"cluster_id": i + 1, "size": 1, "members": [u]} for i, u in enumerate(nodes)],
        }
    comm = {u: idx for idx, u in enumerate(nodes)}
    comm_tot = {idx: deg[u] for idx, u in enumerate(nodes)}
    next_comm_id = len(nodes)

    # Phase 1: Louvain local moving with resolution gamma
    for _ in range(max_passes):
        moved = False
        for u in nodes:
            cur_c = comm[u]
            k_u = deg[u]
            comm_tot[cur_c] -= k_u
            neigh_weights: dict[int, float] = defaultdict(float)
            for v, w in adj[u].items():
                neigh_weights[comm[v]] += w
            gain_cur = neigh_weights.get(cur_c, 0.0) - resolution * (comm_tot[cur_c] * k_u) / two_m
            best_c = cur_c
            best_gain = gain_cur
            for cand_c, k_in in neigh_weights.items():
                gain = k_in - resolution * (comm_tot[cand_c] * k_u) / two_m
                if gain > best_gain + 1e-9:
                    best_gain = gain
                    best_c = cand_c
            # Allow splitting into a fresh singleton community (gain = 0.0) when current community has negative gain
            if comm_tot[cur_c] > 0.0 and best_gain + 1e-9 < 0.0:
                best_c = next_comm_id
                next_comm_id += 1
                best_gain = 0.0
            comm[u] = best_c
            comm_tot[best_c] = comm_tot.get(best_c, 0.0) + k_u
            if best_c != cur_c:
                moved = True
        if not moved:
            break

    # Phase 2: Leiden connectivity refinement — split any disconnected community into connected components
    by_comm: dict[int, list[str]] = defaultdict(list)
    for u, c in comm.items():
        by_comm[c].append(u)

    refined: list[list[str]] = []
    for members in by_comm.values():
        member_set = set(members)
        seen: set[str] = set()
        for start in sorted(members):
            if start in seen:
                continue
            comp: list[str] = []
            stack = [start]
            seen.add(start)
            while stack:
                cur = stack.pop()
                comp.append(cur)
                for nxt in adj[cur]:
                    if nxt in member_set and nxt not in seen:
                        seen.add(nxt)
                        stack.append(nxt)
            refined.append(sorted(comp))

    refined.sort(key=lambda c: (-len(c), c[0]))
    # Compute exact Newman-Girvan weighted modularity Q = sum_c [ L_c / m - gamma * (K_c / 2m)^2 ]
    q_val = 0.0
    for comp in refined:
        cset = set(comp)
        two_lc = sum(w for u in comp for v, w in adj[u].items() if v in cset)
        kc = sum(deg[u] for u in comp)
        q_val += (two_lc / two_m) - resolution * ((kc / two_m) ** 2)

    return {
        "algorithm": "louvain_cc_refinement",
        "resolution": resolution,
        "modularity": round(q_val, 4),
        "cluster_count": len(refined),
        "clusters": [{"cluster_id": i + 1, "size": len(c), "members": c} for i, c in enumerate(refined)],
    }


# --- 3. Fibonacci X-DNA Ancestor Filter ---


def xdna_eligible_ancestors(
    pedigree: dict[str, tuple[str | None, str | None, str]],
    root: str,
    *,
    max_generations: int = 8,
) -> dict[str, Any]:
    """Identify ancestors who can transmit X-DNA to `root` (blocking all M -> M edges).

    `pedigree` maps person_id -> (father_id_or_None, mother_id_or_None, sex "M"|"F"|"U").
    Requires explicit female sex (`"F"`) to traverse a paternal X-DNA edge, matching `render_fan_chart_svg`.
    """
    if root not in pedigree:
        raise ValueError(f"Root {root} not found in pedigree.")
    eligible: dict[str, dict[str, Any]] = {}
    path_seen: set[str] = {root}

    def _visit(pid: str, gen: int, weight: float) -> None:
        if gen >= max_generations:
            return
        father, mother, raw_sex = pedigree.get(pid, (None, None, "U"))
        sex = str(raw_sex or "U").strip().upper()[:1]
        # Mother always transmits an X chromosome to both sons and daughters
        if mother and mother in pedigree:
            if mother in path_seen:
                raise ValueError(f"Pedigree cycle detected involving {mother!r}")
            next_w = weight * (1.0 if sex == "M" else 0.5)
            rec = eligible.setdefault(mother, {"id": mother, "min_gen": gen + 1, "weight": 0.0, "paths": 0})
            rec["min_gen"] = min(rec["min_gen"], gen + 1)
            rec["weight"] += next_w
            rec["paths"] += 1
            path_seen.add(mother)
            try:
                _visit(mother, gen + 1, next_w)
            finally:
                path_seen.discard(mother)
        # Father transmits an X chromosome ONLY to confirmed daughters (blocks M -> M and unknown sex)
        if father and father in pedigree and sex == "F":
            if father in path_seen:
                raise ValueError(f"Pedigree cycle detected involving {father!r}")
            next_w = weight * 0.5
            rec = eligible.setdefault(father, {"id": father, "min_gen": gen + 1, "weight": 0.0, "paths": 0})
            rec["min_gen"] = min(rec["min_gen"], gen + 1)
            rec["weight"] += next_w
            rec["paths"] += 1
            path_seen.add(father)
            try:
                _visit(father, gen + 1, next_w)
            finally:
                path_seen.discard(father)

    _visit(root, 0, 1.0)

    by_gen: dict[int, int] = defaultdict(int)
    for rec in eligible.values():
        rec["weight"] = round(rec["weight"], 5)
        by_gen[rec["min_gen"]] += 1

    return {
        "root": root,
        "root_sex": str(pedigree[root][2] or "U").strip().upper()[:1],
        "eligible_count": len(eligible),
        "count_by_generation": dict(sorted(by_gen.items())),
        "ancestors": sorted(eligible.values(), key=lambda r: (r["min_gen"], -r["weight"], r["id"])),
    }


# --- 4. Y-DNA Poisson-Gamma TMRCA with 95% Credible Interval ---

YDNA_SNP_RATES: dict[str, float] = {
    "yfull": 144.4,
    "bigy700": 83.3,
}


def _gamma_quantile_wh(shape: float, rate: float, z: float) -> float:
    """Wilson-Hilferty cube-root approximation for Gamma(shape, rate) quantile at standard normal z."""
    if shape <= 0.0:
        return 0.0
    term = 1.0 - 1.0 / (9.0 * shape) + z * math.sqrt(1.0 / (9.0 * shape))
    return max(0.0, (shape / rate) * (max(term, 0.0) ** 3))


def ydna_tmrca(
    private_snps_a: int,
    private_snps_b: int,
    *,
    preset: str = "bigy700",
    years_per_snp: float | None = None,
    callable_bp: int | None = None,
    palindromic_bp: int = 0,
    prior_alpha: float = 1.0,
    prior_beta_years: float = 1_000_000.0,
) -> dict[str, Any]:
    """Estimate Y-DNA Time to Most Recent Common Ancestor (TMRCA) in years using a Poisson-Gamma model.

    Supports callable X-degenerate MSY length normalization (Helgason et al. 2015: 8.71e-10 PPPY
    non-palindromic, 7.37e-10 PPPY palindromic) and propagates cross-study rate uncertainty
    (Karmin 2015 0.74e-9 .. Helgason 2015 0.871e-9) into rate-adjusted 95% intervals.
    """
    if private_snps_a < 0 or private_snps_b < 0:
        raise ValueError("SNP counts must be non-negative.")
    if callable_bp is not None:
        if callable_bp <= 0 or palindromic_bp < 0 or palindromic_bp > callable_bp:
            raise ValueError("callable_bp must be > 0 and 0 <= palindromic_bp <= callable_bp.")
        non_pal = callable_bp - palindromic_bp
        eff_rate_per_year = non_pal * YDNA_RATE_NON_PAL_PPPY + palindromic_bp * YDNA_RATE_PAL_PPPY
        rate_years = 1.0 / eff_rate_per_year
        effective_preset = "callable-msy-helgason2015"
    else:
        rate_years = years_per_snp if years_per_snp is not None else YDNA_SNP_RATES.get(preset.lower())
        effective_preset = preset
    if rate_years is None or rate_years <= 0:
        raise ValueError(f"Unknown Y-DNA preset {preset!r} (choose from {sorted(YDNA_SNP_RATES)})")

    total_snps = private_snps_a + private_snps_b
    mle_ybp = (total_snps * rate_years) / 2.0
    post_shape = prior_alpha + total_snps
    post_rate = (1.0 / prior_beta_years) + (2.0 / rate_years)
    mean_ybp = post_shape / post_rate
    ci_low = _gamma_quantile_wh(post_shape, post_rate, -1.96)
    ci_high = _gamma_quantile_wh(post_shape, post_rate, 1.96)

    rate_scale_high = YDNA_RATE_HIGH_PPPY / YDNA_RATE_LOW_PPPY
    return {
        "preset": effective_preset,
        "callable_bp": callable_bp,
        "palindromic_bp": palindromic_bp if callable_bp is not None else None,
        "years_per_snp": round(rate_years, 2),
        "total_private_snps": total_snps,
        "mle_years": round(mle_ybp, 1),
        "tmrca_mean_years": round(mean_ybp, 1),
        "ci95_years": [round(ci_low, 1), round(ci_high, 1)],
        "ci95_rate_adjusted_years": [
            round(ci_low / math.sqrt(rate_scale_high), 1),
            round(ci_high * math.sqrt(rate_scale_high), 1),
        ],
    }


# --- 5. Exact 16-State Factored Meiosis Viterbi Visual Phasing for 3 Siblings ---


def visual_phase_siblings(
    windows: list[dict[str, Any]],
    *,
    recomb_prob: float | None = None,
    emit_error: float = 0.05,
) -> dict[str, Any]:
    """Infer grandparental recombination breakpoints for 3 siblings (A, B, C) via 16-state Viterbi HMM.

    Hidden state (u_p, v_p, u_m, v_m) in {0,1}^4 encodes whether sibling B (u) and sibling C (v) match
    sibling A on parental side 1 (p) and parental side 2 (m). Covers all 10 observable IBD triples
    (ab, ac, bc) with exact sibling-symmetric Haldane transitions (single crossover in A flips both u and v).
    """
    if not windows:
        return {"breakpoints_cm": [], "blocks": []}

    # 16 hidden states: (up, vp, um, vm) -> observable (ab, ac, bc)
    states: list[tuple[int, int, int, int]] = [
        (up, vp, um, vm) for up in (0, 1) for vp in (0, 1) for um in (0, 1) for vm in (0, 1)
    ]

    def _obs_for(st: tuple[int, int, int, int]) -> tuple[int, int, int]:
        up, vp, um, vm = st
        ab = (1 - up) + (1 - um)
        ac = (1 - vp) + (1 - vm)
        bc = int(up == vp) + int(um == vm)
        return (ab, ac, bc)

    state_obs = [_obs_for(st) for st in states]
    n_s = len(states)

    def _side_trans(u1: int, v1: int, u2: int, v2: int, r: float) -> float:
        # Exact 3-meiosis transition for 1 parental chromosome (A, B, C symmetric):
        # stay: 0 or 3 crossovers = (1-r)^3 + r^3; any of the 3 distinct transitions: 1 or 2 crossovers = r*(1-r)
        if (u1, v1) == (u2, v2):
            return max((1.0 - r) ** 3 + r**3, 1e-12)
        return max(r * (1.0 - r), 1e-12)

    def emit_log(state_idx: int, obs: tuple[int, int, int]) -> float:
        exp = state_obs[state_idx]
        mismatches = sum(1 for a, b in zip(exp, obs, strict=False) if a != b)
        p = ((1.0 - emit_error) ** (3 - mismatches)) * ((emit_error / 2.0) ** mismatches)
        return math.log(max(p, 1e-12))

    dp: list[list[float]] = []
    back: list[list[int]] = []
    obs0 = (int(windows[0]["ab"]), int(windows[0]["ac"]), int(windows[0]["bc"]))
    dp.append([emit_log(s, obs0) for s in range(n_s)])
    back.append([-1] * n_s)

    for idx_w in range(1, len(windows)):
        w = windows[idx_w]
        obs = (int(w["ab"]), int(w["ac"]), int(w["bc"]))
        if recomb_prob is not None:
            r = min(max(recomb_prob, 1e-6), 0.49)
        else:
            delta_cm = max(float(w["pos_cm"]) - float(windows[idx_w - 1]["pos_cm"]), 0.1)
            r = min(max(0.5 * (1.0 - math.exp(-2.0 * delta_cm / 100.0)), 1e-4), 0.49)
        cur_dp: list[float] = []
        cur_bk: list[int] = []
        for s in range(n_s):
            up2, vp2, um2, vm2 = states[s]
            best_prev = 0
            best_val = -1e18
            for p in range(n_s):
                up1, vp1, um1, vm1 = states[p]
                trans_p = _side_trans(up1, vp1, up2, vp2, r) * _side_trans(um1, vm1, um2, vm2, r)
                val = dp[-1][p] + math.log(trans_p)
                if val > best_val:
                    best_val = val
                    best_prev = p
            cur_dp.append(best_val + emit_log(s, obs))
            cur_bk.append(best_prev)
        dp.append(cur_dp)
        back.append(cur_bk)

    best_last = max(range(n_s), key=lambda s: dp[-1][s])
    path = [0] * len(windows)
    path[-1] = best_last
    for t in range(len(windows) - 1, 0, -1):
        path[t - 1] = back[t][path[t]]

    # Group contiguous runs sharing the same observable IBD triple
    blocks: list[dict[str, Any]] = []
    breakpoints: list[float] = []
    start_idx = 0
    for idx in range(1, len(path) + 1):
        if idx == len(path) or state_obs[path[idx]] != state_obs[path[start_idx]]:
            ibd = state_obs[path[start_idx]]
            blocks.append(
                {
                    "start_cm": float(windows[start_idx]["pos_cm"]),
                    "end_cm": float(windows[idx - 1]["pos_cm"]),
                    "ibd_triple": list(ibd),
                    "state": f"IBD_{ibd[0]}_{ibd[1]}_{ibd[2]}",
                    "windows": idx - start_idx,
                }
            )
            if idx < len(path):
                mid_cm = round(0.5 * (float(windows[idx - 1]["pos_cm"]) + float(windows[idx]["pos_cm"])), 2)
                breakpoints.append(mid_cm)
            start_idx = idx

    return {"breakpoints_cm": breakpoints, "blocks": blocks}


# --- 6. CREST / Bonsai 2nd-Degree Classifier, ERSA 2.0 Pile-Up Filter, DRUID Ancestor IBD, hapROH, NPE Priors ---


def classify_2nd_degree_crest(
    total_cm: float,
    num_segments: int,
    *,
    age_diff: float | None = None,
) -> dict[str, Any]:
    """Discriminate equicentimorgan 2nd-degree classes (~1750 cM) via segment count + age prior.

    Grounded in Caballero et al. (2019, PLOS Genetics: MHS ~51.9 vs PHS ~37.1 segs),
    Qiao et al. (2021, AJHG CREST), and Jewett et al. (2021, AJHG Bonsai age priors).
    """
    if total_cm <= 0 or num_segments <= 0:
        raise ValueError("total_cm and num_segments must be positive.")
    models: dict[str, tuple[float, float, float, float]] = {
        "grandparent_grandchild": (31.0, 5.5, 54.0, 9.0),
        "paternal_half_sibling": (37.1, 4.5, 7.0, 6.0),
        "maternal_half_sibling": (51.9, 5.2, 6.0, 5.0),
        "avuncular": (48.0, 6.5, 25.0, 9.0),
    }
    log_scores: dict[str, float] = {}
    for name, (m_seg, s_seg, m_age, s_age) in models.items():
        ll = -0.5 * ((num_segments - m_seg) / s_seg) ** 2 - math.log(s_seg)
        if age_diff is not None:
            ad = abs(float(age_diff))
            if name == "grandparent_grandchild" and ad < 28.0:
                ll -= 12.0
            else:
                ll += -0.5 * ((ad - m_age) / s_age) ** 2 - math.log(s_age)
        log_scores[name] = ll
    max_ll = max(log_scores.values())
    exps = {k: math.exp(v - max_ll) for k, v in log_scores.items()}
    z = sum(exps.values())
    ranked = sorted(
        [
            {"relationship": k, "posterior": round(exps[k] / z, 4), "log_likelihood": round(log_scores[k], 3)}
            for k in models
        ],
        key=lambda x: x["posterior"],
        reverse=True,
    )
    return {
        "total_cm": total_cm,
        "num_segments": num_segments,
        "age_diff": age_diff,
        "best_class": ranked[0]["relationship"],
        "best_posterior": ranked[0]["posterior"],
        "ranked": ranked,
    }


def normalize_chrom_id(raw: Any) -> str:
    """Normalize chromosome identifiers (`chr7`, `07`, `23`->`X`, `24`/`25`->`Y`, `26`/`M`->`MT`)."""
    s = str(raw or "").strip().upper()
    if s.startswith("CHR"):
        s = s[3:]
    if s.isdigit():
        num = int(s)
        if num == 23:
            return "X"
        if num in {24, 25}:
            return "Y"
        if num == 26:
            return "MT"
        return str(num)
    if s in {"M", "MT", "MTDNA"}:
        return "MT"
    return s


def filter_ibd_segments(
    segments: list[dict[str, Any]],
    *,
    min_cm: float = 7.0,
    min_snps_per_cm: float = 220.0,
    mask_pileups: bool = True,
    endogamy_bg_cm: float = 0.0,
) -> dict[str, Any]:
    """Apply Durand (2014), ancIBD (2024), and ERSA 2.0 (2014) quality gates & pile-up masking."""
    kept: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for seg in segments:
        cm = float(seg.get("cm") or 0.0)
        snps = seg.get("snps")
        chrom = normalize_chrom_id(seg.get("chr") or seg.get("chrom"))
        start_mb = float(seg["start_bp"]) / 1e6 if seg.get("start_bp") is not None else None
        end_mb = float(seg["end_bp"]) / 1e6 if seg.get("end_bp") is not None else None

        reasons: list[str] = []
        if cm < min_cm:
            reasons.append(f"length<{min_cm}cM")
        if snps is not None and cm > 0 and (float(snps) / cm) < min_snps_per_cm:
            reasons.append(f"density<{min_snps_per_cm}snp/cM")
        if mask_pileups and chrom and start_mb is not None and end_mb is not None:
            for p_chr, p_s, p_e, p_lbl in EXCESS_IBD_PILEUP_WINDOWS:
                if chrom == p_chr and min(end_mb, p_e) - max(start_mb, p_s) > 0:
                    reasons.append(f"pileup:{p_lbl}")
                    break
        if reasons:
            rejected.append({**seg, "reject_reasons": reasons})
        else:
            kept.append(seg)

    raw_total = round(sum(float(s.get("cm") or 0.0) for s in kept), 2)
    adjusted_total = round(max(0.0, raw_total - max(0.0, endogamy_bg_cm)), 2)
    return {
        "kept_count": len(kept),
        "rejected_count": len(rejected),
        "filtered_total_cm": raw_total,
        "endogamy_adjusted_cm": adjusted_total,
        "kept": kept,
        "rejected": rejected,
    }


def aggregate_ancestor_ibd_druid(descendant_segments: list[dict[str, Any]]) -> dict[str, Any]:
    """Reconstruct ungenotyped ancestor IBD profile via DRUID-style interval union across descendants."""
    by_chr: dict[str, list[tuple[float, float, float, str]]] = {}
    chr_unit: dict[str, str] = {}
    for seg in descendant_segments:
        chrom = normalize_chrom_id(seg.get("chr") or seg.get("chrom") or "1")
        has_bp = seg.get("start_bp") is not None and seg.get("end_bp") is not None
        has_cm = seg.get("start_cm") is not None and seg.get("end_cm") is not None
        if has_bp:
            unit = "bp"
            s = float(seg["start_bp"])
            e = float(seg["end_bp"])
            if seg.get("cm") is None:
                raise ValueError(f"BP-coordinate segment on chr {chrom} is missing required 'cm' field")
            cm = float(seg["cm"])
        elif has_cm:
            unit = "cm"
            s = float(seg["start_cm"])
            e = float(seg["end_cm"])
            cm = float(seg["cm"]) if seg.get("cm") is not None else max(0.0, e - s)
        else:
            continue
        if chrom in chr_unit and chr_unit[chrom] != unit:
            raise ValueError(f"Mixed coordinate units ({chr_unit[chrom]} vs {unit}) on chromosome {chrom}")
        chr_unit[chrom] = unit
        kit = str(seg.get("kit") or "desc")
        if e > s and cm >= 0.0:
            by_chr.setdefault(chrom, []).append((s, e, cm, kit))

    merged_segs: list[dict[str, Any]] = []
    total_cm = 0.0
    for chrom, ivs in sorted(by_chr.items()):
        ivs.sort()
        cur_s, cur_e, cur_cm, cur_kits = ivs[0][0], ivs[0][1], ivs[0][2], {ivs[0][3]}
        for s, e, cm, kit in ivs[1:]:
            if s <= cur_e:
                if e > cur_e:
                    added_frac = (e - cur_e) / max(e - s, 1e-9)
                    cur_cm += cm * added_frac
                    cur_e = e
                cur_kits.add(kit)
            else:
                merged_segs.append(
                    {"chr": chrom, "start": cur_s, "end": cur_e, "cm": round(cur_cm, 2), "kits": sorted(cur_kits)}
                )
                total_cm += cur_cm
                cur_s, cur_e, cur_cm, cur_kits = s, e, cm, {kit}
        merged_segs.append(
            {"chr": chrom, "start": cur_s, "end": cur_e, "cm": round(cur_cm, 2), "kits": sorted(cur_kits)}
        )
        total_cm += cur_cm

    return {
        "reconstructed_segment_count": len(merged_segs),
        "reconstructed_total_cm": round(total_cm, 2),
        "segments": merged_segs,
    }


def audit_roh_consanguinity(roh_segments_cm: list[float]) -> dict[str, Any]:
    """Separate close consanguinity from historical endogamy using hapROH thresholds (Ringbauer et al. 2021)."""
    short_med = [x for x in roh_segments_cm if 4.0 <= x <= 20.0]
    long_gt20 = [x for x in roh_segments_cm if x > 20.0]
    sroh_4_20 = round(sum(short_med), 2)
    sroh_gt20 = round(sum(long_gt20), 2)
    close_kin_flag = sroh_gt20 > 50.0
    if close_kin_flag:
        classification = "recent_close_consanguinity"
        note = "sROH(>20 cM) > 50 cM indicates offspring of first-cousin or closer union (Ringbauer et al. 2021)."
    elif sroh_4_20 > 50.0:
        classification = "historical_endogamy_small_ne"
        note = "Elevated 4-20 cM ROH without >50 cM long blocks indicates small historical Ne / endogamous deme."
    else:
        classification = "outbred_baseline"
        note = "No strong signal of recent close-kin union or severe population bottleneck."
    return {
        "sroh_4_20_cm": sroh_4_20,
        "sroh_gt20_cm": sroh_gt20,
        "long_block_count": len(long_gt20),
        "close_consanguinity_flag": close_kin_flag,
        "classification": classification,
        "note": note,
    }


def npe_divergence_probability(
    meioses: int,
    *,
    lineage: str = "ydna",
    stratum: str = "rural_baseline",
) -> dict[str, Any]:
    """Compute P(at least one NPE break) = 1 - (1 - p)^M using Larmuseau (2019) & Kaplanis (2018) priors."""
    if meioses < 0:
        raise ValueError("meioses must be non-negative.")
    key = "mtdna" if lineage.lower() == "mtdna" else stratum.lower()
    p = NPE_PRIORS_PER_MEIOSIS.get(key)
    if p is None:
        raise ValueError(f"Unknown NPE stratum {key!r} (choose from {sorted(NPE_PRIORS_PER_MEIOSIS)})")
    prob_break = 1.0 - (1.0 - p) ** meioses
    note = (
        "mtDNA mismatch has ~0.3%/meiosis baseline: check germline heteroplasmy (Romanov np 16169) "
        "and audit documentary/adoption links before rejecting."
        if key == "mtdna"
        else f"Expected Y-DNA break probability over {meioses} patrilineal meioses under {key} (p={p}/meiosis)."
    )
    return {
        "lineage": lineage.lower(),
        "stratum": key,
        "meioses": meioses,
        "per_meiosis_prior": p,
        "divergence_probability": round(prob_break, 4),
        "note": note,
    }
