import unittest,tempfile
from pathlib import Path
from datetime import date,timedelta
from hedgesure.depeg import DailyPrice,load_daily_price
from hedgesure.settlement import replay,prepare
from hedgesure.rolling import rolling_estimate
from hedgesure.research import run_research,COST_KEYS
from test_settlement_routing import miniature,baseline,margins
from capacity_frontier import summarize

class ResearchTests(unittest.TestCase):
    def test_strict_sponsor_return_credit_and_queue(self):
        p=miniature();p["support"]={p["start"]:[dict(id="c",cohort="c",currency="EUR",net=-1000.)]}
        old,*_=replay(p,baseline(),"S0",margins(p))
        strict,d,l,_=replay(p,baseline(),"S0",margins(p),sponsor_policy="strict_due")
        self.assertAlmostEqual(old["peak_drawn_credit_gbp"],0)
        self.assertAlmostEqual(strict["peak_drawn_credit_gbp"],200)
        self.assertAlmostEqual(strict["actual_capital_return_gbp"],300)
        self.assertAlmostEqual(strict["ending_sponsor_return_arrears_gbp"],700)
        self.assertFalse(strict["feasible_all_contracts"])
        self.assertAlmostEqual(sum(x["cash_delta_gbp"] for x in l),d[-1]["closing_balance_gbp"])
        self.assertTrue(all(x["drawn_credit_gbp"]<=200+1e-7 for x in d))
    def test_strict_claim_priority(self):
        p=miniature(250.,0.)
        p["support"]={p["start"]:[dict(id="c",cohort="c",currency="EUR",net=-200.)]}
        _,d,_,_=replay(p,baseline(),"S0",margins(p),sponsor_policy="strict_due")
        self.assertAlmostEqual(d[0]["claim_arrears_gbp"],0)
        self.assertAlmostEqual(d[0]["sponsor_return_arrears_gbp"],150)
    def test_rolling_known_credits_and_no_future_obligation(self):
        d=date(2020,1,6);p=d+timedelta(days=3)
        cfg=baseline(credit_limit_gbp=200,late_claim_rate=.5,bank_receipt_lag=3,stablecoin_fee_bps=30)
        a=rolling_estimate(d,p,100,350,350,500,{},cfg,0)
        b=rolling_estimate(d,p,100,350,350,500,{d+timedelta(days=1):[dict(amount=500)]},cfg,0)
        self.assertLess(b["rolling_claim_bank_gbp_days"],a["rolling_claim_bank_gbp_days"])
        self.assertEqual(b["rolling_known_bank_volume_gbp"],500)
        c=rolling_estimate(d,p,100,350,350,500,{p+timedelta(days=1):[dict(amount=99999)]},cfg,0)
        self.assertEqual(a,c)
        self.assertTrue(a["choose_stable_rolling"])
    def test_price_no_future_leak_and_exact_realized_haircut(self):
        p=miniature(1000.,800.,0);d=p["start"]
        prices={d-timedelta(days=i):1. for i in range(31)}
        a=DailyPrice(dict(prices),"test fixture");b=DailyPrice(dict(prices,**{})|{d:.90},"test fixture")
        cfg=baseline(bank_receipt_lag=3,stablecoin_fee_bps=0)
        x,_,_,rx=replay(p,cfg,"S4",margins(p),price=a)
        y,_,_,ry=replay(p,cfg,"S4",margins(p),price=b)
        self.assertEqual(rx[0]["selected_rail"],ry[0]["selected_rail"])
        self.assertEqual(rx[0]["expected_haircut_bps"],ry[0]["expected_haircut_bps"])
        self.assertEqual(rx[0]["rolling_cost_saving_gbp"],ry[0]["rolling_cost_saving_gbp"])
        self.assertAlmostEqual(y["realized_haircut_loss_gbp"],80)
        self.assertAlmostEqual(x["realized_haircut_loss_gbp"],0)
        with self.assertRaises(ValueError):replay(p,dict(cfg,haircut_probability=.1),"S4",margins(p),price=a)
        with self.assertRaises(ValueError):DailyPrice({d:1},"fixture").validate(p)
    def test_price_import(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"p.csv";p.write_text("date,close\n2023-03-11,0.9\n")
            a=load_daily_price(p,"fixture");self.assertAlmostEqual(a.realized(date(2023,3,11),10),1000)
            self.assertTrue(a.digest)
            p.write_text("date,close\n2023-03-11,0.9\n2023-03-11,1\n")
            with self.assertRaises(ValueError):load_daily_price(p,"fixture")
            p=Path(td)/"USDCUSD_1440.csv";p.write_text("1678492800,1,1,0.9,0.95,0.97,100,20\n")
            a=load_daily_price(p,"fixture","kraken");self.assertAlmostEqual(a.realized(date(2023,3,11),10),500)
    def test_continuous_periods_reconcile(self):
        r=run_research(prepared=prepare(),settlement_config={"credit_limit_gbp":2500,"bank_receipt_lag":3})
        self.assertEqual(len(r["metrics"]),5)
        for m in r["metrics"]:
            years=[y for y in r["periods"] if y["strategy"]==m["id"]]
            self.assertEqual(sum(y["days"] for y in years),m["days"])
            self.assertAlmostEqual(sum(y["settlement_incremental_cost_gbp"] for y in years),sum(m[k] for k in COST_KEYS),places=5)
            self.assertEqual(sum(y["compulsory_shortfall_days"] for y in years),m["days_any_shortfall"])
            for a,b in zip(years,years[1:]):
                self.assertAlmostEqual(a["ending_balance_gbp"],b["opening_balance_gbp"])
        for row in r["routing"]:
            if row["strategy"]=="S4":self.assertEqual(row["choose_stable_rolling"],row["selected_rail"]=="stablecoin")
    def test_frontier_nonmonotonic(self):
        rows=[]
        for n,ok in [(0,False),(100,True),(200,False),(300,True)]:
            rows.append(dict(source="demo",haircut_mode="scenario",depeg_source="",depeg_sha256="",bank_receipt_lag=3,stablecoin_fee_bps=10,sponsor_policy="cash_only_daily",id="S0",credit_limit_gbp=n,
              full_cycle_feasible=ok,feasible_all_contracts=ok,total_economic_cost_gbp=400-n,peak_drawn_credit_gbp=n,commitment_fees_gbp=1,capital_cost_gbp=2,stablecoin_count=0))
        m=summarize(rows,[0,100,200,300])[0]
        self.assertEqual(m["minimum_tested_full_cycle_line_gbp"],100)
        self.assertEqual(m["line_at_lowest_tested_feasible_cost_gbp"],300)
        self.assertEqual(m["adjacent_feasibility_reversals"],1)
