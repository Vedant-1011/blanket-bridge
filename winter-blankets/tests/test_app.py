"""Run with:  python -m unittest discover tests"""
import json
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ.update(WEATHER="off", ADMIN_KEY="test-admin-key")
os.environ.pop("TABLE_NAME", None)
sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))
import app  # noqa: E402
from store import MemoryStore  # noqa: E402

ADMIN = {"x-admin-key": "test-admin-key"}


def call(method, path, body=None, headers=None):
    result = app.handler({"requestContext": {"http": {"method": method}}, "rawPath": path,
                          "headers": headers or {},
                          "body": json.dumps(body) if body is not None else None})
    return result["statusCode"], json.loads(result["body"])


class FlowTest(unittest.TestCase):
    def setUp(self):
        app.store = MemoryStore()
        who = {"phone": "9000000000", "city": "Pune", "item": "blanket"}
        self.donation = call("POST", "/donations",
                             {**who, "donor": "Asha", "quantity": 30, "address": "Kothrud"})[1]
        self.request = call("POST", "/requests",
                            {**who, "city": " pune ", "shelter": "Night Home",
                             "quantity": 40, "address": "Station Road"})[1]

    def accept(self, quantity=30, name="Ravi"):
        return call("POST", "/deliveries", {
            "donation_id": self.donation["id"], "request_id": self.request["id"],
            "quantity": quantity, "volunteer": name})

    def totals(self):
        return call("GET", "/admin", headers=ADMIN)[1]["totals"]

    def test_full_flow(self):
        match = call("GET", "/matches")[1][0]
        self.assertEqual(match["quantity"], 30)
        status, delivery = self.accept()
        self.assertEqual(status, 200)
        self.assertIn("Kothrud", delivery["pickup"])
        self.assertEqual(call("GET", "/matches")[1], [])
        token = {"x-delivery-token": delivery["token"]}
        url = f"/deliveries/{delivery['id']}/complete"
        self.assertEqual(call("POST", url, headers=token)[0], 200)
        self.assertEqual(call("POST", url, headers=token)[0], 409)  # not counted twice
        self.assertEqual(self.totals(), {"donated": 30, "requested": 40,
                                         "delivered": 30, "unclaimed_need": 10})

    def test_cancel_returns_stock(self):
        delivery = self.accept()[1]
        token = {"x-delivery-token": delivery["token"]}
        self.assertEqual(call("POST", f"/deliveries/{delivery['id']}/cancel", headers=token)[0], 200)
        self.assertEqual(call("GET", "/matches")[1][0]["quantity"], 30)
        self.assertEqual(self.totals()["unclaimed_need"], 40)

    def test_only_one_of_many_volunteers_wins(self):
        with ThreadPoolExecutor(10) as pool:
            codes = list(pool.map(lambda n: self.accept(name=f"v{n}")[0], range(20)))
        self.assertEqual((codes.count(200), codes.count(409)), (1, 19))

    def test_private_details_are_protected(self):
        public = json.dumps([call("GET", "/requests")[1], call("GET", "/matches")[1]])
        for secret in ("9000000000", "Kothrud", "Station Road"):
            self.assertNotIn(secret, public)
        delivery = self.accept()[1]
        self.assertEqual(call("GET", f"/deliveries/{delivery['id']}")[0], 403)
        self.assertEqual(call("POST", f"/deliveries/{delivery['id']}/complete")[0], 403)
        self.assertEqual(call("GET", "/admin")[0], 403)
        self.assertNotIn(delivery["token"], json.dumps(call("GET", "/admin", headers=ADMIN)[1]))

    def test_bad_input(self):
        for quantity in (0, -5, 501, "2.5", "abc", None, "²"):
            self.assertEqual(self.accept(quantity=quantity)[0], 400, quantity)
        self.assertEqual(call("POST", "/donations", {"item": "car"})[0], 400)
        self.assertEqual(call("GET", "/nothing")[0], 404)


if __name__ == "__main__":
    unittest.main()
