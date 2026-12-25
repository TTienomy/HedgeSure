"""Build a read-only dashboard snapshot from the supplied historical CSVs.

Checks the frozen case grid, file/code identifiers, consistency of paired
comparisons and development frontier. This is an output-level consistency
check, not an independent replay of weather/FX caches or every ledger event.
"""
import csv
import hashlib
import itertools
import json
import math
from pathlib import Path

from oos_suite import build_comparisons

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "web" / "evidence-data"
FILES = ("oos_manifest.json", "oos_cases.csv", "oos_comparison.csv",
         "robustness_manifest.json", "robustness_cases.csv", "robustness_capacity.csv")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path):
    def scalar(s):
        if s=="": return None
        if s=="True": return True
        if s=="False": return False
        try:
            n=float(s)
            if not math.isfinite(n):raise ValueError("Not finite")
            return int(n) if n.is_integer() else n
        except ValueError:
            if s.lower() in ("nan","inf","-inf","infinity","-infinity"):
                raise ValueError("Non-finite CSV number")
            return s
    with path.open(newline="",encoding="utf-8-sig") as f:
        return [{k:scalar(v) for k,v in row.items()} for row in csv.DictReader(f)]


def require(condition,message):
    if not condition:raise ValueError(message)


def equivalent(a,b):
    if type(a) is bool or type(b) is bool: return a is b
    if isinstance(a,(int,float)) and isinstance(b,(int,float)):
        return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-7)
    return a==b


def validate_case(r):
    statuses=[r[k] for k in ("par_feasible","close_feasible","low_feasible")]
    require(all(type(v) is bool for v in statuses),"Invalid feasibility status")
    require(r["all_three_feasible"] is all(statuses),"Inconsistent all-three status")
    costs=[r[k] for k in ("par_cost_gbp","close_cost_gbp","low_cost_gbp")]
    require(equivalent(r["worst_scenario_cost_gbp"],max(costs)),"Wrong worst cost")
    require(equivalent(r["close_vs_par_cost_delta_gbp"],costs[1]-costs[0]),"Close cost delta mismatch")
    require(equivalent(r["low_vs_close_cost_delta_gbp"],costs[2]-costs[1]),"Low cost delta mismatch")
    if r["all_three_feasible"]:
        require(r["max_scenario_shortfall_days"]==0,"Feasible row has shortfall")
    require(r["close_shortfall_days"]<=r["max_scenario_shortfall_days"] and r["low_shortfall_days"]<=r["max_scenario_shortfall_days"],"Shortfall max mismatch")


def build(data=DATA):
    m=json.loads((data/"oos_manifest.json").read_text())
    devm=json.loads((data/"robustness_manifest.json").read_text())
    protocol=json.loads((ROOT/"oos_protocol.json").read_text())
    require(m["source"]=="real" and m["complete"] is True and m["training_signature_identical"] is True,"Not a completed real holdout")
    require(m["protocol"]==protocol and m["protocol_sha256"]==sha256(ROOT/"oos_protocol.json"),"Protocol mismatch")
    require(m["policy_paths"]==protocol["prespecified_paths"]==96 and m["cohort_count"]==protocol["weekly_cohort_count"]==29,"Incorrect manifest counts")
    require(m["input_cache"]["prefix_preserved"] is True and m["calendar_start"]>m["prior_ledger_end"],"Invalid date/cache separation")
    require(m["code_sha256"] and all((ROOT/f).is_file() and sha256(ROOT/f)==h for f,h in m["code_sha256"].items()),"Frozen OOS engine checksum mismatch")
    require(m["valuation_provenance"]["historical_low"]["sha256"]==sha256(ROOT/"data"/"USDCUSD_1440.csv"),"Price input checksum mismatch")
    cases=read_csv(data/"oos_cases.csv")
    def key(r):return (r["id"],r["credit_limit_gbp"],r["bank_receipt_lag"],r["stablecoin_fee_bps"])
    grid={(p,l,t["bank_lag"],t["fee_bps"]) for p,l,t in itertools.product(protocol["policies"],protocol["bank_lines_gbp"],protocol["terms"])}
    require(len(cases)==m["settings"]==len(grid) and {key(r) for r in cases}==grid,"Incomplete/duplicated holdout case grid")
    for r in cases:
        require(r["source"]=="real" and r["sponsor_cap_gbp"]==0,"Wrong source/cap")
        validate_case(r)
    compare=read_csv(data/"oos_comparison.csv")
    derived=build_comparisons(cases)
    def ckey(r):return (r["comparison"],r["bank_receipt_lag"],r["stablecoin_fee_bps"])
    actual={ckey(r):r for r in compare}
    require(len(compare)==len(derived)==len(actual),"Comparison count mismatch")
    for r in derived:
        require(ckey(r) in actual and all(equivalent(v,actual[ckey(r)].get(k)) for k,v in r.items()),"Comparison row mismatch")
    require(sum(r["primary"] is True for r in compare)==1,"Invalid primary pair count")
    dev=read_csv(data/"robustness_cases.csv")
    cap=read_csv(data/"robustness_capacity.csv")
    require(devm["complete"] and devm["source"]=="real" and devm["policy_paths"]==396 and len(dev)==devm["settings"]==132,"Invalid dev manifest/count")
    require(devm["prior_real_reference_all_match"] and devm["all_disabled_ablation_all_match"],"Dev checks not passed")
    require(all(r["source"]=="real" for r in dev),"Wrong development source")
    for r in dev:validate_case(r)
    dense=[r for r in dev if "capacity" in r["stages"].split(";")]
    lines=list(range(3000,6001,125))
    require(len(dense)==75 and {(r["id"],r["credit_limit_gbp"]) for r in dense}==set(itertools.product(("S0","S4","S5"),lines)),"Dense grid missing/duplicated")
    require(len(cap)==3 and {r["id"] for r in cap}=={"S0","S4","S5"},"Missing frontier policy")
    for summary in cap:
        r=sorted((x for x in dense if x["id"]==summary["id"]),key=lambda x:x["credit_limit_gbp"])
        passed=[x["credit_limit_gbp"] for x in r if x["all_three_feasible"]]
        tail=[]
        for x in reversed(r):
            if not x["all_three_feasible"]:break
            tail.append(x["credit_limit_gbp"])
        require(summary["all_three_feasible_count"]==len(passed) and summary["minimum_line_all_three_gbp"]==min(passed) and summary["upper_tail_floor_all_three_gbp"]==min(tail),"Dense frontier inconsistent")
        best=min((x for x in r if x["all_three_feasible"]),key=lambda x:x["worst_scenario_cost_gbp"])
        require(equivalent(summary["lowest_tested_worst_cost_gbp"],best["worst_scenario_cost_gbp"]) and summary["line_at_lowest_worst_cost_gbp"]==best["credit_limit_gbp"],"Best tested feasible cost mismatch")
    return dict(schema_version=1,source="user_supplied_real_historical_results",checks=dict(frozen_protocol_match=True,engine_hashes_match=True,
                price_hash_match=True,case_grid_match=True,comparison_reconciled=True,frontier_reconciled=True,
                ledger_replayed=False),files=[dict(name=n,sha256=sha256(data/n)) for n in FILES],
                oos_manifest=m,oos_cases=cases,oos_comparison=compare,
                development_manifest=devm,development_cases=dev,development_capacity=cap)


if __name__=="__main__":
    payload=build()
    path=DATA/"snapshot.json"
    path.write_text(json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(",",":")),encoding="utf-8")
    print(f"Validated {len(payload['oos_cases'])} holdout / {len(payload['development_cases'])} development settings:",path)
