import json
import threading
import unittest
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from run import Handler

class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.url=f"http://127.0.0.1:{cls.server.server_address[1]}"
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.thread.join();cls.server.server_close()
    def post(self,endpoint,payload):
        req=urllib.request.Request(self.url+endpoint,data=json.dumps(payload).encode(),
                                   headers={"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=10) as r:
            return json.load(r)
    def test_home_and_backtest(self):
        with urllib.request.urlopen(self.url,timeout=10) as r:
            self.assertIn(b"HedgeSure",r.read())
        report=self.post("/api/backtest",{"source":"demo","location":"Cologne"})
        self.assertEqual(report["source"],"demo")
        self.assertEqual(len(report["metrics"]),10)
        self.assertEqual(len(report["replay"]["cases"]),6)
    def test_missing_real_error(self):
        with patch("hedgesure.data.Path.exists",return_value=False):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                self.post("/api/backtest",{"source":"real"})
            self.assertEqual(cm.exception.code,400)
    def test_failover(self):
        result=self.post("/api/settlement",{"claim":10000,"gbp_per_eur":.85,"depeg_pct":2})
        self.assertEqual(result["chosen"],"Fiat fallback")

    def test_portfolio_route(self):
        with urllib.request.urlopen(self.url+"/portfolio.html",timeout=10) as r:
            self.assertIn(b"Portfolio treasury",r.read())
        result=self.post("/api/portfolio",{"source":"demo","locations":["Cologne","Bonn"]})
        self.assertEqual(result["version"],"0.3")
        self.assertEqual(result["test_n"],312)
        self.assertEqual(len(result["metrics"]),9)
        self.assertEqual(len(result["book"]),2)

    def test_decision_route(self):
        with urllib.request.urlopen(self.url+"/decision.html",timeout=10) as r:
            self.assertIn(b"Treasury decision engine",r.read())
        result=self.post("/api/decision",{"source":"demo","locations":["Cologne","Bonn"]})
        self.assertEqual(result["version"],"0.4")
        self.assertEqual(len(result["metrics"]),7)
        self.assertTrue(result["audits"])

    def test_treasury_route(self):
        with urllib.request.urlopen(self.url+"/treasury.html",timeout=10) as r:
            self.assertIn(b"Treasury &amp; liquidity engine",r.read())
        result=self.post("/api/treasury",{"decision":{"source":"demo","locations":["Cologne","Bonn"]},"treasury":{"weekly_budget_gbp":0.}})
        self.assertEqual(result["version"],"0.5")
        self.assertEqual(len(result["metrics"]),6)
        self.assertTrue(result["daily"])
        self.assertNotIn("ledger",result)

    def test_settlement_routing_route(self):
        with urllib.request.urlopen(self.url+"/routing.html",timeout=10) as r:
            self.assertIn(b"Settlement routing",r.read())
        r=self.post("/api/settlement-routing",{"decision":{"source":"demo","locations":["Cologne","Miami"]},"settlement":{"credit_limit_gbp":1000.}})
        self.assertEqual(r["version"],"0.6")
        self.assertEqual(len(r["metrics"]),4)
        self.assertIn("routing",r)
        self.assertNotIn("ledger",r)

    def test_optimization_route(self):
        with urllib.request.urlopen(self.url+"/optimization.html",timeout=10) as r:
            self.assertIn(b"Routing research",r.read())
        r=self.post("/api/optimization",{"decision":{"source":"demo","locations":["Cologne","Miami"]},"settlement":{"credit_limit_gbp":2500.},"sponsor_policy":"strict_due"})
        self.assertEqual(r["version"],"0.7")
        self.assertEqual(len(r["metrics"]),5)
        self.assertTrue(r["periods"])
        self.assertNotIn("ledger",r)

    def test_joint_route(self):
        with urllib.request.urlopen(self.url+"/joint.html",timeout=10) as r:
            self.assertIn(b"Joint funding research",r.read())
        r=self.post("/api/joint-funding",{"decision":{"source":"demo","locations":["Cologne","Miami"]},"settlement":{"credit_limit_gbp":5000.},"sponsor_cap_gbp":2500,"sponsor_tenor_days":7,"sponsor_commitment_rate":.01})
        self.assertEqual(r["version"],"0.8")
        self.assertEqual(len(r["metrics"]),5)
        self.assertEqual(r["metrics"][0]["combined_committed_capacity_gbp"],7500)
