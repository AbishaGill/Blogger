"""Mock tests: no network, no Gemini, no Blogger. Run from anywhere:  python tests/test_mocks.py
Covers labels, image alt text, meta filler words, the same-day guard, log scrubbing, structure repair and the affiliate clean-up."""
import contextlib
import csv
import io
import os
import re
import sys
import tempfile
from unittest.mock import MagicMock

for n in ["google", "google.genai", "google.genai.types", "google.oauth2", "google.oauth2.credentials", "googleapiclient", "googleapiclient.discovery"]:
    sys.modules[n] = MagicMock()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
import main as M          # noqa: E402
import visuals as V       # noqa: E402

CLUSTERS = ["Risk Management", "Price Action", "Indicators", "Forex Basics", "Crypto Trading", "Trading Psychology", "Trading Platforms", "Prop Firms"]
results = []


def test(fn):
    try:
        fn()
        results.append((fn.__name__, True, ""))
    except Exception as e:                                   # noqa: BLE001
        results.append((fn.__name__, False, "%s: %s" % (type(e).__name__, str(e)[:160])))
    return fn


# ---------------------------------------------------------------------------------------------------------------- labels
CTX = "What Is Position Sizing: The Core Rules for Risk Control what is position sizing Common Position Sizing Mistakes Risk Management"


@test
def labels_never_news():
    out = M.clean_labels("Risk Management", ["News", "Position Sizing", "Updates", "Uncategorized"], False, CTX, CLUSTERS, strong="What Is Position Sizing")
    assert "News" not in out and "Updates" not in out and "Uncategorized" not in out, out
    assert out == ["Risk Management", "Position Sizing"], out


@test
def labels_unrelated_dropped():
    out = M.clean_labels("Trading Psychology", ["Position Sizing", "Crypto Trading", "Journal Habits"], False,
                         "Choosing the Best Trading Journal App best trading journal app Why Manual Logging Falls Short", CLUSTERS,
                         strong="Choosing the Best Trading Journal App best trading journal app")
    assert "Position Sizing" not in out and "Crypto Trading" not in out, out


@test
def labels_other_cluster_needs_title_support():
    # 'Trading Psychology' appears in a heading only: not allowed. In the title: allowed.
    bad = M.clean_labels("Risk Management", ["Trading Psychology"], False, CTX + " Trading Psychology tips", CLUSTERS, strong="What Is Position Sizing")
    good = M.clean_labels("Risk Management", ["Trading Psychology"], False, "Position Sizing and Trading Psychology Trading Psychology", CLUSTERS,
                          strong="Position Sizing and Trading Psychology")
    assert "Trading Psychology" not in bad, bad
    assert "Trading Psychology" in good, good


@test
def labels_symbols_and_needs_review():
    out = M.clean_labels("Forex Basics", ["FX:EURUSD", "OANDA", "EURUSD", "Currency Pairs"], True, "Major Forex Pairs currency pairs", CLUSTERS, strong="Major Forex Pairs")
    assert out == ["Forex Basics", "Currency Pairs", "needs-review"], out


@test
def labels_capped_at_three_topical():
    out = M.clean_labels("Price Action", ["Chart Patterns", "Bull Flag", "Double Bottom", "Head Shoulders", "Triangle"], False,
                         "chart patterns bull flag double bottom head shoulders triangle", CLUSTERS, strong="chart patterns")
    assert len(out) == 4, out


# ------------------------------------------------------------------------------------------------------------------- alt
@test
def alt_featured_describes_image_and_is_clean():
    a = V.featured_alt("Explain Chart Patterns with Examples: A Trader&#x27;s Guide: needs-review")
    assert "&#x27;" not in a and "&amp;" not in a and "needs-review" not in a, a
    assert "Trader's Guide" in a and a.startswith("Cover image"), a
    for cluster in CLUSTERS:
        assert cluster not in V.featured_alt("What Is Position Sizing"), cluster


@test
def alt_single_escaping_in_html():
    html = V.figure_html("https://x/y.webp", V.featured_alt("A Trader&#x27;s Guide"), 1200, 630, "", featured=True)
    assert 'alt="Cover image with the article title: A Trader\'s Guide"' in html, html
    assert "&#x27;" not in html and "&amp;#x27;" not in html
    assert 'alt="a &quot;quoted&quot; &amp; b"' in V.figure_html("u", 'a "quoted" & b', 1, 1, "")


@test
def alt_length_limit_and_labels():
    a = V.clean_alt("Diagram " + "very long words " * 30 + "needs-review")
    assert len(a) <= 125 and "needs-review" not in a, a


# ------------------------------------------------------------------------------------------------------------------ meta
@test
def meta_filler_detected():
    assert M.meta_filler("Master what is position sizing with this comprehensive guide to protect capital.") == ["comprehensive guide", "comprehensive", "master"] or \
        set(M.meta_filler("Master what is position sizing with this comprehensive guide to protect capital.")) >= {"comprehensive guide", "master"}
    assert "ultimate" in M.meta_filler("Compare automated bots and build your ultimate tech stack for crypto.")
    assert M.meta_filler("Position size is the number of units you trade, set from your risk per trade and the stop distance. A plain explanation with a worked example.") == []


@test
def meta_filler_fails_the_gate():
    art = {"title": "Position Sizing Explained", "meta_description": "Master position sizing with this comprehensive guide to protect your capital from ruin " + "x" * 40, "html": ""}
    art["meta_description"] = (art["meta_description"] + " " * 200)[:152]
    fails = M.rule_checks(art, "<p>Position sizing basics.</p>", {"primary_keyword": "position sizing", "template": "explainer"}, set(), 0, None)
    assert any("meta_description uses banned or filler words" in f for f in fails), fails


@test
def meta_repair_rewrites_filler():
    art = {"meta_description": "Master position sizing with this comprehensive guide to risk per trade and stop distance, with a worked example." + " ok" * 3}
    M.ask = lambda *a, **k: '{"meta_description": "Position size is the number of units you trade, set from the risk you accept per trade and the stop distance. Plain steps and one worked example for new traders."}'
    M.repair_meta(art, {"primary_keyword": "position sizing"})
    assert M.meta_filler(art["meta_description"]) == [] and 150 <= len(art["meta_description"]) <= 155, (len(art["meta_description"]), art["meta_description"])


# ------------------------------------------------------------------------------------------------------- same-day guard
class FakeBlogger:
    def __init__(self, items=None, boom=False):
        self.items, self.boom = items or [], boom

    def posts(self):
        return self

    def list(self, **kw):
        return self

    def execute(self):
        if self.boom:
            raise RuntimeError("api down")
        return {"items": self.items}


def in_tmp(fn):
    old = os.getcwd()
    with tempfile.TemporaryDirectory() as d:
        os.chdir(d)
        try:
            return fn(d)
        finally:
            os.chdir(old)


@test
def guard_runs_csv_today():
    def go(d):
        with open("runs.csv", "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([["date", "title"], [M.datetime.now(M.timezone.utc).date().isoformat(), "x"]])
        assert "runs.csv" in M.draft_created_today(FakeBlogger(), "1")
    in_tmp(go)


@test
def guard_api_draft_today_and_ignores_backups():
    def go(d):
        now = M.datetime.now(M.timezone.utc).isoformat()
        old = (M.datetime.now(M.timezone.utc) - M.timedelta(days=3)).isoformat()
        assert M.draft_created_today(FakeBlogger([{"title": "A real draft", "published": now}]), "1") != ""
        assert M.draft_created_today(FakeBlogger([{"title": "BACKUP before images: x", "published": now}, {"title": "Image test", "published": now}]), "1") == ""
        assert M.draft_created_today(FakeBlogger([{"title": "Older draft", "published": old}]), "1") == ""
    in_tmp(go)


@test
def guard_checks_any_given_day():
    def go(d):
        with open("runs.csv", "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([["date", "title"], ["2026-12-20", "x"], ["2026-12-19", "y"]])
        assert M.draft_created_today(FakeBlogger(), "1", "2026-12-20") != ""
        assert M.draft_created_today(FakeBlogger(), "1", "2026-12-22") == ""
        pub = "2026-12-21T01:30:00+00:00"
        assert M.draft_created_today(FakeBlogger([{"title": "New draft", "published": pub}]), "1", "2026-12-21") != ""
        assert M.draft_created_today(FakeBlogger([{"title": "New draft", "published": pub}]), "1", "2026-12-22") == ""
    in_tmp(go)


@test
def guard_never_blocks_on_api_error():
    in_tmp(lambda d: (lambda r: None if r == "" else (_ for _ in ()).throw(AssertionError(r)))(M.draft_created_today(FakeBlogger(boom=True), "1")))


@test
def guard_monday_and_force_exemptions_are_in_main():
    src = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
    assert 'not DRY_RUN and not os.environ.get("FORCE") and date.today().weekday() != 0' in src


# ------------------------------------------------------------------------------------------------------ log scrubbing
@test
def scrub_removes_quoted_headings_and_titles():
    msgs = ["section 'Secret Heading About Bots' is 400 words with no table", "vague internal anchor text: 'click here'",
            "exact primary keyword 'best trading journal app' missing from first 100 words", "FAQ must have exactly 4 H3 questions"]
    out = M.scrub(msgs)
    assert not any("Secret" in o or "journal" in o or "click here" in o for o in out), out
    assert out[3] == msgs[3]


@test
def generate_log_has_no_headings_or_titles():
    M.url_ok = lambda *a, **k: True
    M.polish = lambda body, art, pick: body
    M.editor = lambda art, body, pick: (90, [])
    M.expand = lambda art, pick: None
    long = "<p>" + "Traders weigh stop distance against account size. " * 70 + "</p>"
    html = ("<p>Learning zebra mating rituals starts with one idea.</p><h2>Secret Heading About Bots</h2>" + long + "".join("<h2>S%d</h2><p>short.</p>" % i for i in range(4))
            + "<h2>FAQ</h2>" + "".join("<h3>Q%d?</h3><p>a.</p>" % i for i in range(4)))
    M.write_article = lambda *a, **k: {"title": "Zebra Mating Rituals Explained", "meta_description": "m" * 152, "slug": "s", "html": html, "quick_answer": "",
                                      "labels": [], "widgets": {}, "visuals": [], "screenshots": [], "owner_questions": [], "claims_to_verify": []}
    pick = {"primary_keyword": "zebra mating rituals", "template": "explainer", "content_type": "evergreen", "secondary_keywords": [], "min_words": 300}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        M.generate(pick, {"name": "Risk Management"}, [], None, [])
    out = buf.getvalue()
    assert "Secret Heading" not in out and "zebra" not in out.lower() and "Zebra" not in out, out[:400]
    assert "Attempt 1" in out


@test
def dry_run_does_not_print_article_in_ci():
    src = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
    assert 'os.environ.get("GITHUB_ACTIONS")' in src and 'Article not printed in public logs' in src
    assert 'print("Draft saved.")' in src and "title=%r" not in src


# ----------------------------------------------------------------------------------------------- structure and affiliate
@test
def structure_repair_quick_answer_and_merge():
    p = lambda t: "<p>%s</p>" % t
    sec = lambda n, w=150: "<h2>Section %d</h2>" % n + p(("Sentence about section %d. " % n) * (w // 5))
    art = {"html": p("Intro about topic here.") + "<h2>What it is</h2>" + p("Forex is the market where currencies are exchanged. Prices move as banks, firms and traders buy and sell one currency against another. Most beginners start with a few major pairs and a demo account.") + sec(2),
           "quick_answer": ""}
    assert "REPAIRED" in M.ensure_quick_answer(art) and len(M.QA_PARA.findall(art["html"])) == 1
    art = {"html": p("Intro.") + "".join(sec(i, 100 + 30 * (i % 3)) for i in range(1, 9)) + "<h2>FAQ</h2><h3>q</h3><p>a</p>"}
    assert M.merge_sections(art) == 2 and len(re.findall("<h2", art["html"])) == 7 and "<h2>FAQ</h2>" in art["html"]


@test
def no_affiliate_text_survives_clean_body():
    html = "<p>Intro.</p><p>Tool I would start with: [AFFILIATE: charting platform]</p><p><em>Affiliate disclosure: some links may be affiliate links.</em></p><p>Keep me.</p>"
    out = M.clean_body(html)
    assert "AFFILIATE" not in out.upper() and "Keep me" in out, out


@test
def clean_affiliates_strips_only_what_it_should():
    import clean_affiliates as C
    html = "<!--\nMETA: x\nAFFILIATE PLACEHOLDERS TO REPLACE OR DELETE: [AFFILIATE: a]\n-->\n<p>Intro.</p><p><b>[Add your own view here, 2 to 3 lines, then delete this line]</b></p>\n<h2>A</h2><p>Keep this paragraph.</p>"
    new, counts, manual = C.clean(html)
    assert counts["owner_line"] == 1 and counts["comment_line"] == 1 and "Keep this paragraph" in new and C.structure(html)[:5] == C.structure(new)[:5]


if __name__ == "__main__":
    bad = [r for r in results if not r[1]]
    for name, ok, msg in results:
        print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "  <- " + msg))
    print("\n%d passed, %d failed" % (len(results) - len(bad), len(bad)))
    sys.exit(1 if bad else 0)
