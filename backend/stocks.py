"""Real-time Indian NSE/BSE stock quote fetcher and search via Yahoo Finance."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from threading import Lock
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)

_CACHE_LOCK = Lock()
_QUOTE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SECONDS = 20.0


def _fetch_json(url: str, timeout: float = 8.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_quote(yahoo_symbol: str, force_refresh: bool = False) -> dict[str, Any]:
    """Fetch latest quote for an NSE (.NS) or BSE (.BO) symbol."""
    now = time.time()
    if not force_refresh:
        with _CACHE_LOCK:
            cached = _QUOTE_CACHE.get(yahoo_symbol)
            if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
                return dict(cached[1])

    encoded = urllib.parse.quote(yahoo_symbol, safe=".")
    urls = [
        f"https://query2.finance.yahoo.com/v8/finance/chart/{encoded}?interval=1d&range=5d",
        f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?interval=1d&range=5d",
    ]

    last_error = "Unable to fetch live quote."
    for url in urls:
        try:
            payload = _fetch_json(url)
            chart = payload.get("chart") or {}
            if chart.get("error"):
                last_error = chart["error"].get("description") or "Ticker not found."
                continue
            results = chart.get("result") or []
            if not results:
                last_error = "No market data returned."
                continue

            meta = results[0].get("meta") or {}
            live_price = meta.get("regularMarketPrice")
            if live_price is None:
                last_error = "Live price unavailable."
                continue

            prev_close = meta.get("chartPreviousClose") or meta.get("previousClose") or live_price
            live_price_f = round(float(live_price), 2)
            prev_close_f = round(float(prev_close), 2)
            day_change = round(live_price_f - prev_close_f, 2)
            day_change_pct = round((day_change / prev_close_f) * 100, 2) if prev_close_f > 0 else 0.0

            quote = {
                "ok": True,
                "yahoo_symbol": yahoo_symbol,
                "company_name": meta.get("shortName") or meta.get("longName") or yahoo_symbol,
                "live_price": live_price_f,
                "prev_close": prev_close_f,
                "day_change": day_change,
                "day_change_pct": day_change_pct,
                "currency": meta.get("currency") or "INR",
                "market_state": meta.get("marketState") or "",
                "fetched_at": datetime.now().strftime("%H:%M:%S"),
                "error": None,
            }
            with _CACHE_LOCK:
                _QUOTE_CACHE[yahoo_symbol] = (now, quote)
            return dict(quote)
        except urllib.error.HTTPError as exc:
            last_error = f"HTTP {exc.code}" if exc.code != 404 else f"Symbol {yahoo_symbol} not found"
        except Exception as exc:
            last_error = str(exc) or "Network error"

    return {
        "ok": False,
        "yahoo_symbol": yahoo_symbol,
        "company_name": "",
        "live_price": None,
        "prev_close": None,
        "day_change": None,
        "day_change_pct": None,
        "currency": "INR",
        "market_state": "",
        "fetched_at": datetime.now().strftime("%H:%M:%S"),
        "error": last_error,
    }


def fetch_quotes_batch(yahoo_symbols: list[str], force_refresh: bool = False) -> dict[str, dict[str, Any]]:
    """Fetch live quotes concurrently for a list of unique NSE/BSE symbols."""
    unique = list(dict.fromkeys(yahoo_symbols))
    if not unique:
        return {}
    results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(6, len(unique))) as pool:
        futures = {pool.submit(fetch_quote, sym, force_refresh): sym for sym in unique}
        for fut in as_completed(futures):
            sym = futures[fut]
            try:
                results[sym] = fut.result()
            except Exception as exc:
                results[sym] = {
                    "ok": False,
                    "yahoo_symbol": sym,
                    "live_price": None,
                    "error": str(exc),
                }
    return results


def search_indian_stocks(query: str) -> list[dict[str, str]]:
    """Search Indian NSE/BSE listed equities matching a query."""
    cleaned = (query or "").strip()
    if len(cleaned) < 2:
        return []
    encoded = urllib.parse.quote(cleaned)
    url = (
        f"https://query2.finance.yahoo.com/v1/finance/search"
        f"?q={encoded}&quotesCount=15&newsCount=0&enableFuzzyQuery=false"
    )
    try:
        data = _fetch_json(url, timeout=6.0)
    except Exception:
        return []

    matches: list[dict[str, str]] = []
    for item in data.get("quotes") or []:
        sym = str(item.get("symbol") or "").upper()
        if sym.endswith(".NS"):
            exchange = "NSE"
            base = sym[:-3]
        elif sym.endswith(".BO"):
            exchange = "BSE"
            base = sym[:-3]
        else:
            continue
        qtype = str(item.get("quoteType") or "").upper()
        if qtype and qtype not in ("EQUITY", "ETF"):
            continue
        matches.append(
            {
                "symbol": base,
                "exchange": exchange,
                "yahoo_symbol": sym,
                "name": str(item.get("shortname") or item.get("longname") or base),
            }
        )
        if len(matches) >= 8:
            break
    return matches
