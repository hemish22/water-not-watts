"""Feasible-set estimator v2 (camera-ready revision, Nov 2026), answering the IIGW reviews.

Changes from info_value.py (kept unchanged for the submitted numbers):

R3-2  Per-class intervals. Each candidate heat-rejection class keeps its own (WUE, PUE) pair, so
      no facility is assigned the WUE of one class and the PUE of another. An operator's India
      portfolio is a mixture of facilities, so its source WUE is a mixture of per-class values,
      and F_j is the convex hull of the per-class intervals (their union when they overlap). A
      disclosed portfolio PUE (or WUE) is imposed as a constraint on the mixture. Each bound is
      then a small linear programme with an exact two-class solution (lp_pair).
R3-3  Operator-specific grid water intensity ("ewif_op": a state-level or PPA-specific EWIF) is
      added as a sixth attribute. Disclosing it fixes EWIF, which makes a renewable share redundant.
R3-3  Interactions. The information value is the Shapley value: each attribute's marginal
      reduction in U_j, averaged over all 6! = 720 disclosure orders, then averaged over operators.
      The shares therefore add up exactly to the joint reduction. One-at-a-time values are also
      printed, for comparison with the submitted paper.
      Disclosing per-facility architecture is evaluated as the expectation over the true class,
      uniform over the named classes (or all six if none are named).
R1-3/R3-4  Sensitivity:
      (a) EWIF keep-fraction for a renewable share f_e in {0.2, 0.4, 0.6} x PUE keep-fraction for
          a named class plus resolvable sites f_p in {0.25, 0.5, 0.75};
      (b) +-50 % rescaling of the class interval widths (as before);
      (c) 2000 random perturbations of every Table I interval endpoint by a factor in U(0.8, 1.2);
      (d) the hydro-included EWIF band.
R3-1  The "zero water for cooling" claim is formalised as c_eps: WUE_site <= eps and is tested on
      the site boundary (the claim's own) and on the source boundary.

Disclosed India PUE values are used as printed (CtrlS 1.466, Sify Infinit 1.7554). A counterfactual
PUE or WUE disclosure fixes the portfolio value at the midpoint of its feasible range.
"""
import itertools
import json
import os
import random

EWIF_FULL = (1.99, 3.77)          # CEA primary, hydro excluded
EWIF_HYDRO = (3.42, 5.20)         # hydro included

CLS0 = {
    "A1": ((1.40, 2.20), (1.34, 1.52)), "A2": ((1.80, 2.60), (1.26, 1.48)),
    "A3": ((0.00, 0.05), (1.52, 2.02)), "A4": ((0.40, 1.00), (1.38, 1.70)),
    "A5": ((0.00, 0.15), (1.20, 1.52)), "A6": ((0.00, 0.10), (1.14, 1.45)),
}
CLS = dict(CLS0)
CFG = dict(fe=0.40, fp=0.50, ewif=EWIF_FULL)

OPS = {
    "Adani (AdaniConneX)":   dict(arch=(),                 pue=None,   wue_bnd=False, zone=False, ppa=False),
    "Amazon (AWS)":          dict(arch=("A2",),            pue=None,   wue_bnd=False, zone=False, ppa=False),
    "Bharti Airtel (Nxtra)": dict(arch=("A1", "A3"),       pue=None,   wue_bnd=False, zone=True,  ppa=True),
    "CtrlS":                 dict(arch=("A1", "A3"),       pue=1.466,  wue_bnd=False, zone=True,  ppa=True),
    "Google":                dict(arch=(),                 pue=None,   wue_bnd=False, zone=False, ppa=False),
    "Microsoft":             dict(arch=("A2", "A5"),       pue=None,   wue_bnd=False, zone=False, ppa=False),
    "NTT DATA":              dict(arch=(),                 pue=None,   wue_bnd=False, zone=False, ppa=False),
    "Sify":                  dict(arch=("A1", "A3", "A4"), pue=1.7554, wue_bnd=False, zone=True,  ppa=True),
    "ST Telemedia GDC":      dict(arch=("A1", "A3"),       pue=None,   wue_bnd=False, zone=True,  ppa=True),
}
for d in OPS.values():
    d["ewif_op"] = False

ATTRS = ["arch", "wue_bnd", "pue", "ewif_op", "ppa", "zone"]
LABEL = {"arch": "Heat-rejection architecture, per facility",
         "wue_bnd": "WUE-site with stated boundary",
         "pue": "PUE (India portfolio or facility)",
         "ewif_op": "Operator-specific grid water intensity",
         "ppa": "Renewable share of supply",
         "zone": "Facility location / climate zone"}
MANDATED = {"arch": False, "wue_bnd": False, "pue": False, "ewif_op": False,
            "ppa": True, "zone": True}


def mid(iv):
    return 0.5 * (iv[0] + iv[1])


def central(iv, keep):
    m, h = mid(iv), 0.5 * keep * (iv[1] - iv[0])
    return (m - h, m + h)


def has(d, S, a):
    if a == "arch":
        return len(d["arch"]) == 1 or "arch" in S
    if a == "pue":
        return d["pue"] is not None or "pue" in S
    return bool(d[a]) or a in S


def lp_pair(cands, obj, cons, X, sense):
    """Optimise sum_c s_c*obj[c] over mixtures s (support <= 2 classes, exact for one constraint
    pair) subject to sum s_c*cons[c][0] <= X <= sum s_c*cons[c][1].  sense=+1 max, -1 min.
    Returns None if infeasible."""
    best = None
    K = list(cands)
    pairs = [(i, i) for i in K] + [(i, j) for a, i in enumerate(K) for j in K[a + 1:]]
    for i, j in pairs:
        # s_i = t, s_j = 1 - t;  lo(t) = t*(li - lj) + lj <= X ;  hi(t) = t*(hi_i - hi_j) + hj >= X
        tlo, thi = 0.0, 1.0
        for (ai, aj, ge) in ((cons[i][0], cons[j][0], False), (cons[i][1], cons[j][1], True)):
            k, b = ai - aj, aj                  # value = k t + b
            if abs(k) < 1e-12:
                ok = (b >= X - 1e-12) if ge else (b <= X + 1e-12)
                if not ok:
                    tlo, thi = 1.0, 0.0
                continue
            t0 = (X - b) / k
            if (k > 0) == ge:                   # need t >= t0
                tlo = max(tlo, t0)
            else:                               # need t <= t0
                thi = min(thi, t0)
        if tlo > thi + 1e-12:
            continue
        for t in (tlo, thi):
            v = t * obj[i] + (1 - t) * obj[j]
            if best is None or sense * v > sense * best:
                best = v
    return best


def portfolio_interval(d, S, K):
    """Feasible WUE_source for a portfolio mixing facilities of classes K."""
    e = CFG["ewif"]
    if has(d, S, "ewif_op"):
        e = (mid(e),) * 2
    elif has(d, S, "ppa"):
        e = central(e, CFG["fe"])
    W = {c: CLS[c][0] for c in K}
    P = {c: CLS[c][1] for c in K}
    pue_known = d["pue"] is not None or "pue" in S
    if not pue_known and has(d, S, "zone") and (d["arch"] or "arch" in S):
        P = {c: central(P[c], CFG["fp"]) for c in K}
    Pv = d["pue"]
    if Pv is not None:                          # keep a printed PUE inside the class hull, so that
        KK = candidates(d)                      # (hull of ALL stated classes, so a single class that
        Pv = min(max(Pv, min(CLS[c][1][0] for c in KK)), max(CLS[c][1][1] for c in KK))  # contradicts it stays infeasible)
    if Pv is None and "pue" in S:               # counterfactual: midpoint of the feasible range
        Pv = mid((min(P[c][0] for c in K), max(P[c][1] for c in K)))
    Wv = None
    if has(d, S, "wue_bnd"):
        if Pv is None:
            Wv = mid((min(W[c][0] for c in K), max(W[c][1] for c in K)))
        else:
            wl = lp_pair(K, {c: W[c][0] for c in K}, P, Pv, -1)
            wh = lp_pair(K, {c: W[c][1] for c in K}, P, Pv, +1)
            if wl is None:
                return None
            Wv = mid((wl, wh))
    if Pv is None and Wv is None:
        lo = min(W[c][0] + P[c][0] * e[0] for c in K)
        hi = max(W[c][1] + P[c][1] * e[1] for c in K)
    elif Wv is None:
        wl = lp_pair(K, {c: W[c][0] for c in K}, P, Pv, -1)
        wh = lp_pair(K, {c: W[c][1] for c in K}, P, Pv, +1)
        if wl is None:
            return None
        lo, hi = wl + Pv * e[0], wh + Pv * e[1]
    elif Pv is None:
        pl = lp_pair(K, {c: P[c][0] for c in K}, W, Wv, -1)
        ph = lp_pair(K, {c: P[c][1] for c in K}, W, Wv, +1)
        if pl is None:
            return None
        lo, hi = Wv + pl * e[0], Wv + ph * e[1]
    else:
        lo, hi = Wv + Pv * e[0], Wv + Pv * e[1]
    return lo, hi


def union(ivs):
    ivs = sorted(ivs)
    out = [list(ivs[0])]
    for lo, hi in ivs[1:]:
        if lo <= out[-1][1]:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return out


def U_of(iv):
    lo, hi = iv
    return ((hi - lo) / mid(iv) if hi > lo else 0.0), lo, hi


def candidates(d):
    return d["arch"] if d["arch"] else tuple(CLS)


def value(d, S):
    """U_j given extra disclosures S. Disclosing per-facility architecture is evaluated as the
    expectation over which candidate class the portfolio uses, among classes consistent with
    the rest of the disclosure."""
    K = candidates(d)
    if "arch" in S and len(K) > 1:
        us = [U_of(iv)[0] for c in K if (iv := portfolio_interval(d, S, (c,))) is not None]
        return sum(us) / len(us) if us else U_of(portfolio_interval(d, S - {"arch"}, K))[0]
    return U_of(portfolio_interval(d, S, K))[0]


def baseline():
    return {n: U_of(portfolio_interval(d, set(), candidates(d))) for n, d in OPS.items()}


def shapley(attrs=ATTRS):
    phi = {a: 0.0 for a in attrs}
    perms = list(itertools.permutations(attrs))
    for d in OPS.values():
        cache = {}

        def v(S):
            k = frozenset(S)
            if k not in cache:
                cache[k] = value(d, k)
            return cache[k]
        for order in perms:
            S = set()
            for a in order:
                before = v(S); S.add(a)
                phi[a] += (before - v(S)) / len(perms)
    return {a: x / len(OPS) for a, x in phi.items()}


def one_at_a_time(attrs=ATTRS):
    return {a: sum(value(d, set()) - value(d, {a}) for d in OPS.values()) / len(OPS) for a in attrs}


def joint(attrs=ATTRS):
    return sum(value(d, set()) - value(d, set(attrs)) for d in OPS.values()) / len(OPS)


def shares(iv):
    t = sum(iv.values())
    return {a: v / t for a, v in iv.items()}


def top2(sh):
    return frozenset(sorted(sh, key=lambda a: -sh[a])[:2])


def fmt(sh):
    return ", ".join(f"{a} {v:.1%}" for a, v in sorted(sh.items(), key=lambda x: -x[1]))


if __name__ == "__main__":
    base = baseline()
    print("BASELINE (per-class union)")
    for n, (u, lo, hi) in sorted(base.items(), key=lambda x: x[1][0]):
        print(f"  {n:<24}{lo:7.2f}{hi:7.2f}  U={u:.3f}")
    mean_u = sum(v[0] for v in base.values()) / len(base)
    print(f"  MEAN U = {mean_u:.3f}\n")

    sv = shapley(); oat = one_at_a_time(); J = joint()
    print(f"SHAPLEY (6 attrs), sum={sum(sv.values()):.3f}, joint={J:.3f}")
    for a, s in sorted(shares(sv).items(), key=lambda x: -x[1]):
        print(f"  {LABEL[a]:<42}{sv[a]:7.3f}{s:8.1%}  {'BRSR' if MANDATED[a] else 'not required'}")
    unm = sum(s for a, s in shares(sv).items() if not MANDATED[a])
    print(f"  not required by BRSR: {unm:.1%}")
    print(f"ONE-AT-A-TIME (6 attrs), sum={sum(oat.values()):.3f} vs joint {J:.3f}: {fmt(shares(oat))}")
    # EU comparison (§VI): Del. Reg. 2024/1364 fields mapped onto the model's attributes
    eu = ["wue_bnd", "pue", "zone", "ppa"]
    print(f"EU 2024/1364 set {eu}: joint reduction {joint(eu):.3f} = {joint(eu) / J:.1%} of all six")
    sv5 = shapley(ATTRS[:3] + ["ppa", "zone"])
    print(f"SHAPLEY (5 attrs, as submitted): {fmt(shares(sv5))}\n")

    ref_top = top2(shares(sv))
    print("SENSITIVITY (a): f_e x f_p")
    grid = {}
    for fe in (0.2, 0.4, 0.6):
        for fp in (0.25, 0.5, 0.75):
            CFG.update(fe=fe, fp=fp)
            sh = shares(shapley()); grid[f"{fe}/{fp}"] = {a: round(v, 4) for a, v in sh.items()}
            print(f"  fe={fe} fp={fp}: top2 same={top2(sh) == ref_top}  {fmt(sh)}")
    CFG.update(fe=0.4, fp=0.5)

    print("SENSITIVITY (b): +-50% width")
    for scale in (0.5, 1.5):
        CLS.clear()
        CLS.update({k: ((v[0][0], v[0][0] + scale * (v[0][1] - v[0][0])),
                        (v[1][0], v[1][0] + scale * (v[1][1] - v[1][0]))) for k, v in CLS0.items()})
        sh = shares(shapley())
        print(f"  scale {scale}: top2 same={top2(sh) == ref_top}  {fmt(sh)}")
    CLS.clear(); CLS.update(CLS0)

    print("SENSITIVITY (c): Table I endpoints x U(0.8,1.2), 2000 draws")
    rng = random.Random(537)
    same = 0; mus = []; shs = {a: [] for a in ATTRS}; unms = []
    N = 2000
    for _ in range(N):
        CLS.clear()
        for k, (w, p) in CLS0.items():
            w2 = sorted(max(0.0, x * rng.uniform(0.8, 1.2)) for x in w)
            p2 = sorted(max(1.0, x * rng.uniform(0.8, 1.2)) for x in p)
            CLS[k] = (tuple(w2), tuple(p2))
        b = baseline(); mus.append(sum(v[0] for v in b.values()) / len(b))
        sh = shares(shapley())
        same += top2(sh) == ref_top
        for a in ATTRS:
            shs[a].append(sh[a])
        unms.append(sum(s for a, s in sh.items() if not MANDATED[a]))
    CLS.clear(); CLS.update(CLS0)
    pct = lambda xs, q: sorted(xs)[int(q * (len(xs) - 1))]
    print(f"  top2 unchanged in {same}/{N} = {same / N:.1%}")
    print(f"  mean U 5-95%: {pct(mus, .05):.3f}-{pct(mus, .95):.3f}")
    for a in ATTRS:
        print(f"  {a:<8} share 5-95%: {pct(shs[a], .05):.1%}-{pct(shs[a], .95):.1%}")
    print(f"  not-required share 5-95%: {pct(unms, .05):.1%}-{pct(unms, .95):.1%}")

    print("SENSITIVITY (d): hydro-included EWIF band")
    CFG["ewif"] = EWIF_HYDRO
    bh = baseline(); sh = shares(shapley())
    print(f"  mean U={sum(v[0] for v in bh.values()) / len(bh):.3f}; top2 same={top2(sh) == ref_top}  {fmt(sh)}")
    CFG["ewif"] = EWIF_FULL

    # R3-1: the "zero water for cooling" claim, c_eps: WUE_site <= eps
    # eps lies above every dry class's site bound (A3, A5, A6 <= 0.15) and below the lower site bound
    # of every class that evaporates water on site, A4's adiabatic assist included (A4 >= 0.40).
    print("\nCLAIM c_eps: WUE_site <= eps, for eps in [0.15, 0.40)")
    for n, d in OPS.items():
        site = union([CLS[c][0] for c in candidates(d)])
        lo_src = portfolio_interval(d, set(), candidates(d))[0]
        sat = any(a <= 0.15 for a, _ in site); vio = any(b >= 0.40 for _, b in site)
        site_v = "undecidable" if sat and vio else ("true" if sat else "false")
        print(f"  {n:<24} site set {site} -> {site_v};  source min {lo_src:.2f} -> false for eps < {lo_src:.2f}")

    out = os.environ.get("OUT")
    if out:
        sh = shares(sv)
        json.dump({"ops": {n: dict(lo=round(lo, 2), hi=round(hi, 2), u=round(u, 3))
                           for n, (u, lo, hi) in base.items()},
                   "mean_u": round(mean_u, 3),
                   "iv": {a: dict(iv=round(sv[a], 3), share=round(100 * sh[a], 1),
                                  mandated=MANDATED[a], label=LABEL[a]) for a in ATTRS},
                   "sensitivity_fe_fp": grid,
                   "mc_top2_unchanged": round(same / N, 3)}, open(out, "w"), indent=1)
