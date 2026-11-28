"""Break-even grid water intensity with intervals and capacity weighting (R3-5).

EWIF* = dWUE_site / dPUE for the A3 (dry) over A1 (evaporative) substitution.
dWUE_site uses the Table I site intervals, A1 1.40-2.20 and A3 0.00-0.05, which do not depend
on the zone: dWUE ranges over [1.35, 2.20], with a point value of 1.80.
dPUE uses the Table I zone point values (A3 - A1). Varying it by +-25 % is a further check.
Capacity weighting: warm-humid (Mumbai, Chennai) holds ~73 % of Indian capacity (CBRE 2025). The
remaining 27 % is split between composite and temperate in an unknown ratio, so we bound over it.
"""
DW = (1.35, 1.80, 2.20)                       # lo, point, hi
DP = {"warm-humid": 0.45, "composite": 0.33, "temperate": 0.22}
BAND = (1.99, 3.77); CENTRAL = 2.30
SCEN_EX = {"S1": (1.99, 2.02), "S2": (2.28, 2.31), "S3": (2.65, 2.68), "S4": (3.74, 3.77)}
SCEN_IN = {"S1": (3.42, 3.45), "S2": (3.72, 3.74), "S3": (4.08, 4.11), "S4": (5.17, 5.20)}
SCEN = SCEN_EX


def verdict(lo, hi):
    """Dry is better when EWIF < EWIF*. '?' = scenario band overlaps the EWIF* interval.
    Returns hydro-excluded | hydro-included verdicts."""
    res = []
    for scen in (SCEN_EX, SCEN_IN):
        out = []
        for s, (a, b) in scen.items():
            out.append(f"{s}:{'dry' if b < lo else ('evap' if a > hi else '?')}")
        res.append(" ".join(out))
    return "excl[" + res[0] + "]  incl[" + res[1] + "]"


print(f"{'zone':<26}{'dPUE':>6}{'EWIF* point':>12}{'EWIF* interval':>18}   scenario verdicts")
for z, dp in DP.items():
    lo, pt, hi = DW[0] / dp, DW[1] / dp, DW[2] / dp
    print(f"{z:<26}{dp:6.2f}{pt:12.2f}{lo:9.2f}-{hi:6.2f}   {verdict(lo, hi)}")
    lo2, hi2 = DW[0] / (1.25 * dp), DW[2] / (0.75 * dp)
    print(f"{'   dPUE +-25%':<26}{'':6}{'':12}{lo2:9.2f}-{hi2:6.2f}   {verdict(lo2, hi2)}")

# capacity-weighted: dPUE_cap = 0.73*0.45 + 0.27*(x*0.33 + (1-x)*0.22), x in [0, 1]
for x, lab in ((1.0, "rest all composite"), (0.0, "rest all temperate")):
    dp = 0.73 * DP["warm-humid"] + 0.27 * (x * DP["composite"] + (1 - x) * DP["temperate"])
    lo, pt, hi = DW[0] / dp, DW[1] / dp, DW[2] / dp
    print(f"{'India cap-wtd (' + lab + ')':<40} dPUE={dp:.3f}  EWIF* {pt:.2f} [{lo:.2f}-{hi:.2f}]  {verdict(lo, hi)}")

print("\nReversal threshold dPUE >= dWUE/EWIF:")
for e in (CENTRAL, BAND[1]):
    print(f"  EWIF {e}: dPUE >= {DW[0] / e:.3f}-{DW[2] / e:.3f} (point {DW[1] / e:.3f})")
