"""Automated tests for Budgetly database and HTTP API."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
from unittest.mock import patch

from backend.db import Database, ValidationError, normalize_stock_symbol
from backend.server import create_server


class BudgetlyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test.db"
        self.db = Database(db_path=self.db_path)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_real_wallet_carry_forward_and_entries(self) -> None:
        self.db.update_opening_balance(1000)
        # Month 1 received & expense
        self.db.add_money_received(500, "Uncle", "Birthday", "2026-11-10", "Gift")
        self.db.add_expense(350, "Dinner", "2026-11-12", "With friends")
        # Month 2 expense
        self.db.add_expense(150, "Metro", "2026-12-01", "")

        dec = self.db.get_dashboard(month="2026-12")
        # 1000 + 500 - 350 - 150 = 1000
        self.assertEqual(dec["wallet_balance"], 1000.0)
        self.assertEqual(dec["month_spend"], 150.0)
        self.assertEqual(dec["month_money_received"], 0.0)

        nov = self.db.get_dashboard(month="2026-11")
        # Wallet balance is always real carried-forward balance
        self.assertEqual(nov["wallet_balance"], 1000.0)
        self.assertEqual(nov["month_spend"], 350.0)
        self.assertEqual(nov["month_money_received"], 500.0)

    def test_pocket_money_auto_credit_no_duplicate(self) -> None:
        self.db.update_pocket_money_settings(amount=4000, day=1, enabled=True)
        # Auto-credit should have fired once for current month
        credits = self.db.list_pocket_money_credits()
        self.assertEqual(len(credits), 1)
        self.assertEqual(credits[0]["amount"], 4000.0)

        # Calling ensure_monthly_pocket_money again does not duplicate
        second = self.db.ensure_monthly_pocket_money()
        self.assertIsNone(second)
        self.assertEqual(len(self.db.list_pocket_money_credits()), 1)

        # Future month credits cleanly
        future = self.db.ensure_monthly_pocket_money(today=date(2099, 5, 15))
        self.assertIsNotNone(future)
        self.assertEqual(future["year_month"], "2099-05")

    def test_expense_and_stock_validation(self) -> None:
        with self.assertRaises(ValidationError):
            self.db.add_expense(-50, "Invalid", "2026-12-01")
        with self.assertRaises(ValidationError):
            self.db.add_expense(50, "", "2026-12-01")

        self.assertEqual(normalize_stock_symbol("reliance", "NSE"), ("RELIANCE", "NSE", "RELIANCE.NS"))
        self.assertEqual(normalize_stock_symbol("tcs.bo", "NSE"), ("TCS", "BSE", "TCS.BO"))

        stk = self.db.add_stock("INFY", "NSE", 5, 1500, "2026-11-20", "Long term")
        self.assertEqual(stk["yahoo_symbol"], "INFY.NS")
        self.assertEqual(stk["buy_date"], "2026-11-20")

    def test_http_api_end_to_end(self) -> None:
        server, _ = create_server(db_path=self.db_path, host="127.0.0.1", port=0)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def req(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
                data = json.dumps(body).encode("utf-8") if body is not None else None
                r = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=data,
                    method=method,
                    headers={"Content-Type": "application/json"},
                )
                try:
                    with opener.open(r, timeout=5) as resp:
                        return resp.status, json.loads(resp.read().decode("utf-8"))
                except urllib.error.HTTPError as exc:
                    raise AssertionError(f"HTTP {exc.code} on {method} {path}: {exc.read().decode('utf-8', 'ignore')}") from exc

            status, exp = req(
                "POST",
                "/api/expenses",
                {"amount": 250, "name": "Coffee & Snacks", "date": "2026-12-01", "notes": "Evening"},
            )
            self.assertEqual(status, 201)
            self.assertEqual(exp["name"], "Coffee & Snacks")

            status, rec = req(
                "POST",
                "/api/money-received",
                {"amount": 2000, "from_whom": "Grandma", "occasion": "Diwali", "date": "2026-12-01"},
            )
            self.assertEqual(status, 201)

            status, dash = req("GET", "/api/dashboard?month=2026-12")
            self.assertEqual(status, 200)
            self.assertEqual(dash["wallet_balance"], 1750.0)

            req("POST", "/api/stocks", {
                "symbol": "TCS",
                "exchange": "NSE",
                "quantity": 2,
                "buy_price": 4000,
                "buy_date": "2026-11-15",
                "notes": "SIP",
            })

            fake_quotes = {
                "TCS.NS": {
                    "ok": True,
                    "yahoo_symbol": "TCS.NS",
                    "company_name": "Tata Consultancy Services",
                    "live_price": 4200.0,
                    "prev_close": 4100.0,
                    "day_change": 100.0,
                    "day_change_pct": 2.44,
                    "currency": "INR",
                    "market_state": "CLOSED",
                    "error": None,
                }
            }
            with patch("backend.server.fetch_quotes_batch", return_value=fake_quotes):
                status, stocks = req("GET", "/api/stocks")
                self.assertEqual(status, 200)
                self.assertEqual(stocks["summary"]["total_invested"], 8000.0)
                self.assertEqual(stocks["summary"]["total_current_value"], 8400.0)
                self.assertEqual(stocks["summary"]["total_pnl"], 400.0)

            # Verify stock purchase did NOT deduct from wallet
            _, dash_after = req("GET", "/api/dashboard?month=2026-12")
            self.assertEqual(dash_after["wallet_balance"], 1750.0)

            # Verify static files, icons, manifest & exports
            for static_path in (
                "/",
                "/favicon.ico",
                "/manifest.webmanifest",
                "/static/icon.svg",
                "/static/icon-192.png",
                "/static/icon-512.png",
                "/static/styles.css",
                "/static/app.js",
                "/api/export/json",
                "/api/export/expenses.csv",
            ):
                with opener.open(f"http://127.0.0.1:{port}{static_path}", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertGreater(len(resp.read()), 10)

            # Verify edit and delete expense
            status, updated_exp = req(
                "PUT",
                f"/api/expenses/{exp['id']}",
                {"amount": 300, "name": "Coffee", "date": "2026-12-01", "notes": "Updated"},
            )
            self.assertEqual(status, 200)
            self.assertEqual(updated_exp["amount"], 300.0)
            status, del_res = req("DELETE", f"/api/expenses/{exp['id']}")
            self.assertEqual(status, 200)
            self.assertTrue(del_res["deleted"])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
