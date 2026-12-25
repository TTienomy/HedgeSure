"""HedgeSure v0.9 add-on: fixed-grid robustness / guardrail ablation.

Copy this file alongside risk_suite.py in HedgeSure-v0.9. No new dependencies.
All stages reuse the 2020–25 exploratory sample; no independent validation.
Daily low is an ex-post adverse mark, not actual execution.
"""
import argparse
import csv
import itertools
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from hedgesure.data import ROOT
from hedgesure.decision import DEFAULT_LOCATIONS
from hedgesure.depeg import load_daily_price
from hedgesure.settlement import prepare, replay, terms, margin_schedule
from risk_suite import SCENARIOS, metrics_summary, capacity_summary
from run import write_csv


@dataclass(frozen=True, order=True)
class Case:
    policy: str
    line: int
    lag: int = 3
    fee: float = 10.
    buffer: float = 250.
    floor: float = 100.
    use_prior_low: bool = True

    def metadata(self):
        return dict(id=self.policy, credit_limit_gbp=self.line,
                    bank_receipt_lag=self.lag, stablecoin_fee_bps=self.fee,
                    risk_buffer_gbp=self.buffer, risk_floor_bps=self.floor,
                    use_prior_low_forecast=self.use_prior_low)


class CloseMeanForecastOnly:
    """Ablate the extra prior-low forecast component WITHOUT altering marks,
    calendar, eligibility, realized close/low or prior-close forecast."""
    def __init__(self, price):
        self.price = price

    def __getattr__(self, name):
        return getattr(self.price, name)

    def stress_prior(self, d, fee_bps, lookback=30):
        return 0.


def design(stage="all", quick=False):
    stages = defaultdict(set)
    def add(stage_name, case):
        stages[case].add(stage_name)

    if stage in ("all", "capacity"):
        # 125 GBP interval, extends lower bound below previously tested £3,750.
        lines = (3750, 4000, 5250) if quick else range(3000, 6001, 125)
        for line, policy in itertools.product(lines, ("S0", "S4", "S5")):
            add("capacity", Case(policy, line))
    if stage in ("all", "guardrails"):
        # Full 2x2x2 component ablation plus one-at-a-time sensitivities.
        variants = set(itertools.product((0., 250.), (0., 100.), (False, True)))
        variants.update(((125., 100., True), (500., 100., True),
                         (250., 50., True), (250., 200., True)))
        if quick:
            variants = {(0., 0., False), (250., 100., True), (500., 100., True)}
        for line in ((3750,) if quick else (3750, 4000, 5000)):
            add("guardrails", Case("S4", line))
            for buffer, floor, low in variants:
                add("guardrails", Case("S5", line, buffer=buffer, floor=floor,
                                       use_prior_low=low))
    if stage in ("all", "terms"):
        # One-factor perturbations, not a joint worst-case distribution.
        variations = ((3, 10.), (1, 10.), (5, 10.), (3, 5.), (3, 25.))
        if quick:
            variations = ((3, 10.), (5, 10.))
        for (lag, fee), line, policy in itertools.product(
                variations, (3750, 5250), ("S0", "S4", "S5")):
            add("terms", Case(policy, line, lag=lag, fee=fee))
    return dict(stages)


def run_case(case, prepared, margins, prices):
    cfg = terms(dict(credit_limit_gbp=case.line, bank_receipt_lag=case.lag,
                     stablecoin_fee_bps=case.fee))
    rows = []
    for scenario in SCENARIOS:
        price = prices[scenario]
        if case.policy == "S5" and not case.use_prior_low:
            price = CloseMeanForecastOnly(price)
        m, _, _, _ = replay(
            prepared, cfg, case.policy, margins, False, sponsor_policy="bounded",
            price=price, sponsor_cap_gbp=0., sponsor_tenor_days=7,
            sponsor_commitment_rate=.01, risk_buffer_gbp=case.buffer,
            risk_floor_bps=case.floor)
        row = dict(m)
        row.update(case.metadata(), valuation=scenario,
                   settlement_incremental_cost_gbp=m["total_economic_cost_gbp"] -
                   m["decision_cost_gbp"], depeg_sha256=price.digest)
        rows.append(row)
    # Reuse the original matching logic; one case has exactly three valuations.
    summary = metrics_summary(rows)[0]
    summary.update(case.metadata())
    summary.update(worst_peak_shortfall_gbp=max(m["peak_total_shortfall_gbp"] for m in rows),
                   worst_peak_drawn_credit_gbp=max(m["peak_drawn_credit_gbp"] for m in rows),
                   worst_peak_claim_arrears_gbp=max(m["peak_claim_arrears_gbp"] for m in rows),
                   worst_peak_margin_shortfall_gbp=max(m["peak_margin_shortfall_gbp"] for m in rows))
    return rows, summary


def reference_checks(summaries):
    """Compare overlapping settings to the user-uploaded v0.9 real result.
    This is a reproduction check, NOT a fresh test."""
    checks = []
    for s in summaries:
        key = (s["id"], s["credit_limit_gbp"])
        if (key not in REFERENCE or s["bank_receipt_lag"] != 3 or
                s["stablecoin_fee_bps"] != 10 or s["risk_buffer_gbp"] != 250 or
                s["risk_floor_bps"] != 100 or not s["use_prior_low_forecast"]):
            continue
        expected = REFERENCE[key]
        got = [s[k] for k in ("par_cost_gbp", "close_cost_gbp", "low_cost_gbp",
                              "all_three_feasible")]
        match = all(abs(a-b) <= 1e-6 for a,b in zip(expected[:3],got[:3])) and expected[3] == got[3]
        checks.append(dict(id=key[0], credit_limit_gbp=key[1], matched=match,
                           expected_par=expected[0], actual_par=got[0],
                           expected_close=expected[1], actual_close=got[1],
                           expected_low=expected[2], actual_low=got[2],
                           expected_all_three_feasible=expected[3], actual_all_three_feasible=got[3]))
    return checks


def ablation_checks(summaries):
    """All-disabled S5 should reproduce S4 for identical terms/marks."""
    by = {(r["id"], r["credit_limit_gbp"], r["bank_receipt_lag"],
           r["stablecoin_fee_bps"], r["risk_buffer_gbp"], r["risk_floor_bps"],
           r["use_prior_low_forecast"]): r for r in summaries}
    checks = []
    fields = ("par_cost_gbp", "close_cost_gbp", "low_cost_gbp",
              "par_stable_receipts", "close_stable_receipts", "low_stable_receipts",
              "par_feasible", "close_feasible", "low_feasible",
              "max_scenario_shortfall_days", "worst_peak_shortfall_gbp")
    for key, r in by.items():
        if key[0] != "S5" or key[-3:] != (0.,0.,False):
            continue
        baseline = by[("S4", *key[1:4], 250., 100., True)]
        failures = [f for f in fields if abs(r[f]-baseline[f]) > 1e-6]
        checks.append(dict(credit_limit_gbp=key[1], matched=not failures, differing_fields=";".join(failures)))
    return checks


def guardrail_summary(rows):
    groups = defaultdict(list)
    for row in rows:
        if row["id"] == "S5" and "guardrails" in row["stages"].split(";"):
            groups[(row["risk_buffer_gbp"], row["risk_floor_bps"],
                    row["use_prior_low_forecast"])].append(row)
    out = []
    for (buffer, floor, low), g in sorted(groups.items()):
        g = sorted(g, key=lambda r: r["credit_limit_gbp"])
        out.append(dict(buffer_gbp=buffer, floor_bps=floor, use_prior_low_forecast=low,
                        tested_lines_gbp=";".join(str(r["credit_limit_gbp"]) for r in g),
                        passed_lines_gbp=";".join(str(r["credit_limit_gbp"]) for r in g if r["all_three_feasible"]),
                        tested_count=len(g), passed_count=sum(r["all_three_feasible"] for r in g),
                        all_anchor_lines_feasible=all(r["all_three_feasible"] for r in g),
                        max_shortfall_days=max(r["max_scenario_shortfall_days"] for r in g),
                        worst_peak_shortfall_gbp=max(r["worst_peak_shortfall_gbp"] for r in g)))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", choices=("real","demo"), default="demo")
    p.add_argument("--locations", default=DEFAULT_LOCATIONS)
    p.add_argument("--stage", choices=("all","capacity","guardrails","terms"), default="all")
    p.add_argument("--quick", action="store_true", help="Small SOFTWARE smoke test grid")
    p.add_argument("--output", type=Path)
    p.add_argument("--depeg-csv", type=Path, default=ROOT/"data"/"USDCUSD_1440.csv")
    a=p.parse_args()
    output=a.output or ROOT/"outputs"/("robustness_suite"+("" if a.stage=="all" else "_"+a.stage)+("_quick" if a.quick else ""))
    output.mkdir(parents=True,exist_ok=True)
    plan=design(a.stage,a.quick)
    prep=prepare(dict(source=a.source,locations=a.locations))
    prices={s:load_daily_price(a.depeg_csv,"Kraken USDC/USD daily OHLCVT","kraken","bank_warmup",s) for s in SCENARIOS}
    prov={s:price.validate(prep) for s,price in prices.items()}
    manifest=dict(version="0.9-robustness-addon",source=a.source,locations=a.locations,stage=a.stage,quick=a.quick,
                  complete=False,planned_settings=len(plan),planned_policy_paths=3*len(plan),valuation_provenance=prov,
                  sponsor_cap_gbp=0,sponsor_tenor_days=7,sponsor_commitment_rate=.01,
                  cohort_start=prep["r"]["test_start"],cohort_end=prep["r"]["test_end"],
                  warning="Exploratory reused holdout. Low is adverse stress mark, not observed fill; finite grid only; no probabilities or independent OOS.")
    def save_manifest():
        (output/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    save_manifest()
    margins=margin_schedule(prep,terms())
    raw=[];sums=[]
    for i,case in enumerate(sorted(plan),1):
        if i==1 or i%5==0 or i==len(plan):
            print(f"{i}/{len(plan)} settings ({3*i}/{3*len(plan)} paths): {case}",flush=True)
        rows,s=run_case(case,prep,margins,prices)
        stage_text=";".join(sorted(plan[case]))
        for r in rows:
            r.update(stages=stage_text,source=a.source)
        s.update(stages=stage_text,source=a.source)
        raw.extend(rows);sums.append(s)
    cap=[r for r in sums if "capacity" in r["stages"].split(";")]
    gs=guardrail_summary(sums)
    ops=[r for r in sums if "terms" in r["stages"].split(";")]
    refs=reference_checks(sums) if a.source=="real" and a.locations==DEFAULT_LOCATIONS else []
    ab=ablation_checks(sums)
    for name,rows in (("robustness_metrics",raw),("robustness_cases",sums),
                      ("robustness_capacity",capacity_summary(cap)),
                      ("robustness_guardrails",gs),("robustness_terms",ops),
                      ("robustness_reproduction_check",refs),("robustness_ablation_check",ab)):
        write_csv(output/(name+".csv"),rows)
    manifest.update(complete=all(r["matched"] for r in ab),settings=len(sums),policy_paths=len(raw),
                    prior_real_reference_checks=len(refs),
                    prior_real_reference_all_match=all(r["matched"] for r in refs) if refs else None,
                    all_disabled_ablation_checks=len(ab),
                    all_disabled_ablation_all_match=all(r["matched"] for r in ab) if ab else None)
    save_manifest()
    if refs and not all(r["matched"] for r in refs):
        print("WARNING: original v0.9 real reference differs. Investigate data/model versions.",flush=True)
    if ab and not all(r["matched"] for r in ab):
        raise RuntimeError("All-disabled S5 differs from S4; see ablation check.")
    print("Exported:",output)


# Frozen reference values from user-provided risk_scenario_comparison.csv.
REFERENCE = {('S0', 3750): (841.593802654068, 841.593802654068, 841.593802654068, False), ('S0', 4000): (856.6503536051605, 856.6503536051605, 856.6503536051605, False), ('S0', 5000): (922.2345479609212, 922.2345479609212, 922.2345479609212, False), ('S0', 5250): (938.6222076163394, 938.6222076163394, 938.6222076163394, True), ('S0', 6000): (987.6818776212167, 987.6818776212167, 987.6818776212167, True), ('S4', 3750): (856.0804002250079, 859.025144385756, 873.2684660668019, True), ('S4', 4000): (868.1327041044133, 870.304123044596, 880.6380911992164, False), ('S4', 5000): (923.0665782493306, 923.3029707433889, 925.3781186611159, False), ('S4', 5250): (938.8280705893412, 938.8280705893412, 938.9944005137077, True), ('S4', 6000): (987.888192246086, 987.888192246086, 988.0548870888306, True), ('S5', 3750): (858.5335033301963, 861.9917546262732, 879.1045318628894, True), ('S5', 4000): (872.1506825541146, 875.0954267147463, 889.1784943901002, True), ('S5', 5000): (924.8455478957621, 925.5808343774406, 928.2320964210667, True), ('S5', 5250): (939.1934829012025, 939.430082711624, 941.3407590925926, True), ('S5', 6000): (987.6818776212167, 987.6818776212167, 987.6818776212167, True)}

if __name__ == "__main__":
    main()
