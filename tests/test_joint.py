import unittest
from datetime import date,timedelta
from hedgesure.sponsor import SponsorFacility
from hedgesure.settlement import replay,prepare
from hedgesure.research import run_research,COST_KEYS
from test_settlement_routing import miniature,baseline,margins
from joint_frontier import summarize,pareto,comparisons,fee_boundaries

def ret(id,amount):
    return dict(id=id,cohort=id,currency="EUR",net=-amount)

class JointFundingTests(unittest.TestCase):
    def test_fifo_cap_and_tenor(self):
        d=date(2020,1,6);f=SponsorFacility(400,2,0)
        f.add(d,ret("a",300),300);self.assertEqual(f.promote(d),[])
        f.add(d+timedelta(days=1),ret("b",300),300)
        p=f.promote(d+timedelta(days=1))
        self.assertEqual([(x["id"],x["remaining"],x["reason"]) for x in p],[("a",200,"cap")])
        self.assertEqual(f.outstanding,400)
        p=f.promote(d+timedelta(days=2))
        self.assertEqual([(x["id"],x["remaining"],x["reason"]) for x in p],[("a",100,"tenor")])
        f.sweep(50);self.assertEqual(f.outstanding,250)
        p=f.promote(d+timedelta(days=3));self.assertEqual(p[0]["remaining"],250)
        self.assertEqual(f.outstanding,0)
    def test_zero_cap_reproduces_strict(self):
        p=miniature(1000.,800.,0);p["support"]={p["start"]:[ret("a",350),ret("b",200)]}
        cfg=baseline(bank_receipt_lag=3,stablecoin_fee_bps=10)
        for model in ("S0","S1","S2","S3","S4"):
            a,ad,*_=replay(p,cfg,model,margins(p),sponsor_policy="strict_due")
            b,bd,*_=replay(p,cfg,model,margins(p),sponsor_policy="bounded",sponsor_cap_gbp=0,sponsor_tenor_days=7)
            self.assertEqual(ad,bd)
            for k in ("total_economic_cost_gbp","days_any_shortfall","actual_capital_return_gbp","peak_drawn_credit_gbp","full_cycle_feasible"):
                self.assertEqual(a[k],b[k])
    def test_limit_and_expiry_arrears_without_phantom_funding(self):
        p=miniature();p["support"]={p["start"]:[ret("a",500)]}
        r,d,l,_=replay(p,baseline(),"S0",margins(p),sponsor_policy="bounded",sponsor_cap_gbp=400,sponsor_tenor_days=2)
        self.assertAlmostEqual(d[0]["optional_sponsor_balance_gbp"],400)
        self.assertAlmostEqual(d[0]["sponsor_return_arrears_gbp"],0)
        self.assertAlmostEqual(d[2]["sponsor_return_arrears_gbp"],200)
        self.assertAlmostEqual(d[2]["optional_sponsor_balance_gbp"],0)
        self.assertFalse(r["full_cycle_feasible"])
        self.assertEqual(r["peak_joint_funding_usage_gbp"],max(x["joint_funding_usage_gbp"] for x in d))
        self.assertAlmostEqual(sum(e["cash_delta_gbp"] for e in l),d[-1]["closing_balance_gbp"])
        self.assertAlmostEqual(r["actual_capital_return_gbp"]+r["ending_deferred_capital_return_gbp"],500)
        self.assertTrue(all(x["optional_sponsor_balance_gbp"]<=400+1e-8 for x in d))
    def test_sponsor_fee_cost_and_zero_tenor(self):
        p=miniature();r,d,l,_=replay(p,baseline(),"S0",margins(p),sponsor_policy="bounded",sponsor_cap_gbp=1000,sponsor_tenor_days=0,sponsor_commitment_rate=.01)
        fee=len(d)*1000*.01/365
        self.assertAlmostEqual(r["sponsor_commitment_fee_gbp"],fee)
        self.assertAlmostEqual(r["total_economic_cost_gbp"],fee)
        self.assertAlmostEqual(sum(e["cash_delta_gbp"] for e in l),100-fee)
        self.assertEqual(r["combined_committed_capacity_gbp"],1200)
    def test_invalid_terms(self):
        for args in [(-1,7,0),(1,-1,0),(1,3,1.5),(1,1.5,0),(float("nan"),7,0)]:
            with self.assertRaises(ValueError):SponsorFacility(*args)
    def test_realistic_joint_periods_and_frontier(self):
        r=run_research(prepared=prepare(),settlement_config={"bank_receipt_lag":3,"credit_limit_gbp":6000},
            sponsor_policy="bounded",sponsor_cap_gbp=2500,sponsor_tenor_days=7,sponsor_commitment_rate=.01)
        for m in r["metrics"]:
            self.assertAlmostEqual(sum(x["settlement_incremental_cost_gbp"] for x in r["periods"] if x["strategy"]==m["id"]),sum(m[k] for k in COST_KEYS),places=5)
            self.assertLessEqual(m["peak_optional_sponsor_balance_gbp"],2500+1e-7)
            self.assertEqual(m["combined_committed_capacity_gbp"],8500)
            if m["full_cycle_feasible"]:self.assertEqual(m["days_total_sponsor_balance_above_cap"],0)
        rows=[dict(m,source="demo",haircut_mode="scenario",depeg_source="",depeg_sha256="",bank_receipt_lag=3,stablecoin_fee_bps=10,credit_limit_gbp=6000) for m in r["metrics"]]
        summary=summarize(rows);c=comparisons(summary);self.assertEqual(len(summary),5);self.assertEqual(len(c),4)
        self.assertTrue(all(m["full_cycle_feasible"] for m in pareto(rows)))
        self.assertEqual(len(fee_boundaries(c)),4)
        # A strictly worse same-policy point can never survive the Pareto filter.
        if any(m["full_cycle_feasible"] for m in rows):
            x=next(m for m in rows if m["full_cycle_feasible"]);w=dict(x,credit_limit_gbp=7000,total_economic_cost_gbp=x["total_economic_cost_gbp"]+100)
            self.assertNotIn(w,pareto(rows+[w]))

    def test_upper_tail_floor_excludes_isolated_feasible_line(self):
        rows=[]
        for line,ok in [(3500,False),(3750,True),(4000,False),(5000,False),(5250,True),(6000,True)]:
            rows.append(dict(source="demo",haircut_mode="scenario",depeg_source="",depeg_sha256="",bank_receipt_lag=3,stablecoin_fee_bps=10,
                sponsor_cap_gbp=0,sponsor_tenor_days=7,sponsor_commitment_rate=.01,id="S3",
                credit_limit_gbp=line,full_cycle_feasible=ok,total_economic_cost_gbp=100+line,
                decision_cost_gbp=100,combined_committed_capacity_gbp=line,peak_drawn_credit_gbp=line,
                peak_deferred_capital_return_gbp=0,peak_joint_funding_usage_gbp=line,commitment_fees_gbp=1,
                sponsor_commitment_fee_gbp=0,capital_cost_gbp=1,stablecoin_count=1))
        a=summarize(rows)[0]
        self.assertEqual(a["minimum_tested_bank_line_gbp"],3750)
        self.assertEqual(a["minimum_tested_upper_tail_feasible_line_gbp"],5250)
        self.assertEqual(a["adjacent_feasibility_reversals"],1)
