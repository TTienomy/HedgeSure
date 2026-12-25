import unittest
from collections import defaultdict
from datetime import date
from pathlib import Path
import tempfile
from hedgesure.data import synthetic
from hedgesure.treasury import run_treasury, scenario_terms, business_posting, replay, collateral_changes
from run import export_treasury

class TreasuryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config=dict(source="demo",receipt_delay_days=7,matched_receipt_share=.5)
        cls.terms=dict(opening_buffer_gbp=1000.,weekly_budget_gbp=0.,credit_limit_gbp=10000.)
        cls.result=run_treasury(cls.config,cls.terms)

    def test_six_strategies_and_equal_calendar(self):
        r=self.result
        self.assertEqual(r["version"],"0.5")
        self.assertEqual([m["id"] for m in r["metrics"]],["T0","T1","T2","T3","T4","T5"])
        dates=defaultdict(list)
        for x in r["daily"]: dates[x["strategy"]].append(x["date"])
        self.assertEqual(len({tuple(x) for x in dates.values()}),1)
        self.assertEqual(len({m["decision_cost_gbp"] for m in r["metrics"][2:]}),1)
        self.assertTrue(all(m["cohorts"]==310 for m in r["metrics"]))

    def test_ledger_reconciles_and_financing_costs(self):
        for m in self.result["metrics"]:
            ledger=[e for e in self.result["ledger"] if e["strategy"]==m["id"]]
            day=[d for d in self.result["daily"] if d["strategy"]==m["id"]]
            self.assertAlmostEqual(sum(e["amount_gbp"] for e in ledger),day[-1]["closing_balance_gbp"],places=5)
            self.assertAlmostEqual(sum(e["amount_gbp"] for e in ledger if e["category"]=="collateral"),0.,places=6)
            self.assertAlmostEqual(day[-1]["collateral_gbp"],0.,places=6)
            self.assertAlmostEqual(m["total_economic_cost_gbp"],sum(m[k] for k in ("decision_cost_gbp","rail_fee_gbp","rail_haircut_gbp","borrowing_interest_gbp","intraday_fee_gbp","buffer_capital_cost_gbp")),places=6)
            for x in day:
                self.assertAlmostEqual(x["closing_balance_gbp"],x["opening_balance_gbp"]+x["operating_budget_gbp"]+x["reserve_transfer_gbp"]+x["gross_credit_gbp"]-x["gross_debit_gbp"]-x["interest_gbp"]-x["intraday_fee_gbp"],places=6)
        self.assertEqual(self.result["metrics"][0]["peak_collateral_gbp"],0.)

    def test_receipts_never_before_due_and_rail_only_usd(self):
        ledger=self.result["ledger"]
        receipts=[e for e in ledger if e["category"]=="receipt"]
        self.assertTrue(receipts)
        for e in receipts:
            self.assertGreaterEqual(e["date"],e["contractual_date"])
            expected=e["date"]==e["contractual_date"]
            if e["strategy"]=="T5" and e["currency"]=="USD":
                self.assertTrue(expected);self.assertEqual(e["rail"],"USD_stablecoin_scenario")
            else:
                self.assertFalse(expected);self.assertEqual(e["rail"],"bank_scenario")
        self.assertTrue(all(e["strategy"]=="T5" and e["currency"]=="USD" for e in ledger if e["category"]=="stablecoin_fee"))
        self.assertEqual(business_posting(date(2024,1,5),1),date(2024,1,8))

    def test_pooling_cannot_raise_intraday_funding_for_same_funded_balance(self):
        r=self.result
        a,b=r["metrics"][3:5]
        self.assertLessEqual(b["peak_funding_need_gbp"],a["peak_funding_need_gbp"]+1e-7)
        self.assertLessEqual(b["intraday_fee_gbp"],a["intraday_fee_gbp"]+1e-7)
        a_rows=[x for x in r["daily"] if x["strategy"]=="T3"]
        b_rows=[x for x in r["daily"] if x["strategy"]=="T4"]
        for a,b in zip(a_rows,b_rows):
            self.assertEqual(a["reserve_allocation_gbp"],b["reserve_allocation_gbp"])
            self.assertLessEqual(b["peak_funding_need_gbp"],a["peak_funding_need_gbp"]+1e-7)

    def test_when_rail_lag_and_fees_zero_t4_and_t5_identical(self):
        r=run_treasury(self.config,dict(self.terms,bank_receipt_lag=0,stablecoin_fee_bps=0.,stablecoin_haircut_bps=0.))
        a,b=r["metrics"][4:6]
        for k in a:
            if k not in ("id","name"):self.assertAlmostEqual(a[k],b[k],places=7) if isinstance(a[k],(float,int)) else self.assertEqual(a[k],b[k])

    def test_zero_margin_no_collateral(self):
        r=run_treasury(self.config,dict(self.terms,initial_margin_rate=0.,variation_margin=False))
        self.assertTrue(all(m["peak_collateral_gbp"]==0. for m in r["metrics"]))

    def test_reserve_uses_only_past_data_and_netted_invariants(self):
        from datetime import timedelta
        from copy import deepcopy
        start=date(2020,1,1);end=start+timedelta(days=60)
        budgets={start+timedelta(days=i):1 for i in range(0,60,7)}
        events={start+timedelta(days=i):[dict(category="claim",amount_gbp=-1000.,cohort="",currency="GBP")] for i in range(0,60,5)}
        cfg=scenario_terms(dict(opening_buffer_gbp=100.,weekly_budget_gbp=0.,buffer_cap_gbp=10000.))
        a,_,_=replay(events,[],budgets,{}, {},cfg,start,end,True,False)
        changed=deepcopy(events);cutoff=start+timedelta(days=35)
        changed[cutoff]=[dict(category="claim",amount_gbp=-100000.,cohort="",currency="GBP")]
        b,_,_=replay(changed,[],budgets,{}, {},cfg,start,end,True,False)
        self.assertEqual([x for x in a if x["date"]<cutoff.isoformat()],[x for x in b if x["date"]<cutoff.isoformat()])
        self.assertEqual(a[35]["reserve_allocation_gbp"],b[35]["reserve_allocation_gbp"])

    def test_credit_limit_is_flag_not_truncation(self):
        m=self.result["metrics"][2]
        self.assertGreater(m["peak_funding_need_gbp"],self.terms["credit_limit_gbp"])
        self.assertGreater(m["days_line_exceeded"],0)
        self.assertAlmostEqual(m["peak_line_excess_gbp"],m["peak_funding_need_gbp"]-self.terms["credit_limit_gbp"])

    def test_invalid_inputs_and_export(self):
        with self.assertRaises(ValueError):scenario_terms({"stablecoin_fee_bps":10001.})
        with self.assertRaises(ValueError):scenario_terms({"buffer_cap_gbp":1.})
        with self.assertRaises(ValueError):scenario_terms({"bank_receipt_lag":1.5})
        with self.assertRaises(ValueError):run_treasury({"unknown":1})
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory);export_treasury(self.result,p)
            for n in ("metrics.csv","comparisons.csv","daily.csv","ledger.csv","report.json"):
                self.assertGreater((p/("treasury_"+n)).stat().st_size,100)
