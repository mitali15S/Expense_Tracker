"""HTTP API and static web server for Budgetly."""

from __future__ import annotations

import json
import mimetypes
import re
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from backend.db import Database, ValidationError, normalize_stock_symbol
from backend.stocks import fetch_quote, fetch_quotes_batch, search_indian_stocks

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def _enrich_stocks_payload(db: Database, force_refresh: bool = False) -> dict[str, Any]:
    """Combine stored holdings with live NSE/BSE quotes and compute portfolio totals."""
    holdings = db.list_stocks()
    unique_symbols = [h["yahoo_symbol"] for h in holdings]
    quotes = fetch_quotes_batch(unique_symbols, force_refresh=force_refresh)

    enriched: list[dict[str, Any]] = []
    total_invested = 0.0
    total_current = 0.0
    total_day_change = 0.0
    total_prev_close_val = 0.0
    live_count = 0
    error_count = 0

    for item in holdings:
        qty = float(item["quantity"])
        buy_price = float(item["buy_price"])
        invested = round(qty * buy_price, 2)
        total_invested += invested

        quote = quotes.get(item["yahoo_symbol"]) or {}
        if quote.get("ok") and quote.get("live_price") is not None:
            live_count += 1
            live_price = float(quote["live_price"])
            prev_close = float(quote.get("prev_close") or live_price)
            day_change_share = float(quote.get("day_change") or 0.0)
            day_change_pct = float(quote.get("day_change_pct") or 0.0)

            current_val = round(qty * live_price, 2)
            pnl = round(current_val - invested, 2)
            pnl_pct = round((pnl / invested) * 100, 2) if invested > 0 else 0.0
            day_pnl = round(qty * day_change_share, 2)

            total_current += current_val
            total_day_change += day_pnl
            total_prev_close_val += qty * prev_close

            comp_name = quote.get("company_name") or item["company_name"] or item["symbol"]
            if not item["company_name"] and quote.get("company_name"):
                db.update_stock_company_name(item["yahoo_symbol"], quote["company_name"])
        else:
            error_count += 1
            live_price = None
            day_change_share = None
            day_change_pct = None
            current_val = invested
            pnl = None
            pnl_pct = None
            day_pnl = None
            comp_name = item["company_name"] or item["symbol"]
            total_current += invested

        enriched.append(
            {
                **item,
                "company_name": comp_name,
                "invested": invested,
                "live_price": live_price,
                "current_value": current_val if live_price is not None else None,
                "pnl": pnl,
                "pnl_pct": pnl_pct,
                "day_change": day_change_share,
                "day_change_pct": day_change_pct,
                "day_pnl": day_pnl,
                "market_state": quote.get("market_state") or "",
                "quote_error": quote.get("error"),
            }
        )

    total_invested = round(total_invested, 2)
    total_current = round(total_current, 2)
    total_pnl = round(total_current - total_invested, 2)
    total_pnl_pct = round((total_pnl / total_invested) * 100, 2) if total_invested > 0 else 0.0
    total_day_change = round(total_day_change, 2)
    total_day_change_pct = (
        round((total_day_change / total_prev_close_val) * 100, 2)
        if total_prev_close_val > 0
        else 0.0
    )

    return {
        "holdings": enriched,
        "summary": {
            "count": len(enriched),
            "total_invested": total_invested,
            "total_current_value": total_current,
            "total_pnl": total_pnl,
            "total_pnl_pct": total_pnl_pct,
            "total_day_change": total_day_change,
            "total_day_change_pct": total_day_change_pct,
            "live_count": live_count,
            "error_count": error_count,
            "last_updated": datetime.now().strftime("%d %b %Y, %I:%M:%S %p"),
        },
    }


def make_handler(db: Database, static_dir: Path = STATIC_DIR):
    """Build a request handler class bound to the provided Database instance."""

    class BudgetlyHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Keep terminal output clean; errors still print explicitly if needed.
            return

        def _send_bytes(
            self, status: int, content_type: str, data: bytes, extra_headers: dict[str, str] | None = None
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for key, val in extra_headers.items():
                    self.send_header(key, val)
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, status: int, payload: Any) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, "application/json; charset=utf-8", raw)

        def _read_json_body(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as exc:
                raise ValidationError("Invalid Content-Length.") from exc
            if length <= 0:
                return {}
            if length > 2_000_000:
                raise ValidationError("Request payload too large.")
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                raise ValidationError("Invalid JSON request body.") from exc
            if not isinstance(data, dict):
                raise ValidationError("JSON body must be an object.")
            return data

        def _serve_static(self, rel_path: str) -> None:
            target = (static_dir / rel_path).resolve()
            if not str(target).startswith(str(static_dir.resolve())) or not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found."})
                return
            mime, _ = mimetypes.guess_type(str(target))
            ctype = mime or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype = f"{ctype}; charset=utf-8"
            if target.name.endswith(".webmanifest"):
                ctype = "application/manifest+json; charset=utf-8"
            self._send_bytes(HTTPStatus.OK, ctype, target.read_bytes())

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            try:
                if path == "/" or path == "/index.html":
                    self._serve_static("index.html")
                    return
                if path == "/favicon.ico":
                    self._serve_static("favicon.ico")
                    return
                if path == "/manifest.webmanifest":
                    self._serve_static("manifest.webmanifest")
                    return
                if path.startswith("/static/"):
                    self._serve_static(path[len("/static/"):])
                    return

                if path == "/api/dashboard":
                    month = qs.get("month", [None])[0]
                    self._send_json(HTTPStatus.OK, db.get_dashboard(month=month))
                    return

                if path == "/api/expenses":
                    items = db.list_expenses(
                        month=qs.get("month", [None])[0],
                        search=qs.get("search", [None])[0],
                        date_from=qs.get("date_from", [None])[0],
                        date_to=qs.get("date_to", [None])[0],
                        sort=qs.get("sort", ["date_desc"])[0],
                    )
                    total = round(sum(float(i["amount"]) for i in items), 2)
                    self._send_json(HTTPStatus.OK, {"items": items, "total": total, "count": len(items)})
                    return

                if path == "/api/money-received":
                    items = db.list_money_received(
                        month=qs.get("month", [None])[0],
                        search=qs.get("search", [None])[0],
                    )
                    total = round(sum(float(i["amount"]) for i in items), 2)
                    self._send_json(HTTPStatus.OK, {"items": items, "total": total, "count": len(items)})
                    return

                if path == "/api/pocket-money/credits":
                    items = db.list_pocket_money_credits()
                    self._send_json(HTTPStatus.OK, {"items": items})
                    return

                if path == "/api/stocks":
                    refresh = qs.get("refresh", ["0"])[0] == "1"
                    self._send_json(HTTPStatus.OK, _enrich_stocks_payload(db, force_refresh=refresh))
                    return

                if path == "/api/stocks/search":
                    q = qs.get("q", [""])[0]
                    self._send_json(HTTPStatus.OK, {"results": search_indian_stocks(q)})
                    return

                if path == "/api/stocks/quote":
                    sym = qs.get("symbol", [""])[0]
                    exch = qs.get("exchange", ["NSE"])[0]
                    _, _, yahoo_sym = normalize_stock_symbol(sym, exch)
                    self._send_json(HTTPStatus.OK, fetch_quote(yahoo_sym, force_refresh=True))
                    return

                if path == "/api/export/json":
                    data = json.dumps(db.export_all_json(), indent=2, ensure_ascii=False).encode("utf-8")
                    fname = f"budgetly-backup-{datetime.now().strftime('%Y-%m-%d')}.json"
                    self._send_bytes(
                        HTTPStatus.OK,
                        "application/json; charset=utf-8",
                        data,
                        {"Content-Disposition": f'attachment; filename="{fname}"'},
                    )
                    return

                if path == "/api/export/expenses.csv":
                    csv_data = db.export_expenses_csv().encode("utf-8-sig")
                    fname = f"budgetly-expenses-{datetime.now().strftime('%Y-%m-%d')}.csv"
                    self._send_bytes(
                        HTTPStatus.OK,
                        "text/csv; charset=utf-8",
                        csv_data,
                        {"Content-Disposition": f'attachment; filename="{fname}"'},
                    )
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
            except ValidationError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Server error: {exc}"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            try:
                body = self._read_json_body()

                if path == "/api/expenses":
                    item = db.add_expense(
                        amount=body.get("amount"),
                        name=body.get("name", ""),
                        entry_date=body.get("date", ""),
                        notes=body.get("notes", ""),
                    )
                    self._send_json(HTTPStatus.CREATED, item)
                    return

                if path == "/api/money-received":
                    item = db.add_money_received(
                        amount=body.get("amount"),
                        from_whom=body.get("from_whom", ""),
                        occasion=body.get("occasion", ""),
                        entry_date=body.get("date", ""),
                        notes=body.get("notes", ""),
                    )
                    self._send_json(HTTPStatus.CREATED, item)
                    return

                if path == "/api/pocket-money/credit-now":
                    item = db.credit_pocket_money_now()
                    self._send_json(HTTPStatus.CREATED, item)
                    return

                if path == "/api/stocks":
                    item = db.add_stock(
                        symbol=body.get("symbol", ""),
                        exchange=body.get("exchange", "NSE"),
                        quantity=body.get("quantity"),
                        buy_price=body.get("buy_price"),
                        buy_date=body.get("buy_date", ""),
                        notes=body.get("notes", ""),
                        company_name=body.get("company_name", ""),
                    )
                    self._send_json(HTTPStatus.CREATED, item)
                    return

                if path == "/api/desktop-shortcut":
                    from create_desktop_shortcut import create_shortcut

                    shortcut_path = create_shortcut()
                    self._send_json(HTTPStatus.CREATED, {"path": str(shortcut_path)})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
            except ValidationError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Server error: {exc}"})

        def do_PUT(self) -> None:
            path = urlparse(self.path).path
            try:
                body = self._read_json_body()

                if path == "/api/settings/opening-balance":
                    settings = db.update_opening_balance(body.get("opening_balance"))
                    self._send_json(HTTPStatus.OK, settings)
                    return

                if path == "/api/settings/pocket-money":
                    settings = db.update_pocket_money_settings(
                        amount=body.get("amount"),
                        day=body.get("day"),
                        enabled=body.get("enabled"),
                    )
                    self._send_json(HTTPStatus.OK, settings)
                    return

                m = re.fullmatch(r"/api/expenses/(\d+)", path)
                if m:
                    item = db.update_expense(
                        expense_id=int(m.group(1)),
                        amount=body.get("amount"),
                        name=body.get("name", ""),
                        entry_date=body.get("date", ""),
                        notes=body.get("notes", ""),
                    )
                    if not item:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Expense not found."})
                        return
                    self._send_json(HTTPStatus.OK, item)
                    return

                m = re.fullmatch(r"/api/money-received/(\d+)", path)
                if m:
                    item = db.update_money_received(
                        entry_id=int(m.group(1)),
                        amount=body.get("amount"),
                        from_whom=body.get("from_whom", ""),
                        occasion=body.get("occasion", ""),
                        entry_date=body.get("date", ""),
                        notes=body.get("notes", ""),
                    )
                    if not item:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Entry not found."})
                        return
                    self._send_json(HTTPStatus.OK, item)
                    return

                m = re.fullmatch(r"/api/stocks/(\d+)", path)
                if m:
                    item = db.update_stock(
                        stock_id=int(m.group(1)),
                        symbol=body.get("symbol", ""),
                        exchange=body.get("exchange", "NSE"),
                        quantity=body.get("quantity"),
                        buy_price=body.get("buy_price"),
                        buy_date=body.get("buy_date", ""),
                        notes=body.get("notes", ""),
                        company_name=body.get("company_name"),
                    )
                    if not item:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Stock entry not found."})
                        return
                    self._send_json(HTTPStatus.OK, item)
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
            except ValidationError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Server error: {exc}"})

        def do_DELETE(self) -> None:
            path = urlparse(self.path).path
            try:
                m = re.fullmatch(r"/api/expenses/(\d+)", path)
                if m:
                    ok = db.delete_expense(int(m.group(1)))
                    self._send_json(
                        HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND,
                        {"deleted": ok} if ok else {"error": "Expense not found."},
                    )
                    return

                m = re.fullmatch(r"/api/money-received/(\d+)", path)
                if m:
                    ok = db.delete_money_received(int(m.group(1)))
                    self._send_json(
                        HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND,
                        {"deleted": ok} if ok else {"error": "Entry not found."},
                    )
                    return

                m = re.fullmatch(r"/api/pocket-money/credits/(\d+)", path)
                if m:
                    ok = db.delete_pocket_money_credit(int(m.group(1)))
                    self._send_json(
                        HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND,
                        {"deleted": ok} if ok else {"error": "Credit record not found."},
                    )
                    return

                m = re.fullmatch(r"/api/stocks/(\d+)", path)
                if m:
                    ok = db.delete_stock(int(m.group(1)))
                    self._send_json(
                        HTTPStatus.OK if ok else HTTPStatus.NOT_FOUND,
                        {"deleted": ok} if ok else {"error": "Stock entry not found."},
                    )
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint not found."})
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Server error: {exc}"})

    return BudgetlyHandler


def create_server(
    db_path: Path | str | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> tuple[ThreadingHTTPServer, Database]:
    """Create and configure the Budgetly HTTP server."""
    db = Database(db_path=db_path)
    db.ensure_monthly_pocket_money()
    handler = make_handler(db=db)
    server = ThreadingHTTPServer((host, port), handler)
    return server, db
