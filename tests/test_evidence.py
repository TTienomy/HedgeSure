import csv
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.request import urlopen

from evidence_bundle import build, DATA, FILES
from run import Handler


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload=build()

    def test_summary_matches_snapshot(self):
        self.assertEqual(self.payload,json.loads((DATA/"snapshot.json").read_text()))
        self.assertEqual(len(self.payload["oos_cases"]),32)
        self.assertEqual(sum(x["all_three_feasible"] for x in self.payload["oos_cases"]),12)
        self.assertEqual(len(self.payload["development_cases"]),132)

    def test_primary_failure_never_encoded_as_saving(self):
        p=next(x for x in self.payload["oos_comparison"] if x["primary"])
        self.assertFalse(p["both_feasible"])
        self.assertIsNone(p["conditional_worst_cost_saving_gbp"])
        self.assertIsNone(p["conditional_credit_reduction_gbp"])
        self.assertEqual(p["benchmark_max_shortfall_days"],3)
        self.assertEqual(p["candidate_max_shortfall_days"],3)

    def test_inconsistent_comparison_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)
            for name in FILES:shutil.copyfile(DATA/name,dest/name)
            f=dest/"oos_comparison.csv"
            with f.open(newline="") as reader:
                rows=list(csv.DictReader(reader))
            rows[0]["conditional_credit_reduction_gbp"]="1375"
            with f.open("w",newline="") as writer:
                w=csv.DictWriter(writer,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
            with self.assertRaisesRegex(ValueError,"Comparison row mismatch"):build(dest)

    def test_workspace_http(self):
        server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        url="http://127.0.0.1:"+str(server.server_address[1])+"/"
        try:
            with urlopen(url) as f:self.assertIn(b"Liquidity risk overview",f.read())
            with urlopen(url+"evidence-data/snapshot.json") as f:self.assertEqual(json.load(f),self.payload)
            for page in ("risk-lab.html","portfolio.html","decision.html","treasury.html","routing.html","optimization.html","joint.html"):
                with urlopen(url+page) as f:self.assertEqual(f.status,200)
        finally:
            server.shutdown();thread.join();server.server_close()
