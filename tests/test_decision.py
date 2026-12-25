import unittest
from copy import deepcopy
from pathlib import Path
import tempfile
from hedgesure.decision import decide,vol_estimate,run_decision,STRATEGIES
from hedgesure.data import synthetic
from run import export_decision

class DecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=run_decision()
        cls.late=run_decision(receipt_delay_days=7,matched_receipt_share=.5)
        cls.free=run_decision(forward_fee_bps=0,ticket_fee_gbp=0)
        cls.no_tenor=run_decision(settlement_delay_days=0)

    def test_soft_threshold_and_fixed_fee(self):
        a=decide(10000,.0001,1.,5,2,50)
        self.assertAlmostEqual(a["trade_native"],9750)
        self.assertLess(a["objective_trade_gbp"],a["objective_no_trade_gbp"])
        b=decide(500,.0001,1.,5,2,50)
        self.assertEqual(b["trade_native"],0)
        self.assertGreater(b["no_trade_band_native"],500)
        c=decide(-10000,.0001,1.,5,2,50)
        self.assertAlmostEqual(c["trade_native"],-9750)
        self.assertEqual(decide(-10000,.0001,1.,5,2,50,True)["reason"],"buy_only_negative")

    def test_higher_fees_or_tolerance_never_increase_trade(self):
        u=4000;v=.00007
        a=decide(u,v,.85,5,2,50)
        for b in (decide(u,v,.85,10,2,50),decide(u,v,.85,5,10,50),decide(u,v,.85,5,2,200)):
            self.assertLessEqual(abs(b["trade_native"]),abs(a["trade_native"]))
        self.assertEqual(decide(5000,0,.85,5,2,50)["trade_native"],0.)
        with self.assertRaises(ValueError): decide(10,-1,1,0,0,50)

    def test_volatility_strict_cutoff(self):
        from datetime import date,timedelta
        a=[]
        for i in range(40):
            d=(date(2019,1,1)+timedelta(days=i)).isoformat()
            a.append(dict(start=d,settlement=d,post_forward=.8,spot_end=.8+i*.0001))
        a[-1]["spot_end"]=99
        x=vol_estimate(a,a[-1]["settlement"],20)
        self.assertEqual(x["sample_n"],20)
        self.assertLess(x["last_settlement"],a[-1]["settlement"])
        self.assertLess(x["variance"],.001)

    def test_common_sample_and_initial_quote_information(self):
        for r in (self.base,self.late):
            self.assertTrue(all(p["feature_last_available"]<p["quote_date"] for p in r["policy_rows"] if p["feature_last_available"]))
            for a in r["audits"]:
                if a["reason"]!="no_post_forward_tenor":
                    self.assertLess(a["decision_date"],a["settlement"])
                    self.assertLessEqual(a["information_available"],a["decision_date"])
                    self.assertLess(a["vol_last_settlement"],a["decision_date"])
                    self.assertLessEqual(a["objective_trade_gbp"],a["objective_no_trade_gbp"]+1e-8)
                    self.assertLessEqual(abs(a["trade_native"]),abs(a["residual_before_native"])+1e-8)
        self.assertEqual([w["start"] for w in self.base["rows"]],[w["start"] for w in self.late["rows"]])

    def test_zero_cost_limit(self):
        for w in self.free["rows"]:
            self.assertAlmostEqual(w["strategies"]["D9"]["net_cost"],w["strategies"]["D5"]["net_cost"],places=7)
            self.assertAlmostEqual(w["strategies"]["D9B"]["net_cost"],w["strategies"]["D4"]["net_cost"],places=7)
        self.assertEqual(self.free["metrics"][2]["post_trade_count"],self.free["metrics"][5]["post_trade_count"])

    def test_no_post_tenor(self):
        for w in self.no_tenor["rows"]:
            for sid,m in w["strategies"].items():self.assertEqual(m["post_trade_count"],0)
            self.assertAlmostEqual(w["strategies"]["D9"]["net_cost"],w["strategies"]["D4"]["net_cost"])

    def test_maturity_and_accounting(self):
        for r in (self.base,self.late):
            for w in r["rows"]:
                for sid,s in w["strategies"].items():
                    self.assertAlmostEqual(s["net_cost"],w["gross_claim_gbp"]-w["total_receipt_gbp"]-s["hedge_pnl"]+s["variable_fee"]+s["ticket_fee"],places=6)
                    self.assertAlmostEqual(s["fx_residual"],s["net_cost"]-w["benchmark_gbp"],places=6)
                for g in w["buckets"]:
                    self.assertAlmostEqual(g["claims_native"]-g["matched_receipt_native"],g["claim_maturity_net_native"])
                    for sid,s in g["results"].items():
                        for l in s["legs"]:
                            self.assertEqual(l["currency"],g["currency"])
                            self.assertLess(l["quote_date"],l["settlement"])
                            if l["phase"]=="delayed_receipt":
                                self.assertGreater(l["settlement"],g["settlement"])
                                self.assertEqual(l["settlement"],g["receipt_settlement"])
                                self.assertLess(l["signed_notional"],0)
                            else:self.assertEqual(l["settlement"],g["settlement"])
                        if sid!="D0":self.assertAlmostEqual(s["late_maturity_remaining_native"],0.)
                        if sid=="D5" and r["eligible_post_buckets"]:self.assertAlmostEqual(s["claim_maturity_remaining_native"],0.)
        self.assertTrue(all(g["delayed_receipt_native"]>0 and g["receipt_settlement"]>g["settlement"] for w in self.late["rows"] for g in w["buckets"]))
        self.assertGreater(sum(w["bridge_proxy_gbp"] for w in self.late["rows"]),0.)
        self.assertEqual(sum(w["bridge_proxy_gbp"] for w in self.base["rows"]),0.)

    def test_future_weather_does_not_change_earlier_decisions(self):
        locs=["Cologne","Bonn"]
        d={l:synthetic(l) for l in locs}
        a=run_decision(locations=locs,datasets=d)
        b=deepcopy(d)
        for day in b["Bonn"]["rain"]:
            if day>="2024-01-01":b["Bonn"]["rain"][day]+=100
        c=run_decision(locations=locs,datasets=b)
        self.assertEqual([w for w in a["rows"] if w["start"]<"2023-12-01"],[w for w in c["rows"] if w["start"]<"2023-12-01"])
        self.assertEqual(a["frozen_volatility"],c["frozen_volatility"])

    def test_export(self):
        with tempfile.TemporaryDirectory() as t:
            export_decision(self.base,Path(t))
            for fname in ("decision_audit.csv","decision_trade_ledger.csv","decision_metrics.csv","maturity_buckets.csv","policy_timing.csv"):
                self.assertGreater((Path(t)/fname).stat().st_size,100)

if __name__=="__main__":unittest.main()
