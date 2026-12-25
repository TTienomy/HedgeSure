import unittest
from datetime import date,timedelta
from collections import defaultdict
from pathlib import Path
import tempfile
from hedgesure.settlement import terms,prepare,replay,run_settlement,routing_estimate,haircut_draw
from run import export_routing

def miniature(claim=0.,receipt=0.,receipt_day=1):
    start=date(2020,1,6);end=start+timedelta(days=12)
    ev=defaultdict(list);rec=defaultdict(list)
    if claim:ev[start].append(dict(category="claim",amount=-claim,cohort="c",currency="USD",id="claim"))
    if receipt:rec[start+timedelta(days=receipt_day)].append(dict(id="rcpt",cohort="c",currency="USD",amount=receipt))
    return dict(start=start,end=end,events=ev,receipts=rec,budgets={},support={},r=dict(test_n=1),
        decision_cost=claim-receipt,trades=[],fx={})
def baseline(**kw):
    return terms(dict(dict(opening_cash_gbp=100.,weekly_allowance_gbp=0.,credit_limit_gbp=200.,
        borrowing_rate=0.,capital_rate=0.,commitment_rate=0.,late_claim_rate=0.,initial_margin_rate=0.,
        variation_margin=False,bank_receipt_lag=0,stablecoin_fee_bps=0.),**kw))
def margins(p):
    return {p["start"]+timedelta(days=i):{} for i in range((p["end"]-p["start"]).days+1)}

class SettlementRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=prepare(dict(receipt_delay_days=7,matched_receipt_share=.5))
        cls.r=run_settlement(prepared=cls.p,settlement_config=dict(credit_limit_gbp=1000.,bank_receipt_lag=3))

    def test_hard_credit_queue_and_late_claim_accounting(self):
        p=miniature(1000.,800.,1)
        m,d,l,a=replay(p,baseline(),"S0",margins(p))
        self.assertAlmostEqual(d[0]["drawn_credit_gbp"],200.)
        self.assertAlmostEqual(d[0]["claim_arrears_gbp"],700.)
        self.assertAlmostEqual(d[1]["claim_arrears_gbp"],0.)
        self.assertAlmostEqual(m["claim_delayed_gbp"],700.)
        self.assertEqual(m["days_claim_arrears"],1)
        self.assertAlmostEqual(m["claim_on_time_amount_share"],.3)
        self.assertEqual(m["ending_claim_arrears_gbp"],0.)
        self.assertFalse(m["feasible_all_contracts"])
        self.assertAlmostEqual(m["total_economic_cost_gbp"],200.)
        self.assertAlmostEqual(sum(x["cash_delta_gbp"] for x in l),d[-1]["closing_balance_gbp"])

    def test_margin_never_releases_unposted_money(self):
        p=miniature();margin=margins(p);margin[p["start"]]={"trade":1000.};margin[p["start"]+timedelta(days=1)]={"trade":0.}
        m,d,l,a=replay(p,baseline(),"S0",margin)
        self.assertAlmostEqual(d[0]["posted_margin_gbp"],300.)
        self.assertAlmostEqual(d[0]["margin_shortfall_gbp"],700.)
        self.assertAlmostEqual(sum(x["cash_delta_gbp"] for x in l if x["category"]=="margin_release"),300.)
        self.assertAlmostEqual(d[1]["closing_balance_gbp"],100.)
        self.assertFalse(m["feasible_claims_and_hedges"])

    def test_sponsor_return_cannot_draw_credit(self):
        p=miniature();p["support"]={p["start"]:[dict(id="c",cohort="c",currency="EUR",net=-1000.)]}
        m,d,l,a=replay(p,baseline(),"S0",margins(p))
        self.assertEqual(m["peak_drawn_credit_gbp"],0.)
        self.assertEqual(m["ending_deferred_capital_return_gbp"],1000.)
        self.assertTrue(m["feasible_all_contracts"])
        self.assertFalse(m["full_cycle_feasible"])
        self.assertEqual(m["structural_gap_before_financing_gbp"],1000.)

    def test_adaptive_rule_and_no_future_haircut_leak(self):
        cfg=baseline(late_claim_rate=.5,bank_receipt_lag=3,stablecoin_fee_bps=1.)
        self.assertTrue(routing_estimate(100.,1000.,1000.,500.,3,cfg)["choose_stable"])
        self.assertFalse(routing_estimate(10000.,1000.,1000.,500.,3,cfg)["choose_stable"])
        self.assertFalse(routing_estimate(100.,1000.,1000.,500.,0,cfg)["choose_stable"])
        p=miniature(1000.,800.,0);m,d,l,a=replay(p,cfg,"S2",margins(p))
        self.assertEqual(a[0]["selected_rail"],"stablecoin")
        self.assertEqual(a[0]["observed_balance_before_routing_gbp"],100.)
        self.assertLess(m["claim_delayed_gbp"],1.)
        # Actual shock is not used in the evaluation; seed changes only draw.
        cfg2=dict(cfg,haircut_probability=.01,haircut_seed=1)
        cfg3=dict(cfg2,haircut_seed=2)
        self.assertEqual(routing_estimate(100.,1000.,1000.,500.,3,cfg2),routing_estimate(100.,1000.,1000.,500.,3,cfg3))
        self.assertEqual(haircut_draw("r",dict(cfg,haircut_probability=1.)),cfg["haircut_severity_bps"])

    def test_feasibility_first_routes_for_margin_shortfall_even_when_costlier(self):
        cfg=baseline(bank_receipt_lag=1,stablecoin_fee_bps=10.)
        e=routing_estimate(100.,0.,1000.,500.,1,cfg)
        self.assertFalse(e["choose_stable"])
        self.assertTrue(e["choose_stable_feasibility"])
        p=miniature(0.,500.,0);margin=margins(p)
        margin[p["start"]]={"trade":1000.}
        margin[p["start"]+timedelta(days=1)]={"trade":0.}
        a,_,_,ra=replay(p,cfg,"S2",margin)
        b,_,_,rb=replay(p,cfg,"S3",margin)
        self.assertEqual(ra[0]["selected_rail"],"bank")
        self.assertEqual(rb[0]["selected_rail"],"stablecoin")
        self.assertLess(b["peak_margin_shortfall_gbp"],a["peak_margin_shortfall_gbp"])

    def test_late_receipts_not_advanced_before_contract_maturity(self):
        p=miniature(1000.,800.,2)
        result,d,l,a=replay(p,baseline(bank_receipt_lag=3),"S1",margins(p))
        self.assertEqual(a[0]["date"],(p["start"]+timedelta(days=2)).isoformat())
        self.assertEqual(a[0]["posting_date"],a[0]["date"])
        self.assertTrue(all(e["date"]>=e["contractual_date"] for e in l if e["category"].startswith("receipt_")))
        self.assertAlmostEqual(d[0]["claim_arrears_gbp"],700.)

    def test_zero_lag_equal_fees_same_cost_and_shortfall(self):
        r=run_settlement(prepared=self.p,settlement_config=dict(bank_receipt_lag=0,stablecoin_fee_bps=0.,bank_fee_bps=0.),include_details=False)
        a,b,c,d=r["metrics"]
        for key in ("total_economic_cost_gbp","peak_drawn_credit_gbp","claim_delayed_gbp","days_any_shortfall","ending_cash_gbp"):
            self.assertAlmostEqual(a[key],b[key],places=6);self.assertAlmostEqual(a[key],c[key],places=6);self.assertAlmostEqual(a[key],d[key],places=6)
        self.assertEqual(c["stablecoin_count"],0);self.assertEqual(d["stablecoin_count"],0)

    def test_realistic_replay_common_terms_credit_and_costs(self):
        r=self.r
        self.assertEqual(r["version"],"0.6");self.assertEqual(r["test_n"],310)
        self.assertEqual(len(r["metrics"]),4);self.assertEqual(len(r["comparisons"]),5)
        self.assertEqual(len({m["decision_cost_gbp"] for m in r["metrics"]}),1)
        self.assertEqual(len({m["sponsor_support_gbp"] for m in r["metrics"]}),1)
        self.assertEqual(len({m["structural_gap_before_financing_gbp"] for m in r["metrics"]}),1)
        for m in r["metrics"]:
            self.assertLessEqual(m["peak_drawn_credit_gbp"],1000.00001)
            self.assertAlmostEqual(m["total_economic_cost_gbp"],sum(m[k] for k in ("decision_cost_gbp","rail_fees_gbp","realized_haircut_loss_gbp","borrowing_interest_gbp","commitment_fees_gbp","capital_cost_gbp","claim_delay_cost_gbp")),places=5)
            ledger=[e for e in r["ledger"] if e["strategy"]==m["id"]]
            self.assertAlmostEqual(sum(e["cash_delta_gbp"] for e in ledger),m["ending_cash_gbp"]-m["ending_drawn_credit_gbp"],places=5)
            self.assertAlmostEqual(sum(e["cash_delta_gbp"] for e in ledger if e["category"] in ("margin_post","margin_release")),0.,places=6)
        self.assertTrue(all(e["posting_date"]>=e["date"] for e in r["routing"]))
        self.assertTrue(all(e["selected_rail"]=="bank" for e in r["routing"] if e["strategy"]=="S0"))
        self.assertTrue(all(e["selected_rail"]=="stablecoin" for e in r["routing"] if e["strategy"]=="S1"))
        self.assertTrue(all(e["choose_stable"]==(e["selected_rail"]=="stablecoin") for e in r["routing"] if e["strategy"]=="S2"))
        self.assertTrue(all(e["choose_stable_feasibility"]==(e["selected_rail"]=="stablecoin") for e in r["routing"] if e["strategy"]=="S3"))

    def test_funding_and_term_validation(self):
        for x in ({"support_ratio":1.1},{"haircut_probability":1.1},{"credit_limit_gbp":-1.},{"bank_receipt_lag":6},{"new":1}):
            with self.assertRaises(ValueError):terms(x)
        m=run_settlement(prepared=self.p,settlement_config=dict(support_ratio=.9),include_details=False)["metrics"][0]
        self.assertGreater(m["unfunded_support_target_gbp"],0.)
        self.assertGreater(m["structural_gap_before_financing_gbp"],self.r["metrics"][0]["structural_gap_before_financing_gbp"])

    def test_export(self):
        with tempfile.TemporaryDirectory() as t:
            out=Path(t);export_routing(self.r,out)
            for n in ("metrics.csv","comparisons.csv","daily.csv","ledger.csv","routing.csv","report.json"):
                self.assertGreater((out/("settlement_"+n)).stat().st_size,100)
