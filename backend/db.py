"""SQLite persistence and financial calculations for Budgetly."""

from __future__ import annotations

import calendar
import csv
import io
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "budgetly.db"


class ValidationError(ValueError):
    """Raised when user input fails validation."""


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def validate_date(value: str, field_name: str = "date") -> str:
    """Validate and normalize an ISO YYYY-MM-DD date string."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field_name} is required.")
    cleaned = value.strip()
    try:
        datetime.strptime(cleaned, "%Y-%m-%d")
    except ValueError as exc:
        raise ValidationError(f"{field_name} must be in YYYY-MM-DD format.") from exc
    return cleaned


def validate_positive_number(value: Any, field_name: str = "amount") -> float:
    """Validate a strictly positive numeric value."""
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field_name} must be a valid number.") from exc
    if num <= 0:
        raise ValidationError(f"{field_name} must be greater than 0.")
    return round(num, 2)


def validate_non_negative_number(value: Any, field_name: str = "amount") -> float:
    """Validate a non-negative numeric value."""
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{field_name} must be a valid number.") from exc
    if num < 0:
        raise ValidationError(f"{field_name} cannot be negative.")
    return round(num, 2)


def validate_required_text(value: Any, field_name: str, max_len: int = 120) -> str:
    """Validate required text input."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field_name} is required.")
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ValidationError(f"{field_name} must be at most {max_len} characters.")
    return cleaned


def validate_optional_text(value: Any, max_len: int = 500) -> str:
    """Validate optional notes text."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError("Notes must be text.")
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ValidationError(f"Notes must be at most {max_len} characters.")
    return cleaned


def normalize_stock_symbol(symbol: str, exchange: str) -> tuple[str, str, str]:
    """Normalize Indian NSE/BSE stock symbol and build Yahoo Finance ticker."""
    raw = validate_required_text(symbol, "Stock symbol", max_len=32).upper()
    exch = (exchange or "NSE").strip().upper()

    if raw.endswith(".NS"):
        exch = "NSE"
        base = raw[:-3]
    elif raw.endswith(".BO"):
        exch = "BSE"
        base = raw[:-3]
    else:
        base = raw

    if not base:
        raise ValidationError("Stock symbol is required.")
    if exch not in ("NSE", "BSE"):
        raise ValidationError("Exchange must be NSE or BSE.")

    suffix = ".NS" if exch == "NSE" else ".BO"
    return base, exch, f"{base}{suffix}"


class Database:
    """Thread-safe SQLite store for expenses, wallet, pocket money, and stocks."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            with conn:
                yield conn
        finally:
            conn.close()

    def init_schema(self) -> None:
        """Create tables and default singleton settings if they do not exist."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS wallet_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    opening_balance REAL NOT NULL DEFAULT 0.0,
                    pocket_money_amount REAL NOT NULL DEFAULT 0.0,
                    pocket_money_day INTEGER NOT NULL DEFAULT 1,
                    pocket_money_enabled INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pocket_money_credits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    year_month TEXT NOT NULL UNIQUE,
                    amount REAL NOT NULL,
                    credit_date TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'credited',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS money_received (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    amount REAL NOT NULL,
                    from_whom TEXT NOT NULL,
                    occasion TEXT NOT NULL,
                    date TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    amount REAL NOT NULL,
                    name TEXT NOT NULL,
                    date TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS stocks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    exchange TEXT NOT NULL CHECK (exchange IN ('NSE', 'BSE')),
                    yahoo_symbol TEXT NOT NULL,
                    company_name TEXT NOT NULL DEFAULT '',
                    quantity REAL NOT NULL,
                    buy_price REAL NOT NULL,
                    buy_date TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_expenses_date ON expenses(date);
                CREATE INDEX IF NOT EXISTS idx_money_received_date ON money_received(date);
                CREATE INDEX IF NOT EXISTS idx_stocks_buy_date ON stocks(buy_date);
                """
            )
            row = conn.execute("SELECT id FROM wallet_settings WHERE id = 1").fetchone()
            if not row:
                conn.execute(
                    """
                    INSERT INTO wallet_settings
                    (id, opening_balance, pocket_money_amount, pocket_money_day, pocket_money_enabled, updated_at)
                    VALUES (1, 0.0, 0.0, 1, 0, ?)
                    """,
                    (_now_iso(),),
                )

    # ------------------------------------------------------------------
    # Wallet settings & monthly pocket money
    # ------------------------------------------------------------------
    def get_settings(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM wallet_settings WHERE id = 1").fetchone()
            return dict(row)

    def update_opening_balance(self, opening_balance: Any) -> dict[str, Any]:
        bal = validate_non_negative_number(opening_balance, "Opening balance")
        with self._connect() as conn:
            conn.execute(
                "UPDATE wallet_settings SET opening_balance = ?, updated_at = ? WHERE id = 1",
                (bal, _now_iso()),
            )
        return self.get_settings()

    def update_pocket_money_settings(
        self, amount: Any, day: Any, enabled: Any
    ) -> dict[str, Any]:
        amt = validate_non_negative_number(amount, "Pocket money amount")
        try:
            day_int = int(day)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Credit day must be a whole number between 1 and 31.") from exc
        if day_int < 1 or day_int > 31:
            raise ValidationError("Credit day must be between 1 and 31.")
        enabled_int = 1 if bool(enabled) else 0
        if enabled_int and amt <= 0:
            raise ValidationError("Pocket money amount must be greater than 0 when auto-credit is enabled.")

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE wallet_settings
                SET pocket_money_amount = ?, pocket_money_day = ?, pocket_money_enabled = ?, updated_at = ?
                WHERE id = 1
                """,
                (amt, day_int, enabled_int, _now_iso()),
            )
        self.ensure_monthly_pocket_money()
        return self.get_settings()

    def ensure_monthly_pocket_money(self, today: date | None = None) -> dict[str, Any] | None:
        """Auto-credit monthly pocket money if enabled and credit day has arrived."""
        ref_date = today or date.today()
        settings = self.get_settings()
        if not settings["pocket_money_enabled"] or settings["pocket_money_amount"] <= 0:
            return None

        max_day = calendar.monthrange(ref_date.year, ref_date.month)[1]
        effective_day = min(int(settings["pocket_money_day"]), max_day)
        if ref_date.day < effective_day:
            return None

        ym = f"{ref_date.year:04d}-{ref_date.month:02d}"
        credit_date = f"{ym}-{effective_day:02d}"
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM pocket_money_credits WHERE year_month = ?", (ym,)
            ).fetchone()
            if existing:
                return None
            cur = conn.execute(
                """
                INSERT INTO pocket_money_credits (year_month, amount, credit_date, status, notes, created_at)
                VALUES (?, ?, ?, 'credited', 'Monthly pocket money auto-credit', ?)
                """,
                (ym, settings["pocket_money_amount"], credit_date, _now_iso()),
            )
            row = conn.execute(
                "SELECT * FROM pocket_money_credits WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

    def credit_pocket_money_now(self, today: date | None = None) -> dict[str, Any]:
        """Manually trigger this month's pocket money credit."""
        ref_date = today or date.today()
        settings = self.get_settings()
        if settings["pocket_money_amount"] <= 0:
            raise ValidationError("Set a pocket money amount greater than 0 first.")

        ym = f"{ref_date.year:04d}-{ref_date.month:02d}"
        credit_date = ref_date.strftime("%Y-%m-%d")
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM pocket_money_credits WHERE year_month = ?", (ym,)
            ).fetchone()
            if existing:
                if existing["status"] == "credited":
                    raise ValidationError(f"Pocket money for {ym} is already credited.")
                conn.execute(
                    """
                    UPDATE pocket_money_credits
                    SET amount = ?, credit_date = ?, status = 'credited',
                        notes = 'Monthly pocket money credited'
                    WHERE id = ?
                    """,
                    (settings["pocket_money_amount"], credit_date, existing["id"]),
                )
                row = conn.execute(
                    "SELECT * FROM pocket_money_credits WHERE id = ?", (existing["id"],)
                ).fetchone()
                return dict(row)

            cur = conn.execute(
                """
                INSERT INTO pocket_money_credits (year_month, amount, credit_date, status, notes, created_at)
                VALUES (?, ?, ?, 'credited', 'Monthly pocket money credited', ?)
                """,
                (ym, settings["pocket_money_amount"], credit_date, _now_iso()),
            )
            row = conn.execute(
                "SELECT * FROM pocket_money_credits WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

    def list_pocket_money_credits(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM pocket_money_credits WHERE status = 'credited' ORDER BY year_month DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_pocket_money_credit(self, credit_id: int) -> bool:
        """Delete or mark skipped so current-month auto-credit does not re-add it unexpectedly."""
        current_ym = date.today().strftime("%Y-%m")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM pocket_money_credits WHERE id = ?", (credit_id,)
            ).fetchone()
            if not row:
                return False
            if row["year_month"] == current_ym:
                conn.execute(
                    "UPDATE pocket_money_credits SET status = 'skipped', amount = 0 WHERE id = ?",
                    (credit_id,),
                )
            else:
                conn.execute("DELETE FROM pocket_money_credits WHERE id = ?", (credit_id,))
            return True

    # ------------------------------------------------------------------
    # Money received (outside pocket money)
    # ------------------------------------------------------------------
    def add_money_received(
        self, amount: Any, from_whom: str, occasion: str, entry_date: str, notes: str = ""
    ) -> dict[str, Any]:
        amt = validate_positive_number(amount, "Amount")
        sender = validate_required_text(from_whom, "From whom", max_len=100)
        occ = validate_required_text(occasion, "Occasion", max_len=120)
        dt = validate_date(entry_date, "Date")
        clean_notes = validate_optional_text(notes)
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO money_received (amount, from_whom, occasion, date, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (amt, sender, occ, dt, clean_notes, _now_iso()),
            )
            row = conn.execute(
                "SELECT * FROM money_received WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

    def update_money_received(
        self, entry_id: int, amount: Any, from_whom: str, occasion: str, entry_date: str, notes: str = ""
    ) -> dict[str, Any] | None:
        amt = validate_positive_number(amount, "Amount")
        sender = validate_required_text(from_whom, "From whom", max_len=100)
        occ = validate_required_text(occasion, "Occasion", max_len=120)
        dt = validate_date(entry_date, "Date")
        clean_notes = validate_optional_text(notes)
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE money_received
                SET amount = ?, from_whom = ?, occasion = ?, date = ?, notes = ?
                WHERE id = ?
                """,
                (amt, sender, occ, dt, clean_notes, entry_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM money_received WHERE id = ?", (entry_id,)
            ).fetchone()
            return dict(row)

    def delete_money_received(self, entry_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM money_received WHERE id = ?", (entry_id,))
            return cur.rowcount > 0

    def list_money_received(
        self, month: str | None = None, search: str | None = None
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if month:
            clauses.append("substr(date, 1, 7) = ?")
            params.append(month)
        if search:
            like = f"%{search.strip()}%"
            clauses.append("(from_whom LIKE ? OR occasion LIKE ? OR notes LIKE ?)")
            params.extend([like, like, like])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM money_received {where_sql} ORDER BY date DESC, id DESC",
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Daily expenses (Amount, Name, Date, Notes only)
    # ------------------------------------------------------------------
    def add_expense(
        self, amount: Any, name: str, entry_date: str, notes: str = ""
    ) -> dict[str, Any]:
        amt = validate_positive_number(amount, "Amount")
        clean_name = validate_required_text(name, "Expense name", max_len=120)
        dt = validate_date(entry_date, "Date")
        clean_notes = validate_optional_text(notes)
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO expenses (amount, name, date, notes, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (amt, clean_name, dt, clean_notes, _now_iso()),
            )
            row = conn.execute(
                "SELECT * FROM expenses WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

    def update_expense(
        self, expense_id: int, amount: Any, name: str, entry_date: str, notes: str = ""
    ) -> dict[str, Any] | None:
        amt = validate_positive_number(amount, "Amount")
        clean_name = validate_required_text(name, "Expense name", max_len=120)
        dt = validate_date(entry_date, "Date")
        clean_notes = validate_optional_text(notes)
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE expenses
                SET amount = ?, name = ?, date = ?, notes = ?
                WHERE id = ?
                """,
                (amt, clean_name, dt, clean_notes, expense_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM expenses WHERE id = ?", (expense_id,)
            ).fetchone()
            return dict(row)

    def delete_expense(self, expense_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
            return cur.rowcount > 0

    def list_expenses(
        self,
        month: str | None = None,
        search: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        sort: str = "date_desc",
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if month:
            clauses.append("substr(date, 1, 7) = ?")
            params.append(month)
        if date_from:
            clauses.append("date >= ?")
            params.append(validate_date(date_from, "From date"))
        if date_to:
            clauses.append("date <= ?")
            params.append(validate_date(date_to, "To date"))
        if search and search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(name LIKE ? OR notes LIKE ?)")
            params.extend([like, like])

        order_map = {
            "date_desc": "date DESC, id DESC",
            "date_asc": "date ASC, id ASC",
            "amount_desc": "amount DESC, date DESC",
            "amount_asc": "amount ASC, date DESC",
        }
        order_sql = order_map.get(sort, "date DESC, id DESC")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM expenses {where_sql} ORDER BY {order_sql}",
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Indian NSE/BSE Stock holdings (separate from wallet)
    # ------------------------------------------------------------------
    def add_stock(
        self,
        symbol: str,
        exchange: str,
        quantity: Any,
        buy_price: Any,
        buy_date: str,
        notes: str = "",
        company_name: str = "",
    ) -> dict[str, Any]:
        base_sym, exch, yahoo_sym = normalize_stock_symbol(symbol, exchange)
        qty = validate_positive_number(quantity, "Quantity")
        price = validate_positive_number(buy_price, "Buy price")
        dt = validate_date(buy_date, "Buy date")
        clean_notes = validate_optional_text(notes)
        clean_company = validate_optional_text(company_name, max_len=140)
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO stocks
                (symbol, exchange, yahoo_symbol, company_name, quantity, buy_price, buy_date, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (base_sym, exch, yahoo_sym, clean_company, qty, price, dt, clean_notes, _now_iso()),
            )
            row = conn.execute("SELECT * FROM stocks WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def update_stock(
        self,
        stock_id: int,
        symbol: str,
        exchange: str,
        quantity: Any,
        buy_price: Any,
        buy_date: str,
        notes: str = "",
        company_name: str | None = None,
    ) -> dict[str, Any] | None:
        base_sym, exch, yahoo_sym = normalize_stock_symbol(symbol, exchange)
        qty = validate_positive_number(quantity, "Quantity")
        price = validate_positive_number(buy_price, "Buy price")
        dt = validate_date(buy_date, "Buy date")
        clean_notes = validate_optional_text(notes)
        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM stocks WHERE id = ?", (stock_id,)).fetchone()
            if not existing:
                return None
            comp = (
                validate_optional_text(company_name, max_len=140)
                if company_name is not None
                else ("" if existing["yahoo_symbol"] != yahoo_sym else existing["company_name"])
            )
            conn.execute(
                """
                UPDATE stocks
                SET symbol = ?, exchange = ?, yahoo_symbol = ?, company_name = ?,
                    quantity = ?, buy_price = ?, buy_date = ?, notes = ?
                WHERE id = ?
                """,
                (base_sym, exch, yahoo_sym, comp, qty, price, dt, clean_notes, stock_id),
            )
            row = conn.execute("SELECT * FROM stocks WHERE id = ?", (stock_id,)).fetchone()
            return dict(row)

    def update_stock_company_name(self, yahoo_symbol: str, company_name: str) -> None:
        if not company_name:
            return
        with self._connect() as conn:
            conn.execute(
                "UPDATE stocks SET company_name = ? WHERE yahoo_symbol = ? AND company_name = ''",
                (company_name[:140], yahoo_symbol),
            )

    def delete_stock(self, stock_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM stocks WHERE id = ?", (stock_id,))
            return cur.rowcount > 0

    def list_stocks(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM stocks ORDER BY buy_date DESC, id DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Dashboard / Wallet summary
    # ------------------------------------------------------------------
    def get_dashboard(self, month: str | None = None) -> dict[str, Any]:
        self.ensure_monthly_pocket_money()

        today = date.today()
        today_str = today.strftime("%Y-%m-%d")
        target_ym = month or today.strftime("%Y-%m")
        try:
            year_str, mon_str = target_ym.split("-")
            year_i, mon_i = int(year_str), int(mon_str)
            days_in_month = calendar.monthrange(year_i, mon_i)[1]
        except Exception as exc:
            raise ValidationError("Month must be in YYYY-MM format.") from exc

        with self._connect() as conn:
            settings = dict(conn.execute("SELECT * FROM wallet_settings WHERE id = 1").fetchone())

            total_pm = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM pocket_money_credits WHERE status = 'credited'"
            ).fetchone()[0]
            total_received = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM money_received"
            ).fetchone()[0]
            total_expenses = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM expenses"
            ).fetchone()[0]

            wallet_balance = round(
                float(settings["opening_balance"]) + float(total_pm) + float(total_received) - float(total_expenses),
                2,
            )

            today_spend = round(
                float(
                    conn.execute(
                        "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE date = ?",
                        (today_str,),
                    ).fetchone()[0]
                ),
                2,
            )

            month_spend = round(
                float(
                    conn.execute(
                        "SELECT COALESCE(SUM(amount), 0) FROM expenses WHERE substr(date, 1, 7) = ?",
                        (target_ym,),
                    ).fetchone()[0]
                ),
                2,
            )

            month_pm = round(
                float(
                    conn.execute(
                        """
                        SELECT COALESCE(SUM(amount), 0) FROM pocket_money_credits
                        WHERE year_month = ? AND status = 'credited'
                        """,
                        (target_ym,),
                    ).fetchone()[0]
                ),
                2,
            )

            month_received = round(
                float(
                    conn.execute(
                        "SELECT COALESCE(SUM(amount), 0) FROM money_received WHERE substr(date, 1, 7) = ?",
                        (target_ym,),
                    ).fetchone()[0]
                ),
                2,
            )

            month_expense_count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM expenses WHERE substr(date, 1, 7) = ?",
                    (target_ym,),
                ).fetchone()[0]
            )

            # Daily breakdown for target month
            daily_rows = conn.execute(
                """
                SELECT date, COALESCE(SUM(amount), 0) AS total
                FROM expenses
                WHERE substr(date, 1, 7) = ?
                GROUP BY date
                ORDER BY date ASC
                """,
                (target_ym,),
            ).fetchall()
            daily_map = {r["date"]: round(float(r["total"]), 2) for r in daily_rows}
            daily_spend = [
                {
                    "day": d,
                    "date": f"{target_ym}-{d:02d}",
                    "total": daily_map.get(f"{target_ym}-{d:02d}", 0.0),
                }
                for d in range(1, days_in_month + 1)
            ]

            elapsed_days = (
                today.day if target_ym == today.strftime("%Y-%m") else days_in_month
            )
            avg_daily_spend = round(month_spend / max(elapsed_days, 1), 2)

            # Combined recent activity feed
            recent_rows = conn.execute(
                """
                SELECT 'expense' AS kind, id, name AS title, '' AS subtitle, amount, date, notes, created_at
                FROM expenses
                UNION ALL
                SELECT 'received' AS kind, id, from_whom AS title, occasion AS subtitle, amount, date, notes, created_at
                FROM money_received
                UNION ALL
                SELECT 'pocket_money' AS kind, id, 'Monthly Pocket Money' AS title, year_month AS subtitle, amount, credit_date AS date, notes, created_at
                FROM pocket_money_credits
                WHERE status = 'credited'
                ORDER BY date DESC, created_at DESC, id DESC
                LIMIT 12
                """
            ).fetchall()

            pm_current_row = conn.execute(
                "SELECT * FROM pocket_money_credits WHERE year_month = ?",
                (today.strftime("%Y-%m"),),
            ).fetchone()

        month_total_in = round(month_pm + month_received, 2)
        return {
            "month": target_ym,
            "today": today_str,
            "wallet_balance": wallet_balance,
            "opening_balance": round(float(settings["opening_balance"]), 2),
            "total_all_time_in": round(float(settings["opening_balance"]) + float(total_pm) + float(total_received), 2),
            "total_all_time_expenses": round(float(total_expenses), 2),
            "today_spend": today_spend,
            "month_spend": month_spend,
            "month_expense_count": month_expense_count,
            "month_pocket_money": month_pm,
            "month_money_received": month_received,
            "month_total_in": month_total_in,
            "month_net": round(month_total_in - month_spend, 2),
            "avg_daily_spend": avg_daily_spend,
            "daily_spend": daily_spend,
            "recent_activity": [dict(r) for r in recent_rows],
            "settings": settings,
            "current_month_pm_status": dict(pm_current_row) if pm_current_row else None,
        }

    # ------------------------------------------------------------------
    # Export helpers (JSON & CSV)
    # ------------------------------------------------------------------
    def export_all_json(self) -> dict[str, Any]:
        return {
            "exported_at": _now_iso(),
            "currency": "INR",
            "settings": self.get_settings(),
            "pocket_money_credits": self.list_pocket_money_credits(),
            "money_received": self.list_money_received(),
            "expenses": self.list_expenses(),
            "stocks": self.list_stocks(),
        }

    def export_expenses_csv(self) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["ID", "Date", "Name", "Amount (INR)", "Notes", "Created At"])
        for row in self.list_expenses():
            writer.writerow([row["id"], row["date"], row["name"], row["amount"], row["notes"], row["created_at"]])
        return buf.getvalue()
