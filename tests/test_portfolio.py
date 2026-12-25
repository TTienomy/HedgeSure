import unittest
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from hedgesure.data import synthetic
from hedgesure.portfolio import run_portfolio, shared_fx, validate_book, STRATEGIES
from run import export_portfolio

class PortfolioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=run_portfolio()
        cls.mixed=run_portfolio(locations="Cologne,Paris,Miami,Houston",receivable_ratio=.10)
        cls.zero=run_portfolio(forward_fee_bps=0,ticket_fee_gbp=0,
                               contingent_points_bps=0,contingent_reservation_bps=0)
        cls.delay0=run_portfolio(settlement_delay_days=0)

    def test_pool_only_saves_fixed_tickets_without_receipts(self):
        r=self.base;m={x["id"]:x for x in r["metrics"]}
        self.assertEqual(r["test_n"],312)
        self.assertEqual(m["P1"]["ticket_count"]-m["P2"]["ticket_count"],2*312)
        self.assertAlmostEqual(m["P1"]["total"]-m["P2"]["total"],2*2*312,places=6)
        self.assertAlmostEqual(m["P1"]["fx_sd"],m["P2"]["fx_sd"],places=8)
        self.assertAlmostEqual(m["P1"]["turnover_gbp"],m["P2"]["turnover_gbp"],places=5)
        for w in self.zero["rows"]:
            self.assertAlmostEqual(w["strategies"]["P1"]["net_cost"],w["strategies"]["P2"]["net_cost"])
            self.assertAlmostEqual(w["strategies"]["P7"]["fx_residual"],0.,places=7)

    def test_native_currency_and_maturity_ledgers(self):
        r=self.mixed
        for w in r["rows"]:
            self.assertEqual({g["currency"] for g in w["groups"]},{"EUR","USD"})
            self.assertAlmostEqual(w["gross_claim_gbp"],sum(g["gross_claim_gbp"] for g in w["groups"]))
            for g in w["groups"]:
                self.assertAlmostEqual(g["net_liability_native"],g["gross_claim_native"]-g["booked_receipt_native"])
                for sid,s in g["results"].items():
                    for l in s["legs"]:
                        self.assertEqual(l["currency"],g["currency"])
                        self.assertEqual(l["settlement"],g["settlement"])
                        self.assertLess(l["quote_date"],l["settlement"])
                        self.assertAlmostEqual(l["gbp_turnover"],abs(l["signed_notional"])*l["spot"])

    def test_trade_and_cashflow_accounting(self):
        for r in (self.base,self.mixed):
            for w in r["rows"]:
                for sid,_ in STRATEGIES:
                    a=w["strategies"][sid];g=w["groups"]
                    self.assertAlmostEqual(a["net_cost"],w["gross_claim_gbp"]-w["booked_receipt_gbp"]-a["hedge_pnl"]+a["variable_fee"]+a["ticket_fee"]+a["premium"])
                    self.assertAlmostEqual(a["fx_residual"],a["net_cost"]-w["benchmark_gbp"])
                    self.assertEqual(a["ticket_count"],sum(len(x["results"][sid]["legs"]) for x in g))
                    for x in g:
                        self.assertAlmostEqual(x["results"][sid]["final_signed_notional"]+x["results"][sid]["remaining_net_native"],x["net_liability_native"])

    def test_receipt_netting_is_known_and_signed(self):
        r=self.mixed
        for w in r["rows"]:
            for g in w["groups"]:
                self.assertTrue(g["booked_receipt_native"]>0)
                s=g["results"]["P2"]
                self.assertAlmostEqual(s["initial_signed_notional"],g["initial_expected_claim_native"]-g["booked_receipt_native"])
                self.assertLessEqual(s["turnover_gbp"],g["results"]["P1"]["turnover_gbp"]+1e-8)
                if g["post_eligible"]:
                    self.assertAlmostEqual(g["results"]["P5"]["remaining_net_native"],0.,places=7)
        self.assertTrue(any(l["signed_notional"]<0 for w in r["rows"] for g in w["groups"] for l in g["results"]["P5"]["legs"] if l["phase"]=="post"))

    def test_no_post_forward_when_quote_at_settlement(self):
        for w in self.delay0["rows"]:
            for g in w["groups"]:
                self.assertFalse(g["post_eligible"])
                for sid in ("P3","P4","P5","P6"):
                    self.assertEqual(g["results"][sid]["post_trade_count"],0)
                self.assertAlmostEqual(g["results"]["P5"]["net_cost"],g["results"]["P2"]["net_cost"])
                self.assertAlmostEqual(g["results"]["P6"]["net_cost"],g["results"]["P0"]["net_cost"])

    def test_lookahead_and_common_fx(self):
        locs=["Cologne","Bonn"]
        d={l:synthetic(l) for l in locs}
        b=run_portfolio(locations=locs,datasets=d)
        e=deepcopy(d)
        for day in e["Bonn"]["rain"]:
            if day>="2024-01-01":e["Bonn"]["rain"][day]+=100
        o=run_portfolio(locations=locs,datasets=e)
        for a,c in zip(b["validation"],o["validation"]):
            self.assertEqual(a["threshold_mm"],c["threshold_mm"])
            self.assertEqual(a["train_probability"],c["train_probability"])
        self.assertEqual(b["currency_summary"][0]["training_optimal_signed_notional"],o["currency_summary"][0]["training_optimal_signed_notional"])
        self.assertEqual([x for x in b["rows"] if x["start"]<"2023-12-01"],[x for x in o["rows"] if x["start"]<"2023-12-01"])
        # conflicting real fixing is detected, not silently merged
        for l in locs:d[l]["source"]="real"
        with self.assertRaises(ValueError):shared_fx(d,"real")

    def test_heterogeneous_book_and_exports(self):
        book=[dict(id="A",location="Cologne",currency="EUR",limit=9000),dict(id="B",location="Cologne",currency="USD",limit=12000)]
        r=run_portfolio(book=book)
        self.assertEqual(len(r["currency_summary"]),2)
        self.assertTrue(all(x["correlation"]==1. for x in r["trigger_correlation"]))
        with tempfile.TemporaryDirectory() as t:
            export_portfolio(r,Path(t))
            out=json.loads((Path(t)/"portfolio_report.json").read_text())
            self.assertEqual(out["version"],"0.3")
            self.assertTrue((Path(t)/"trade_ledger.csv").stat().st_size>100)
            self.assertTrue((Path(t)/"pooling_comparison.csv").stat().st_size>100)
        with self.assertRaises(ValueError):validate_book([book[0],book[0]])

    def test_ticket_zero_has_no_pooling_cost_difference(self):
        r=run_portfolio(ticket_fee_gbp=0)
        comp=r["comparisons"][0]
        self.assertAlmostEqual(comp["cost_saving_gbp"],0.,places=6)
        self.assertAlmostEqual(comp["turnover_saving_gbp"],0.,places=6)
        self.assertAlmostEqual(comp["fx_sd_change"],0.,places=6)

if __name__=="__main__":unittest.main()
