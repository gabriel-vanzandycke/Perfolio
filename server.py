#!/usr/bin/env python3
"""Stock search & history web app. Proxies Yahoo Finance public endpoints (browser CORS blocks direct calls)."""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

YAHOO = "https://query1.finance.yahoo.com"
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
VALID_RANGES = {"1d", "5d", "1mo", "3mo", "6mo", "ytd", "1y", "2y", "5y", "10y", "max"}
VALID_INTERVALS = {"5m", "30m", "1d", "1wk", "1mo"}
INTERVAL_FOR_RANGE = {"1d": "5m", "5d": "30m", "1mo": "1d", "3mo": "1d", "6mo": "1d", "ytd": "1d", "1y": "1d",
                      "2y": "1wk", "5y": "1wk", "10y": "1wk", "max": "1wk"}


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


def search(query):
    q = urllib.parse.urlencode({"q": query, "quotesCount": 10, "newsCount": 0})
    data = fetch_json(f"{YAHOO}/v1/finance/search?{q}")
    return [{"symbol": r["symbol"], "name": r.get("longname") or r.get("shortname") or r["symbol"],
             "exchange": r.get("exchDisp", ""), "type": r.get("typeDisp", "")}
            for r in data.get("quotes", []) if "symbol" in r]


def history(symbol, rng, interval=None):
    # Yahoo silently coarsens the interval for range=max, an explicit period keeps the requested one.
    span = {"period1": 0, "period2": int(time.time())} if rng == "max" else {"range": rng}
    q = urllib.parse.urlencode({**span, "interval": interval or INTERVAL_FOR_RANGE[rng]})
    data = fetch_json(f"{YAHOO}/v8/finance/chart/{urllib.parse.quote(symbol)}?{q}")
    result = (data.get("chart", {}).get("result") or [None])[0]
    if not result:
        raise ValueError("No data for symbol")
    meta = result["meta"]
    quote = result.get("indicators", {}).get("quote", [{}])[0]
    timestamps = result.get("timestamp", [])
    adjclose = (result.get("indicators", {}).get("adjclose") or [{}])[0].get("adjclose") or [None] * len(timestamps)
    points = [{"t": t, "o": o, "h": h, "l": l, "c": c, "v": v, "a": a}
              for t, o, h, l, c, v, a in zip(timestamps, quote.get("open", []), quote.get("high", []), quote.get("low", []),
                                             quote.get("close", []), quote.get("volume", []), adjclose)
              if c is not None]
    return {"symbol": meta.get("symbol"), "name": meta.get("longName") or meta.get("shortName"),
            "currency": meta.get("currency"), "exchange": meta.get("fullExchangeName"),
            "price": meta.get("regularMarketPrice"), "previousClose": meta.get("chartPreviousClose"),
            "high52": meta.get("fiftyTwoWeekHigh"), "low52": meta.get("fiftyTwoWeekLow"), "points": points}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=STATIC_DIR, **kwargs)

    def send_json(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(url.query)
        try:
            if url.path == "/api/search":
                return self.send_json(200, search(params.get("q", [""])[0].strip()))
            if url.path == "/api/history":
                rng = params.get("range", ["1y"])[0]
                interval = params.get("interval", [None])[0]
                if rng not in VALID_RANGES or (interval and interval not in VALID_INTERVALS):
                    return self.send_json(400, {"error": "invalid range or interval"})
                return self.send_json(200, history(params.get("symbol", [""])[0].strip(), rng, interval))
        except (urllib.error.URLError, ValueError, KeyError) as e:
            return self.send_json(502, {"error": str(e)})
        return super().do_GET()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Serving on http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
