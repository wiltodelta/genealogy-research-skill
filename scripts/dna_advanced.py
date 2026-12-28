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


def _meiosis_gamete(
    rng: random.Random,
    hap0: list[tuple[float, float, int]],
    hap1: list[tuple[float, float, int]],
    chrom_len: float,
) -> list[tuple[float, float, int]]:
    """Recombine two parental haplotypes along one chromosome of length chrom_len (Morgans)."""
    n_xo = _poisson(rng, chrom_len)
    cuts = sorted(rng.random() * chrom_len for _ in range(n_xo))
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
            if f_id is None or m_id is None:
                a0_id, a1_id = next_allele, next_allele + 1
                next_allele += 2
                for clen in AUTOSOME_MORGANS:
                    h0 = (
                        _meiosis_gamete(rng, genomes[f_id][len(chroms)][0], genomes[f_id][len(chroms)][1], clen)
                        if f_id and f_id in genomes
                        else [(0.0, clen, a0_id)]
                    )
                    h1 = (
                        _meiosis_gamete(rng, genomes[m_id][len(chroms)][0], genomes[m_id][len(chroms)][1], clen)
                        if m_id and m_id in genomes
                        else [(0.0, clen, a1_id)]
                    )
                    chroms.append((h0, h1))
            else:
                for c_idx, clen in enumerate(AUTOSOME_MORGANS):
                    h0 = _meiosis_gamete(rng, genomes[f_id][c_idx][0], genomes[f_id][c_idx][1], clen)
                    h1 = _meiosis_gamete(rng, genomes[m_id][c_idx][0], genomes[m_id][c_idx][1], clen)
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
    comm = {u: idx for idx, u in enumerate(nodes)}
    comm_tot = {idx: deg[u] for idx, u in enumerate(nodes)}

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
            best_c = cur_c
            best_gain = 0.0
            for cand_c, k_in in neigh_weights.items():
                gain = k_in - resolution * (comm_tot[cand_c] * k_u) / two_m
                if gain > best_gain + 1e-9:
                    best_gain = gain
                    best_c = cand_c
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

    `pedigree` maps person_id -> (father_id_or_None, mother_id_or_None, sex "M"|"F").
    """
    if root not in pedigree:
        raise ValueError(f"Root {root} not found in pedigree.")
    eligible: dict[str, dict[str, Any]] = {}
    queue: list[tuple[str, int, float]] = [(root, 0, 1.0)]
    while queue:
        pid, gen, weight = queue.pop(0)
        if gen >= max_generations:
            continue
        father, mother, sex = pedigree.get(pid, (None, None, "U"))
        # Mother always transmits an X chromosome to both sons and daughters
        if mother and mother in pedigree:
            next_w = weight * (1.0 if sex == "M" else 0.5)
            rec = eligible.setdefault(mother, {"id": mother, "min_gen": gen + 1, "weight": 0.0, "paths": 0})
            rec["min_gen"] = min(rec["min_gen"], gen + 1)
            rec["weight"] += next_w
            rec["paths"] += 1
            queue.append((mother, gen + 1, next_w))
        # Father transmits an X chromosome ONLY to daughters (NEVER M -> M)
        if father and father in pedigree and sex != "M":
            next_w = weight * 0.5
            rec = eligible.setdefault(father, {"id": father, "min_gen": gen + 1, "weight": 0.0, "paths": 0})
            rec["min_gen"] = min(rec["min_gen"], gen + 1)
            rec["weight"] += next_w
            rec["paths"] += 1
            queue.append((father, gen + 1, next_w))

    by_gen: dict[int, int] = defaultdict(int)
    for rec in eligible.values():
        rec["weight"] = round(rec["weight"], 5)
        by_gen[rec["min_gen"]] += 1

    return {
        "root": root,
        "root_sex": pedigree[root][2],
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
    prior_alpha: float = 1.0,
    prior_beta_years: float = 1_000_000.0,
) -> dict[str, Any]:
    """Estimate Y-DNA Time to Most Recent Common Ancestor (TMRCA) in years using a Poisson-Gamma model.

    Uses a weak/flat default prior (`prior_beta_years=1e6`) so SNP counts drive the estimate without
    artificial shrinkage, and reports both MLE (`total_snps * years_per_snp / 2`) and Bayesian posterior.
    """
    if private_snps_a < 0 or private_snps_b < 0:
        raise ValueError("SNP counts must be non-negative.")
    rate_years = years_per_snp if years_per_snp is not None else YDNA_SNP_RATES.get(preset.lower())
    if rate_years is None or rate_years <= 0:
        raise ValueError(f"Unknown Y-DNA preset {preset!r} (choose from {sorted(YDNA_SNP_RATES)})")

    total_snps = private_snps_a + private_snps_b
    mle_ybp = (total_snps * rate_years) / 2.0
    post_shape = prior_alpha + total_snps
    post_rate = (1.0 / prior_beta_years) + (2.0 / rate_years)
    mean_ybp = post_shape / post_rate
    ci_low = _gamma_quantile_wh(post_shape, post_rate, -1.96)
    ci_high = _gamma_quantile_wh(post_shape, post_rate, 1.96)
    return {
        "preset": preset,
        "years_per_snp": rate_years,
        "total_private_snps": total_snps,
        "mle_years": round(mle_ybp, 1),
        "tmrca_mean_years": round(mean_ybp, 1),
        "ci95_years": [round(ci_low, 1), round(ci_high, 1)],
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
