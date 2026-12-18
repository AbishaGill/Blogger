"""Dev tool (not used by the daily bot): render each candidate TradingView symbol in headless Chromium and keep only
the ones that load without "This symbol isn't available here". Writes symbols.json, which main.py reads.

Needs Playwright (pip install playwright). Usage:  python verify_symbols.py [path-to-chrome.exe]
"""
import json
import re
import sys
from datetime import date

from playwright.sync_api import sync_playwright

CANDIDATES = [
    "FX:EURUSD", "FX:GBPUSD", "FX:USDJPY", "FX:AUDUSD", "FX:USDCAD", "FX:USDCHF", "FX:NZDUSD",
    "FX:EURGBP", "FX:EURJPY", "FX:GBPJPY",
    "OANDA:XAUUSD", "OANDA:XAGUSD", "TVC:GOLD", "TVC:USOIL",
    "BITSTAMP:BTCUSD", "BITSTAMP:ETHUSD", "COINBASE:BTCUSD",
    "SP:SPX", "NASDAQ:NDX", "TVC:DJI", "TVC:DXY",
    "OANDA:SPX500USD", "OANDA:NAS100USD", "OANDA:US30USD", "FOREXCOM:SPXUSD", "FOREXCOM:NSXUSD", "FOREXCOM:DJI",
    "CAPITALCOM:US500", "AMEX:SPY", "NASDAQ:QQQ",
    "FX:ZZZZZZ",   # deliberately invalid: must FAIL, proves the detector can see an error
]
ERRORS = ("isn't available here", "doesn't exist", "invalid symbol")   # TradingView's two error screens
PRICE = re.compile(r"\bC\s*\n\s*\d[\d,]*\.?\d*")                          # the "C <close>" legend shows a real number
PAGE = """<!doctype html><meta charset=utf-8><body style="margin:0">
<div style="width:1000px;height:560px"><div class="tradingview-widget-container" style="width:100%%;height:100%%">
<div class="tradingview-widget-container__widget" style="width:100%%;height:100%%"></div>
<script src="https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js" async>%s</script></div></div>"""


def widget_text(page):
    out = []
    for fr in page.frames:
        try:
            out.append(fr.inner_text("body", timeout=2000))
        except Exception:
            pass
    return "\n".join(out)


def verdict(txt):
    t = txt.replace("\u2019", "'").lower()
    if any(e in t for e in ERRORS):
        return False, "symbol not available"
    if PRICE.search(txt):
        return True, "rendered with prices"
    return None, ""


def check(browser, symbol):
    cfg = {"autosize": True, "symbol": symbol, "interval": "D", "timezone": "Etc/UTC", "theme": "light",
           "style": "1", "locale": "en", "allow_symbol_change": False, "hide_side_toolbar": True,
           "hide_volume": True, "save_image": False, "details": False, "support_host": "https://www.tradingview.com"}
    page = browser.new_page(viewport={"width": 1000, "height": 560})
    try:
        page.set_content(PAGE % json.dumps(cfg))
        for _ in range(10):                      # up to ~20 s
            page.wait_for_timeout(2000)
            good, why = verdict(widget_text(page))
            if good is not None:
                return good, why
        return False, "did not render in time"
    finally:
        page.close()


def main():
    exe = sys.argv[1] if len(sys.argv) > 1 else None
    ok, bad = [], {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, **({"executable_path": exe} if exe else {}))
        for s in CANDIDATES:
            good, why = check(browser, s)
            print("%-18s %s (%s)" % (s, "OK" if good else "FAIL", why))
            (ok.append(s) if good else bad.__setitem__(s, why))
        browser.close()
    json.dump({"checked": date.today().isoformat(), "verified": ok, "failed": bad},
              open("symbols.json", "w", encoding="utf-8"), indent=1)
    print("saved symbols.json:", len(ok), "verified,", len(bad), "failed")


if __name__ == "__main__":
    main()
