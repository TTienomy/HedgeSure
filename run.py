"""HedgeSure — start from VS Code terminal with python3 run.py."""
import argparse
import errno
import csv
import json
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit
from hedgesure.data import ROOT, DATA, LOCATIONS, load, download_real
from hedgesure.engine import run, replay, settlement, STRATEGIES
from hedgesure.portfolio import run_portfolio, build_book, validate_book, DEFAULT_LOCATIONS, STRATEGIES as PORTFOLIO_STRATEGIES

from hedgesure.decision import run_decision, DEFAULT_LOCATIONS as DECISION_LOCATIONS
from hedgesure.treasury import run_treasury, DEFAULT_TREASURY
from hedgesure.settlement import run_settlement, DEFAULT_SETTLEMENT
from hedgesure.research import run_research

WEB=ROOT/"web"

def case(args):
    data=load(args.get("source","demo"),args.get("location","Cologne"))
    config={k:args[k] for k in ("payout","percentile","gbp_rate","eur_rate",
            "forward_fee_bps","contingent_points_bps","lookback","settlement_delay_days",
            "contingent_reservation_bps","option_ratio") if k in args}
    result=run(data,**config)
    result["replay"]=replay(data,gbp_rate=config.get("gbp_rate",.04),
                            fee_bps=config.get("forward_fee_bps",5))
    return result


def export(result, output):
    output.mkdir(parents=True,exist_ok=True)
    (output/"report.json").write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    base=["source","location","start","end","available","quote_date","settlement","rainfall","spot_start",
          "spot_end","forward","trigger","liability_eur","gross_gbp","rolling_probability",
          "tenor_years","post_quote_date","post_spot","post_forward"]
    fields=base+[k+"_"+v for k,_ in STRATEGIES for v in
                 ("notional","strike","hedge_pnl","fee","premium","initial_notional","post_notional","net_cost","fx_residual")]
    with (output/"backtest.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for r in result["rows"]:
            w.writerow({**{k:r[k] for k in base if k not in ("source","location")}, "source":result["source"],"location":result["location"],**{k+"_"+v:s[v] for k,s in r["strategies"].items() for v in s}})
    with (output/"metrics.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=["source","location"]+list(result["metrics"][0])); w.writeheader(); w.writerows(dict(m,source=result["source"],location=result["location"]) for m in result["metrics"])
    with (output/"pricing_grid.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=["source","location"]+list(result["pricing_grid"][0])); w.writeheader()
        w.writerows(dict(m,source=result["source"],location=result["location"]) for m in result["pricing_grid"])
    if result["replay"]["cases"]:
        with (output/"ccrif_replay.csv").open("w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=list(result["replay"]["cases"][0])); w.writeheader(); w.writerows(result["replay"]["cases"])

def write_csv(path, rows):
    if not rows:
        path.write_text("",encoding="utf-8");return
    fields=list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)

def export_portfolio(r, output):
    output.mkdir(parents=True,exist_ok=True)
    (output/"portfolio_report.json").write_text(json.dumps(r,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    for key,name in [("metrics","portfolio_metrics"),("validation","location_validation"),
                     ("trigger_correlation","trigger_correlation"),("currency_summary","currency_summary"),
                     ("comparisons","pooling_comparison"),("yearly_metrics","yearly_metrics"),("policy_rows","policy_rows")]:
        write_csv(output/(name+".csv"),[dict(source=r["source"],**m) for m in r[key]])
    weekly=[];buckets=[];legs=[]
    for w in r["rows"]:
        weekly.append(dict(source=r["source"],start=w["start"],event_count=w["event_count"],
            gross_claim_gbp=w["gross_claim_gbp"],booked_receipt_gbp=w["booked_receipt_gbp"],benchmark_gbp=w["benchmark_gbp"],
            **{sid+"_"+k:v for sid,s in w["strategies"].items() for k,v in s.items()}))
        for g in w["groups"]:
            for sid,s in g["results"].items():
                buckets.append(dict(source=r["source"],start=w["start"],strategy=sid,
                                    **{k:v for k,v in g.items() if k!="results"},**{k:v for k,v in s.items() if k!="legs"}))
                for leg in s["legs"]:
                    legs.append(dict(source=r["source"],start=w["start"],strategy=sid,**leg))
    write_csv(output/"portfolio_weekly.csv",weekly)
    write_csv(output/"currency_buckets.csv",buckets)
    write_csv(output/"trade_ledger.csv",legs)

def portfolio_case(args):
    allowed={"source","locations","payout","book","percentile","lookback","gbp_rate","eur_rate","usd_rate",
             "settlement_delay_days","forward_fee_bps","ticket_fee_gbp","receivable_ratio",
             "contingent_points_bps","contingent_reservation_bps"}
    if not isinstance(args,dict) or not set(args)<=allowed:raise ValueError("Unknown portfolio input")
    return run_portfolio(**args)

def decision_case(args):
    allowed={"source","locations","payout","book","percentile","lookback","gbp_rate","eur_rate","usd_rate",
             "settlement_delay_days","forward_fee_bps","ticket_fee_gbp","receivable_ratio","receipt_delay_days",
             "matched_receipt_share","risk_tolerance_gbp","vol_lookback"}
    if not isinstance(args,dict) or not set(args)<=allowed:raise ValueError("Unknown decision input")
    return run_decision(**args)

def export_decision(r,output):
    output.mkdir(parents=True,exist_ok=True)
    (output/"decision_report.json").write_text(json.dumps(r,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    for key,name in [("metrics","decision_metrics"),("comparisons","decision_comparisons"),("yearly_metrics","decision_yearly"),
                     ("maturity_summary","maturity_summary"),("validation","forecast_validation"),("audits","decision_audit"),("policy_rows","policy_timing")]:
        write_csv(output/(name+".csv"),[dict(source=r["source"],**m) for m in r[key]])
    weekly=[];buckets=[];legs=[]
    for w in r["rows"]:
        weekly.append(dict(source=r["source"],**{k:v for k,v in w.items() if k not in ("buckets","strategies")},
                  **{sid+"_"+k:v for sid,m in w["strategies"].items() for k,v in m.items()}))
        for g in w["buckets"]:
            for sid,m in g["results"].items():
                buckets.append(dict(source=r["source"],strategy=sid,**{k:v for k,v in g.items() if k not in ("results","audits")},
                                    **{k:v for k,v in m.items() if k!="legs"}))
                legs.extend(dict(source=r["source"],start=w["start"],strategy=sid,**l) for l in m["legs"])
    write_csv(output/"decision_weekly.csv",weekly)
    write_csv(output/"maturity_buckets.csv",buckets)
    write_csv(output/"decision_trade_ledger.csv",legs)

def treasury_case(body):
    if not isinstance(body,dict) or not set(body)<={"decision","treasury"}:
        raise ValueError("Expected decision and treasury objects")
    return run_treasury(body.get("decision"),body.get("treasury"))

def export_treasury(r,output):
    output.mkdir(parents=True,exist_ok=True)
    for key in ("metrics","comparisons","daily","ledger"):
        write_csv(output/("treasury_"+key+".csv"),[dict(source=r["source"],**m) for m in r[key]])
    summary={k:v for k,v in r.items() if k not in ("daily","ledger")}
    (output/"treasury_report.json").write_text(json.dumps(summary,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")

def routing_case(body):
    if not isinstance(body,dict) or not set(body)<={"decision","settlement"}:
        raise ValueError("Expected decision and settlement objects")
    return run_settlement(body.get("decision"),body.get("settlement"))

def export_routing(r,output):
    output.mkdir(parents=True,exist_ok=True)
    for key in ("metrics","comparisons","daily","ledger","routing"):
        write_csv(output/("settlement_"+key+".csv"),[dict(source=r["source"],**m) for m in r[key]])
    summary={k:v for k,v in r.items() if k not in ("daily","ledger","routing")}
    (output/"settlement_report.json").write_text(json.dumps(summary,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(WEB),**kwargs)
    def send_json(self,payload,code=200):
        data=json.dumps(payload,allow_nan=False,ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_POST(self):
        try:
            size=int(self.headers.get("Content-Length",0))
            if not 0<size<20000: raise ValueError("Invalid request length")
            body=json.loads(self.rfile.read(size))
            if self.path=="/api/backtest": self.send_json(case(body))
            elif self.path=="/api/portfolio": self.send_json(portfolio_case(body))
            elif self.path=="/api/decision": self.send_json(decision_case(body))
            elif self.path=="/api/treasury":
                result=treasury_case(body); result.pop("ledger");self.send_json(result)
            elif self.path=="/api/settlement-routing":
                result=routing_case(body);result.pop("ledger");self.send_json(result)
            elif self.path=="/api/optimization":
                if not isinstance(body,dict) or not set(body)<={"decision","settlement","sponsor_policy"}:
                    raise ValueError("Expected decision, settlement and sponsor policy")
                result=run_research(body.get("decision"),body.get("settlement"),sponsor_policy=body.get("sponsor_policy","cash_only_daily"))
                result.pop("ledger");self.send_json(result)
            elif self.path=="/api/joint-funding":
                if not isinstance(body,dict) or not set(body)<={"decision","settlement","sponsor_cap_gbp","sponsor_tenor_days","sponsor_commitment_rate"}:
                    raise ValueError("Expected decision, settlement and bounded sponsor terms")
                result=run_research(body.get("decision"),body.get("settlement"),sponsor_policy="bounded",
                    sponsor_cap_gbp=body.get("sponsor_cap_gbp",2500),sponsor_tenor_days=body.get("sponsor_tenor_days",7),
                    sponsor_commitment_rate=body.get("sponsor_commitment_rate",.01))
                result["version"]="0.8"
                result["warnings"].insert(0,"Bounded sponsor facility permits temporary retention of scheduled distributions only. Excess or expiring optional balance becomes a junior compulsory return. Any unpaid required return is a breach; sponsor commitment fee is charged daily as financing.")
                result.pop("ledger");self.send_json(result)
            elif self.path=="/api/settlement": self.send_json(settlement(**body))
            else: self.send_json({"error":"Unknown API"},404)
        except (ValueError, FileNotFoundError, TypeError, KeyError) as exc:
            self.send_json({"error":str(exc)},400)
        except Exception as exc:
            self.send_json({"error":str(exc)},500)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    subs=parser.add_subparsers(dest="command")
    serve=subs.add_parser("serve"); serve.add_argument("--port",type=int,default=8501)
    dl=subs.add_parser("download"); dl.add_argument("--location",choices=LOCATIONS,default="Cologne")
    bt=subs.add_parser("backtest"); bt.add_argument("--source",choices=("demo","real"),default="demo")
    bt.add_argument("--location",choices=LOCATIONS,default="Cologne")
    bt.add_argument("--payout",type=float,default=10000)
    bt.add_argument("--percentile",type=float,default=.90)
    bt.add_argument("--gbp-rate",type=float,default=.04)
    bt.add_argument("--eur-rate",type=float,default=.02)
    bt.add_argument("--forward-fee-bps",type=float,default=5)
    bt.add_argument("--contingent-points-bps",type=float,default=25)
    bt.add_argument("--lookback",type=int,default=52)
    bt.add_argument("--settlement-delay-days",type=int,choices=range(8),default=0)
    bt.add_argument("--contingent-reservation-bps",type=float,default=0)
    bt.add_argument("--option-ratio",type=float,default=1)
    bt.add_argument("--output",type=Path,default=ROOT/"outputs")
    dp=subs.add_parser("download-portfolio")
    dp.add_argument("--locations",default=DEFAULT_LOCATIONS)
    dp.add_argument("--book",type=Path)
    dp.add_argument("--refresh",action="store_true")
    pt=subs.add_parser("portfolio")
    pt.add_argument("--source",choices=("demo","real"),default="demo")
    pt.add_argument("--locations",default=DEFAULT_LOCATIONS)
    pt.add_argument("--book",type=Path,help="JSON list of policy id/location/currency/limit")
    pt.add_argument("--payout",type=float,default=10000)
    pt.add_argument("--percentile",type=float,default=.90)
    pt.add_argument("--lookback",type=int,default=52)
    pt.add_argument("--gbp-rate",type=float,default=.04)
    pt.add_argument("--eur-rate",type=float,default=.02)
    pt.add_argument("--usd-rate",type=float,default=.04)
    pt.add_argument("--settlement-delay-days",type=int,choices=range(8),default=7)
    pt.add_argument("--forward-fee-bps",type=float,default=5)
    pt.add_argument("--ticket-fee-gbp",type=float,default=2)
    pt.add_argument("--receivable-ratio",type=float,default=0)
    pt.add_argument("--contingent-points-bps",type=float,default=25)
    pt.add_argument("--contingent-reservation-bps",type=float,default=5)
    pt.add_argument("--output",type=Path,default=ROOT/"outputs"/"portfolio")
    dt=subs.add_parser("decision")
    dt.add_argument("--source",choices=("demo","real"),default="demo")
    dt.add_argument("--locations",default=DECISION_LOCATIONS)
    dt.add_argument("--book",type=Path)
    dt.add_argument("--payout",type=float,default=10000)
    dt.add_argument("--percentile",type=float,default=.90)
    dt.add_argument("--lookback",type=int,default=52)
    dt.add_argument("--gbp-rate",type=float,default=.04)
    dt.add_argument("--eur-rate",type=float,default=.02)
    dt.add_argument("--usd-rate",type=float,default=.04)
    dt.add_argument("--settlement-delay-days",type=int,choices=range(8),default=7)
    dt.add_argument("--forward-fee-bps",type=float,default=5)
    dt.add_argument("--ticket-fee-gbp",type=float,default=2)
    dt.add_argument("--receivable-ratio",type=float,default=.1)
    dt.add_argument("--receipt-delay-days",type=int,choices=range(15),default=0)
    dt.add_argument("--matched-receipt-share",type=float,default=.5)
    dt.add_argument("--risk-tolerance-gbp",type=float,default=50)
    dt.add_argument("--vol-lookback",type=int,default=104)
    dt.add_argument("--output",type=Path,default=ROOT/"outputs"/"decision")
    tt=subs.add_parser("treasury")
    tt.add_argument("--source",choices=("demo","real"),default="demo")
    tt.add_argument("--locations",default=DECISION_LOCATIONS)
    tt.add_argument("--book",type=Path)
    tt.add_argument("--payout",type=float,default=10000)
    tt.add_argument("--percentile",type=float,default=.90)
    tt.add_argument("--receipt-delay-days",type=int,choices=range(15),default=7)
    tt.add_argument("--matched-receipt-share",type=float,default=.5)
    tt.add_argument("--receivable-ratio",type=float,default=.1)
    tt.add_argument("--risk-tolerance-gbp",type=float,default=50.)
    tt.add_argument("--forward-fee-bps",type=float,default=5.)
    tt.add_argument("--ticket-fee-gbp",type=float,default=2.)
    for key,val in DEFAULT_TREASURY.items():
        if isinstance(val,bool):tt.add_argument("--"+key.replace("_","-"),action=argparse.BooleanOptionalAction,default=val)
        else:tt.add_argument("--"+key.replace("_","-"),type=type(val),default=val)
    tt.add_argument("--output",type=Path,default=ROOT/"outputs"/"treasury")
    rt=subs.add_parser("routing",help="v0.6 settlement experiment")
    rt.add_argument("--source",choices=("demo","real"),default="demo")
    rt.add_argument("--locations",default=DECISION_LOCATIONS)
    rt.add_argument("--book",type=Path)
    rt.add_argument("--payout",type=float,default=10000)
    rt.add_argument("--percentile",type=float,default=.90)
    rt.add_argument("--receipt-delay-days",type=int,choices=range(15),default=7)
    rt.add_argument("--matched-receipt-share",type=float,default=.5)
    rt.add_argument("--receivable-ratio",type=float,default=.1)
    rt.add_argument("--risk-tolerance-gbp",type=float,default=50.)
    rt.add_argument("--forward-fee-bps",type=float,default=5.)
    rt.add_argument("--ticket-fee-gbp",type=float,default=2.)
    for key,val in DEFAULT_SETTLEMENT.items():
        if isinstance(val,bool):rt.add_argument("--"+key.replace("_","-"),action=argparse.BooleanOptionalAction,default=val)
        else:rt.add_argument("--"+key.replace("_","-"),type=type(val),default=val)
    rt.add_argument("--output",type=Path,default=ROOT/"outputs"/"settlement")
    args=parser.parse_args()
    if args.command=="download":
        print("Downloading ECB and Open-Meteo data (requires internet)...")
        try:
            print("Saved:",download_real(args.location))
        except Exception as e:
            parser.exit(1,f"Download failed; no real data overwritten: {e}\n")
    elif args.command=="download-portfolio":
        try:
            book=validate_book(json.loads(args.book.read_text(encoding="utf-8"))) if args.book else build_book(args.locations)
            for loc in sorted({p["location"] for p in book}):
                target=DATA/f"real_{loc}.json"
                if target.exists() and not args.refresh:
                    load("real",loc);print("Using existing:",target)
                else:print("Saved:",download_real(loc))
        except Exception as e:
            parser.exit(1,f"Download incomplete; prior saved files remain; no synthetic fallback: {e}\n")
    elif args.command=="decision":
        config=vars(args).copy();config.pop("command");output=config.pop("output")
        try:
            bp=config.pop("book")
            if bp is not None:config["book"]=json.loads(bp.read_text(encoding="utf-8"))
            r=decision_case(config);export_decision(r,output)
        except Exception as e:
            parser.exit(1,f"Decision backtest failed: {e}\n")
        print(f"{r['source'].upper()} | Train {r['train_n']} | Holdout {r['test_n']} | {r['test_start']} to {r['test_end']} | eligible post buckets {r['eligible_post_buckets']}")
        for m in r["metrics"]:
            print(f"{m['id']:4} {m['name']:35} extra GBP {m['incremental_cost']:10.2f} | FX SD {m['fx_sd']:8.2f} | FX ES95 {m['fx_es95']:8.2f} | post orders {m['post_trade_count']:5}")
        for c in r["comparisons"]:print(f"{c['benchmark']} -> {c['candidate']}: saving GBP {c['cost_saving_gbp']:,.2f} | SD change {c['fx_sd_change']:,.2f} | post orders avoided {c['post_trade_saving']}")
        print("Exported:",output)
    elif args.command=="treasury":
        config=vars(args).copy();config.pop("command");output=config.pop("output")
        terms={k:config.pop(k) for k in DEFAULT_TREASURY}
        try:
            bp=config.pop("book")
            if bp is not None:config["book"]=json.loads(bp.read_text(encoding="utf-8"))
            r=run_treasury(config,terms);export_treasury(r,output)
        except Exception as e:parser.exit(1,f"Treasury replay failed: {e}\n")
        print(f"{r['source'].upper()} | {r['test_n']} cohorts | Cash dates {r['cash_start']} to {r['cash_end']}")
        for m in r["metrics"]:
            print(f"{m['id']} {m['name']:42} Economic cost GBP {m['total_economic_cost_gbp']:12,.2f} | peak funding {m['peak_funding_need_gbp']:10,.2f} | peak collateral {m['peak_collateral_gbp']:9,.2f} | line breach days {m['days_line_exceeded']}")
        print("Exported:",output)
    elif args.command=="routing":
        config=vars(args).copy();config.pop("command");output=config.pop("output")
        settlement_terms={k:config.pop(k) for k in DEFAULT_SETTLEMENT}
        try:
            bp=config.pop("book")
            if bp is not None:config["book"]=json.loads(bp.read_text(encoding="utf-8"))
            r=run_settlement(config,settlement_terms);export_routing(r,output)
        except Exception as e:parser.exit(1,f"Settlement replay failed: {e}\n")
        print(f"{r['source'].upper()} | {r['test_n']} cohorts | Cash dates {r['cash_start']} to {r['cash_end']}")
        for m in r["metrics"]:
            print(f"{m['id']} {m['name']:32} Economic cost GBP {m['total_economic_cost_gbp']:12,.2f} | peak credit {m['peak_drawn_credit_gbp']:9,.2f} | claim arrears days {m['days_claim_arrears']:4} | missed hedge/margin days {m['days_hedge_or_margin_shortfall']:4} | stable receipts {m['stablecoin_count']:4} | feasible {m['feasible_all_contracts']}")
        print("Exported:",output)
    elif args.command=="portfolio":
        config=vars(args).copy();config.pop("command");output=config.pop("output")
        try:
            bp=config.pop("book")
            if bp is not None:config["book"]=json.loads(bp.read_text(encoding="utf-8"))
            result=portfolio_case(config);export_portfolio(result,output)
        except Exception as e:
            parser.exit(1,f"Portfolio backtest failed: {e}\n")
        print(f"{result['source'].upper()} | {len(result['book'])} policies per cohort | Training {result['train_n']} | Holdout {result['test_n']} synchronized weeks")
        for m in result["metrics"]:
            print(f"{m['id']:3} {m['name']:32} extra GBP {m['incremental_cost']:10.2f} | FX SD {m['fx_sd']:9.2f} | FX ES95 {m['fx_es95']:9.2f} | tickets {m['ticket_count']:5}")
        print("Pooling comparisons (positive cost saving = second strategy costs less):")
        for c in result["comparisons"]:
            print(f"{c['separate']} -> {c['pooled']}: saving GBP {c['cost_saving_gbp']:,.2f}; tickets avoided {c['ticket_saving']}; turnover avoided GBP {c['turnover_saving_gbp']:,.2f}")
        print("Exported:",output)
    elif args.command=="backtest":
        config=vars(args).copy(); config.pop("command"); output=config.pop("output")
        try:
            result=case(config); export(result,output)
        except Exception as e:
            parser.exit(1,f"Backtest failed: {e}\n")
        print(f"{result['source'].upper()} | Training {result['train_n']} | Testing {result['test_n']} | threshold {result['threshold_mm']:.2f} mm")
        print(f"Trigger: train {result['train_probability']:.2%} vs test {result['test_probability']:.2%} | post-trigger claim windows {result['post_trigger_claim_windows']}")
        print(f"Training M3B hedge: EUR {result['mv_fx_notional']:,.2f} | option historical vol {result['option_training_vol']:.2%}")
        for m in result["metrics"]:
            print(f"{m['id']:3} {m['name']:29} mean GBP {m['mean']:10.2f} | FX SD {m['fx_sd']:8.2f} | FX ES95 {m['fx_es95']:8.2f} | Claims ES95 {m['es95']:9.2f} | delta cost {m['incremental_cost']:10.2f}")
        print("Exported:",output)
    else:
        port=getattr(args,"port",8501)
        try:
            httpd=ThreadingHTTPServer(("127.0.0.1",port),Handler)
        except OSError as e:
            if e.errno==errno.EADDRINUSE:
                parser.exit(1,f"Port {port} is already in use. Check: lsof -nP -iTCP:{port} -sTCP:LISTEN, or start: python3 run.py serve --port {port+1}\n")
            raise
        print(f"HedgeSure running at http://127.0.0.1:{port} (Ctrl+C to stop)",flush=True)
        try: httpd.serve_forever()
        except KeyboardInterrupt: pass
        finally: httpd.server_close()

if __name__=="__main__":
    main()
