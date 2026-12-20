import os, re, csv, json, math, time, random, html as htmlmod
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse
import requests
from google import genai
from google.genai import types
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

# ---- Edit these -------------------------------------------------------------
AUTHOR_NAME = "Faheem Jamal"
AUTHOR_BIO = "Faheem Jamal writes about forex, crypto, and stock markets, with a focus on risk management and trading discipline. Educational content only, not financial advice."
# -----------------------------------------------------------------------------

MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]


def load_symbols():
    """Only symbols that verify_symbols.py saw render without 'This symbol isn't available here' (see symbols.json)."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "symbols.json"), encoding="utf-8") as f:
            return json.load(f)["verified"]
    except Exception:
        return []


SYMBOLS = load_symbols()
ALLOW_DOMAINS = ["sec.gov", "cftc.gov", "investor.gov", "fca.org.uk", "nfa.futures.org",
                 "federalreserve.gov", "ecb.europa.eu", "bis.org", "tradingview.com"]
BANNED = ["guaranteed", "risk free", "risk-free", "sure profit", "buy now", "sell now"]
# Filler phrases that make posts read like generic AI text (compared in lower case, straight apostrophes).
VOICE_BANNED = ["in today's fast-paced world", "it is important to note", "it's important to note", "delve", "landscape",
                "comprehensive guide", "ultimate guide", "game-changer", "game changer", "unlock", "navigate the complexities",
                "whether you are a beginner or a seasoned trader", "whether you're a beginner or a seasoned trader"]
# Extra words that must not appear in the meta description (it is the search snippet, so filler hurts most there).
META_FILLER = re.compile(r"\b(?:ultimate|comprehensive|master(?:ing|s|ed)?|discover|unlock\w*|delve\w*|game[- ]changer|everything you need(?: to know)?|"
                         r"next level|supercharge\w*)\b", re.I)
# 'leverage' is a real trading term, so only the filler verb use is banned.
LEVERAGE_VERB = re.compile(r"\bto leverage\b|\b(?:can|will|should|could|may) leverage\b|\bleveraging\b|\bleverages\s+(?:the|your|its|a|an)\b")
FIRST_PERSON = re.compile(r"\b(?:i|we)(?:'ve| have)?\s+(?:personally\s+)?(?:tested|tried|used|traded|reviewed|compared|spent|found|noticed|learned|seen)\b"
                          r"|\bin my (?:own )?experience\b|\bmy (?:own )?(?:experience|testing|trades|account)\b|\bour (?:testing|tests|experience)\b"
                          r"|\bhands-on\b|\bwhen i (?:first|started|began)\b", re.I)
PRICE_FIG = re.compile(r"[$\u20ac\u00a3]\s?\d|\b\d[\d,.]*\s?(?:usd|dollars|euros|per month|/month|a month|/mo)\b", re.I)
MODIFIERS = ["how to", "what is", "best", "vs", "for beginners", "small account", "strategy", "example"]
WRITER_MODELS = ["gemini-3.5-flash", "gemini-3.5-flash-lite"]
NEWSLETTER_ENDPOINT = "https://script.google.com/macros/s/AKfycbw5zgsi2F95-r8xMqyw_DUr-OAJlX9YD9iglFp5lA3fSJt98ZFy4crxPHQrBIv-iMOcSw/exec"  # the only place the URL lives; build_popup.py reads it from here
CHECKLIST_URL = "/p/trading-checklist.html"
PRIVACY_URL = "/p/privacy-policy.html"
DISCLAIMER = ("<p><em>Disclaimer: this content is educational and is not financial advice. "
              "Trading involves risk of loss.</em></p>")
MIN_WORDS, MAX_WORDS, PASS_SCORE = 1400, 2200, 80
TIMELY_MIN, TIMELY_MAX = 1000, 1800
# Topic score = weighted sum of 0-10 sub-scores (weights add up to 100).
W_WINNABILITY, W_INTENT, W_MONETIZATION, W_CLUSTER_GAP, W_FRESHNESS = 30, 20, 25, 15, 10
GSC_BONUS = 5
# Weekly content mix. "timely" is only produced on Mondays (weekly market preview).
MIX = {"evergreen": 0.6, "comparison": 0.2, "timely": 0.2}
SIM_LIMIT = 0.6   # reject a draft whose cosine similarity to any existing post reaches this
BROKER_CLAIM = re.compile(r"\b(best|top)\s+(?:[a-z-]+\s+){0,2}brokers?\b", re.I)
VAGUE_ANCHORS = {"here", "click here", "read more", "this post", "this article", "this link", "link", "more"}
STOP = set("the and for with that this from your you can will not are was has have but their what when which how into than "
           "more also its they them then these those our out any all one two use used using may often such each other".split())
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

DRY_RUN = os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "yes")
USE_GSC = os.environ.get("USE_GSC", "").strip().lower() in ("1", "true", "yes")

try:
    import visuals as V
except Exception as e:   # matplotlib missing etc.: posts are still saved, just without images
    V = None
    print("WARNING: image library unavailable:", str(e)[:100])
IMAGE_REPO = os.environ.get("GITHUB_REPOSITORY") or "AbishaGill/Blogger"   # public repo served through jsDelivr
MAX_VISUALS = 4
MAX_COMPARISON_VISUALS = 2
# Concept diagrams allowed in comparison/tool posts (never tool interfaces, prices, rankings or fake screenshots), with the words
# the post text must contain for the diagram to be justified.
COMPARISON_CONCEPTS = {"risk-reward-box": ["risk-reward", "risk reward", "risk/reward"], "position-size-diagram": ["position size", "position sizing"],
                       "support-and-resistance": ["support", "resistance"], "candlestick-anatomy": ["candlestick", "candle"],
                       "trend-channel": ["channel", "trendline", "trend line"]}
VISUAL_MARK = re.compile(r"<!--\s*VISUAL:([a-z-]+)\s*-->")
SHOT_MARK = re.compile(r"<!--\s*SCREENSHOT:(.*?)-->", re.S)

client = genai.Client()
CFG = types.GenerateContentConfig(response_mime_type="application/json")


# ---------- helpers ----------------------------------------------------------
def scrub(x):
    """Public workflow logs must not contain post titles, headings, keywords or anchor text: quoted text inside a message is replaced by '...'."""
    if isinstance(x, (list, tuple)):
        return [scrub(i) for i in x]
    return re.sub(r"'[^']*'|\"[^\"]*\"", "'...'", str(x))


def ask(prompt, models=None):
    last = None
    for attempt in range(6):
        for m in (models or MODELS):
            try:
                return client.models.generate_content(model=m, contents=prompt, config=CFG).text
            except Exception as e:
                last = e
                print("Retry", attempt + 1, m, str(e)[:100])
        time.sleep(20 * (attempt + 1))
    raise last


def parse(t):
    t = t.strip()
    starts = [i for i in (t.find("{"), t.find("[")) if i != -1]
    end = max(t.rfind("}"), t.rfind("]"))
    t = t[min(starts):end + 1]
    try:
        return json.loads(t, strict=False)
    except json.JSONDecodeError:
        return json.loads(re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", t), strict=False)


def words(s):
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 3}


def overlap(a, b):
    a, b = words(a), words(b)
    return len(a & b) / len(a | b) if a and b else 0.0


def too_close(topic, titles, limit=0.6):
    for t in titles:
        if overlap(topic, t) >= limit:
            return t
    return None


def text_of(h):
    h = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", h, flags=re.S | re.I)
    return htmlmod.unescape(re.sub(r"<[^>]+>", " ", h))


def get_existing(blogger, blog_id):
    posts, token = [], None
    while True:
        r = blogger.posts().list(blogId=blog_id, status="LIVE", maxResults=500, fetchBodies=True,
                                 pageToken=token, fields="nextPageToken,items(title,url,labels,content)").execute()
        posts += [{"title": p["title"], "url": p["url"], "labels": p.get("labels", []),
                   "text": " ".join(text_of(p.get("content", "")).split())[:12000]}
                  for p in r.get("items", [])]
        token = r.get("nextPageToken")
        if not token:
            return posts


# ---------- similarity guard (standard library only) -------------------------
def tf(text):
    return Counter(w for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in STOP)


def cosine(a, b):
    num = sum(v * b[k] for k, v in a.items() if k in b)
    den = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return num / den if den else 0.0


def max_similarity(text, existing):
    v = tf(text)
    best = (0.0, "")
    for p in existing:
        if p.get("text"):
            c = cosine(v, tf(p["text"]))
            if c > best[0]:
                best = (c, p["title"])
    return best


# ---------- topic engine -----------------------------------------------------
def in_cluster(c, title, labels=()):
    t = title.lower()
    return any(l.lower() == c["name"].lower() for l in labels) or any(m in t for m in c["match"])


def pick_cluster(clusters, existing, used):
    titles = [p["title"] for p in existing]
    best = None
    for c in clusters:
        n = sum(1 for p in existing if in_cluster(c, p["title"], p["labels"]))
        n += sum(1 for k in used if in_cluster(c, k) and not too_close(k, titles))  # pending drafts
        ratio = n / c["target"]
        print("Cluster %-18s %3d / %d" % (c["name"], n, c["target"]))
        if best is None or ratio < best[0]:
            best = (ratio, c)
    return best[1], best[0]


def autocomplete(cluster):
    seeds = random.sample(cluster["seeds"], min(3, len(cluster["seeds"])))
    mods = random.sample(MODIFIERS, 4)
    out = []
    for s in seeds:
        for m in mods:
            q = f"{m} {s}" if m in ("how to", "what is", "best") else f"{s} {m}"
            try:
                r = requests.get("https://suggestqueries.google.com/complete/search",
                                 params={"client": "firefox", "q": q}, headers=UA, timeout=8)
                out += r.json()[1]
            except Exception:
                pass
    out = list(dict.fromkeys(x.strip() for x in out if len(x.split()) >= 3))
    print("Autocomplete phrases:", len(out))
    return out[:60]


def write_refresh(band, lowctr):
    """REFRESH.md: pages at positions 8-30 and pages with high impressions but low CTR, with suggested new title and meta."""
    rows = {}
    for p in band + lowctr:
        rows[p["url"]] = p
    rows = sorted(rows.values(), key=lambda p: -p["imp"])[:12]
    sug = {}
    if rows:
        try:
            out = parse(ask("""You are a senior SEO. For each page suggest a better title (under 60 chars, main keyword first, specific benefit,
no clickbait, no invented numbers) and meta description (150-155 chars). Educational trading blog, no profit promises.
Pages: %s
Return JSON list: [{"url": "...", "new_title": "...", "new_meta": "..."}]""" % json.dumps(
                [{"url": p["url"], "title": p["title"], "position": round(p["pos"], 1), "ctr_percent": round(p["ctr"] * 100, 2)} for p in rows])))
            sug = {x["url"]: x for x in out}
        except Exception:
            pass

    def lines(items, why):
        o = []
        for p in items:
            x = sug.get(p["url"], {})
            o.append("- [%s](%s): position %.1f, %d impressions, CTR %.2f%%\n  - Suggested title: %s\n  - Suggested meta: %s\n"
                     % (p["title"], p["url"], p["pos"], p["imp"], p["ctr"] * 100, x.get("new_title", "(none)"), x.get("new_meta", "(none)")))
        return "".join(o) or "- none this week\n"
    with open("REFRESH.md", "w", encoding="utf-8") as f:
        f.write("# Posts to refresh\n\nGenerated %s. Edit titles and meta by hand in Blogger (HTML view), then update the post.\n\n" % date.today())
        f.write("## Positions 8 to 30 (a small push can reach page 1)\n\n" + lines(sorted(band, key=lambda p: p["pos"])[:12], "band"))
        f.write("\n## High impressions, low CTR (rewrite title and meta)\n\n" + lines(sorted(lowctr, key=lambda p: -p["imp"])[:12], "ctr"))


def gsc_data(creds, blog_url, existing, used):
    """Optional Search Console data. Skips silently if the token lacks the scope."""
    if not USE_GSC:
        return []
    try:
        sc = build("searchconsole", "v1", credentials=creds)
        host = urlparse(blog_url).netloc
        site = next((s["siteUrl"] for s in sc.sites().list().execute().get("siteEntry", [])
                     if host in s["siteUrl"]), None)
        if not site:
            return []
        end = date.today() - timedelta(days=3)
        body = {"startDate": str(end - timedelta(days=90)), "endDate": str(end), "rowLimit": 1000}
        titles = [p["title"] for p in existing]
        rows = sc.searchanalytics().query(siteUrl=site, body={**body, "dimensions": ["query"]}).execute().get("rows", [])
        queries = [r["keys"][0] for r in rows
                   if r["impressions"] >= 50 and 8 <= r["position"] <= 30
                   and not too_close(r["keys"][0], titles + used, 0.5)][:15]
        if date.today().weekday() == 0 or not os.path.exists("REFRESH.md"):   # weekly
            rows = sc.searchanalytics().query(siteUrl=site, body={**body, "dimensions": ["page"]}).execute().get("rows", [])
            by_url = {p["url"]: p["title"] for p in existing}
            pages = [{"url": r["keys"][0], "title": by_url[r["keys"][0]], "imp": int(r["impressions"]),
                      "ctr": r["ctr"], "pos": r["position"]} for r in rows if r["keys"][0] in by_url]
            write_refresh([p for p in pages if 8 <= p["pos"] <= 30 and p["imp"] >= 50],
                          [p for p in pages if p["imp"] >= 200 and p["ctr"] < 0.015])
            print("REFRESH.md written")
        return queries
    except Exception:
        return []


def choose_type(today=None):
    """Weekly mix: Monday = timely weekly preview; other days balance evergreen vs comparison toward the 60/20 targets."""
    today = today or date.today()
    if today.weekday() == 0:
        return "timely"
    hist = []
    if os.path.exists("runs.csv"):
        try:
            hist = [r.get("content_type", "") for r in list(csv.DictReader(open("runs.csv", encoding="utf-8")))[-10:]]
        except Exception:
            hist = []
    def deficit(t):
        return MIX[t] - (hist.count(t) + MIX[t] * 4) / (len(hist) + 4)
    return max(("evergreen", "comparison"), key=deficit)


TYPE_HINT = {
    "evergreen": "evergreen how-to or explainer posts that answer one beginner or intermediate question",
    "comparison": "comparison or tool posts (X vs Y, which tool or approach fits which trader)",
}


def strategist(cluster, ctype, pillar_exists, auto, gsc_q, titles, used, rejected):
    mode = ("Write supporting posts for this cluster (the pillar already exists)." if pillar_exists else
            "The cluster PILLAR is missing: all 5 candidates must be broad pillar-style guides for: " + cluster["pillar_topic"])
    out = parse(ask(f"""Act as a senior SEO strategist with 15 years of experience running a trading education blog
monetized with AdSense. Cluster: {cluster['name']}. {mode}
Content type wanted this time: {TYPE_HINT[ctype]}.
Real search phrases (Google autocomplete): {json.dumps(auto)}
Search Console queries ranking at positions 8-30 that no post targets (prefer these): {json.dumps(gsc_q)}
Existing post titles (avoid overlap and cannibalization): {json.dumps(titles[-250:])}
Already used keywords: {json.dumps(used[-100:])}
Rejected this run: {json.dumps(rejected)}
Return a JSON list of exactly 5 candidates. Each has keys:
primary_keyword (4+ words, a real searchable phrase), secondary_keywords (5-8 strings), search_intent,
why_winnable, difficulty ("low"|"medium"|"high"), cannibalization_risk ("low"|"medium"|"high"), cluster,
winnability (0-10, long-tail and low competition = high), intent_match (0-10, clear intent a page can satisfy),
monetization_score (0-10, high-value finance topic with strong advertiser demand), freshness (0-10, evergreen=5, current interest higher).
Educational topics only, no signals."""))
    return out if isinstance(out, list) else out.get("candidates", [])


def score_topic(c, gap10, gsc_hit):
    g = lambda k: max(0.0, min(10.0, float(c.get(k, 5))))
    parts = {"winnability": W_WINNABILITY * g("winnability") / 10, "intent": W_INTENT * g("intent_match") / 10,
             "monetization": W_MONETIZATION * g("monetization_score") / 10,
             "cluster_gap": W_CLUSTER_GAP * gap10 / 10, "freshness": W_FRESHNESS * g("freshness") / 10}
    if gsc_hit:
        parts["gsc_bonus"] = GSC_BONUS
    return round(min(100.0, sum(parts.values())), 1), {k: round(v, 1) for k, v in parts.items()}


def choose(cands, titles, used, gsc_q, gap10, rejected):
    ok = []
    for c in cands:
        try:
            kw = c["primary_keyword"].strip()
            if c.get("difficulty", "").lower() == "high" or c.get("cannibalization_risk", "").lower() != "low":
                continue
            if len(kw.split()) < 4 or too_close(kw, titles + used + rejected):
                continue
            sc, parts = score_topic(c, gap10, any(overlap(kw, q) >= 0.5 for q in gsc_q))
            c["topic_score"], c["breakdown"] = sc, parts
            ok.append((sc, c))
        except Exception:
            continue
    return max(ok, key=lambda x: x[0])[1] if ok else None


def pick_topic(existing, used, creds, blog_url, ctype, rejected):
    titles = [p["title"] for p in existing]
    clusters = json.load(open("clusters.json", encoding="utf-8"))
    if ctype == "timely" and "weekly forex market preview %s" % date.today().isoformat() in used:
        ctype = "evergreen"
    if ctype == "timely":
        cluster = next((c for c in clusters if c["name"] == "Forex Basics"), clusters[0])
        ratio = 1.0
    else:
        cluster, ratio = pick_cluster(clusters, existing, used)
    print("Chosen cluster:", cluster["name"], "| content type:", ctype)
    gap10 = 10 * (1 - min(1.0, ratio))
    pillar_post = max(existing, key=lambda p: overlap(cluster["pillar_keyword"], p["title"]), default=None)
    pillar_url = pillar_post["url"] if pillar_post and overlap(cluster["pillar_keyword"], pillar_post["title"]) >= 0.5 else None
    pillar_exists = bool(pillar_url) or cluster["pillar_keyword"] in used
    gsc_q = gsc_data(creds, blog_url, existing, used)

    if ctype == "timely":
        d = date.today()
        return {"primary_keyword": "weekly forex market preview", "used_key": "weekly forex market preview %s" % d.isoformat(),
                "secondary_keywords": ["forex weekly outlook", "economic calendar this week", "major currency pairs",
                                       "market sessions", "central bank events"],
                "search_intent": "timely informational", "why_winnable": "recurring weekly post that uses the live chart and calendar",
                "difficulty": "low", "cluster": cluster["name"], "content_type": "timely", "min_words": TIMELY_MIN,
                "week_label": d.strftime("%B ") + str(d.day), "topic_score": "fixed", "breakdown": {}}, cluster, pillar_url

    if os.path.exists("topics_seed.txt"):   # owner seed file first
        for line in open("topics_seed.txt", encoding="utf-8"):
            kw = line.strip()
            if kw and not kw.startswith("#") and kw not in used and kw not in rejected and not too_close(kw, titles):
                print("Topic taken from the seed file")
                return {"primary_keyword": kw, "secondary_keywords": [], "search_intent": "from owner seed file",
                        "why_winnable": "owner picked it from Search Console", "difficulty": "n/a",
                        "cluster": cluster["name"], "content_type": ctype, "topic_score": "seed", "breakdown": {}}, cluster, pillar_url
    auto = []
    try:
        auto = autocomplete(cluster)
    except Exception:
        print("Autocomplete failed, using model-only ideas.")
    rej = list(rejected)
    for _ in range(3):
        cands = strategist(cluster, ctype, pillar_exists, auto, gsc_q, titles, used, rej)
        pick = choose(cands, titles, used, gsc_q, gap10, rejected)
        if pick:
            pick["content_type"] = ctype
            return pick, cluster, pillar_url
        rej += [c.get("primary_keyword", "") for c in cands]
        print("No candidate passed the filters, retrying.")
    raise SystemExit("No acceptable topic found")


# ---------- article ----------------------------------------------------------
def is_trading(p):
    clusters = json.load(open("clusters.json", encoding="utf-8"))
    return any(in_cluster(c, p["title"], p["labels"]) for c in clusters) or bool(re.search(
        r"\b(trading|traders?|forex|stocks?|stock market|crypto|investing|investors?|brokers?)\b", p["title"], re.I)
        and not re.search(r"\blive ?stock\b", p["title"], re.I))


def related_candidates(topic, existing, pillar_url, n=25):
    existing = [p for p in existing if is_trading(p) or p["url"] == pillar_url]
    scored = sorted(existing, key=lambda p: -overlap(topic, p["title"] + " " + " ".join(p["labels"])))[:n]
    out = [{"title": p["title"], "url": p["url"], "pillar": p["url"] == pillar_url}
           for p in scored if overlap(topic, p["title"] + " " + " ".join(p["labels"])) > 0.04 or p["url"] == pillar_url]
    if pillar_url and not any(o["pillar"] for o in out):
        pp = next(p for p in existing if p["url"] == pillar_url)
        out.insert(0, {"title": pp["title"], "url": pp["url"], "pillar": True})
    return out


def choose_template(pick, cluster, pillar_url, used):
    """comparison/best-of, how-to, explainer, weekly preview or pillar guide."""
    ctype, kw = pick.get("content_type", "evergreen"), pick["primary_keyword"].lower()
    if ctype == "timely":
        return "weekly preview"
    if overlap(kw, cluster["pillar_keyword"]) >= 0.5 or (ctype == "evergreen" and not pillar_url and cluster["pillar_keyword"] not in used):
        return "pillar guide"
    if ctype == "comparison" or re.search(r"\b(vs|versus|compared?|comparison|alternatives?|best)\b", kw):
        return "comparison"
    if re.search(r"\bhow (to|do|can|should)\b|\bsteps?\b|\bstrateg(y|ies)\b|\bsetup\b|\bplan\b", kw):
        return "how-to"
    return "explainer"


TEMPLATES = {
    "comparison": """TEMPLATE: comparison or best-of post. Compare 2 to 4 options (tools, platforms, order types, indicators or approaches). Sections:
 - one H2 that opens with a <table>: rows are REAL decision criteria (for example charting depth, supported markets, order types, data and export options,
   learning curve, community and support, how the cost is structured in general terms), columns are the options. Cells are short and factual.
 - one H2 per option with three <h3> parts: Pros, Cons, Who should not choose it. Be honest, including real weaknesses.
 - one H2 with a clear verdict: which type of trader should pick which option, and when to pick none of them.
 - FAQ.
 Use only well-documented, stable features. NEVER state a price, fee, plan limit, number of indicators or any figure for a product. Tell the reader to
 check current pricing and limits on the official site. Do not rank brokers and never write 'best broker' or 'top broker'.
 List every feature or pricing claim you made in the JSON key claims_to_verify (short strings, e.g. 'Platform X offers backtesting').""",
    "how-to": """TEMPLATE: how-to post. Sections: why it matters in plain words; the steps as a numbered <ol> with 1-2 sentences per step; a worked example in its
 own H2 whose first sentence says 'Hypothetical example:' (round, obviously made-up numbers and plain arithmetic, never real prices);
 common mistakes; a short routine or checklist the reader can copy; FAQ.""",
    "explainer": """TEMPLATE: explainer post. Sections: a plain definition; how it works step by step; where traders actually meet it; common misunderstandings;
 limits and risks; a short hypothetical illustration labelled 'Hypothetical example:'; FAQ.""",
    "pillar guide": """TEMPLATE: pillar guide for the cluster. The outline is FIXED, do not add, split or rename the roles of sections. Write EXACTLY 6 <h2> sections
 before the FAQ, in this order, and nothing else:
 H2 #1 definition: what it is, in plain words.
 H2 #2, #3, #4 the three core sections (the three most important sub-topics, each useful on its own and pointing to a deeper supporting post from the
   internal links list where one exists).
 H2 #5 common mistakes.
 H2 #6 next steps: where to start (a short routine or checklist).
 The FAQ is the 7th and last <h2>. That makes 7 <h2> in total. Use <h3> for any further structure inside a section. Include one <table> or numbered
 process that summarises the topic, inside one of the core sections.""",
    "weekly preview": """TEMPLATE: weekly market preview. Qualitative only: how to prepare for the week, which regular event types (central bank decisions, inflation, jobs data,
 market sessions) tend to move markets and how to read the calendar widget. NO price targets, NO price levels, NO predictions, NO signals,
 NO claimed specific events or dates; tell the reader to check the live calendar. Title like 'Weekly Forex Market Preview: Week of {week}'.""",
}

PATTERN_BLOCK = """PATTERN POSTS: explain at most 4 chart patterns (each gets one diagram). Give each pattern its own <h3> (under an H2 for reversal or continuation patterns).
 For every pattern: (1) 'How to spot it' as a numbered <ol> of exactly 3 rules; (2) one short paragraph on what confirms it and what invalidates it;
 (3) one short paragraph on where it fails; (4) a paragraph that starts 'Hypothetical example:' (round, made-up numbers or none); then the marker
 <!--VISUAL:type--> for that pattern. Add an H2 about common mistakes. Right before the FAQ add one sentence starting 'Next read:' with one link to a related post from the list."""


def is_pattern_post(pick):
    return bool(re.search(r"pattern|candlestick|head and shoulders|triangle|\bflags?\b|wedge|cup and handle|double (?:top|bottom)|support and resistance|channel",
                          pick["primary_keyword"], re.I))


CALENDAR_CCY = ["USD", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD"]


def write_article(pick, cluster, cands, labels, prior=None, feedback=None):
    revise = ""
    if prior:
        revise = f"""
REVISION: improve the previous draft instead of starting over. Fix every issue below and keep what already works.
Issues: {json.dumps(feedback)}
Previous draft html: {prior['html']}
"""
    ctype = pick.get("content_type", "evergreen")
    tpl = pick.get("template", "explainer")
    mn, mx = (pick.get("min_words", MIN_WORDS), TIMELY_MAX if ctype == "timely" else MAX_WORDS)
    tpl_text = TEMPLATES[tpl].replace("{week}", pick.get("week_label", ""))
    if is_pattern_post(pick) and tpl != "comparison":
        tpl_text += "\n" + PATTERN_BLOCK
    vtypes = list(V.LIBRARY) if V else []
    h2_rule = ("Exactly 7 <h2> in total: the 6 fixed sections above plus the FAQ." if tpl == "pillar guide"
               else "5 to 7 <h2> in total including the FAQ.")
    return parse(ask(models=WRITER_MODELS, prompt=f"""You are a senior finance writer with 12+ years of experience writing for retail investors, and an SEO professional.
Write one educational blog article for primary keyword: "{pick['primary_keyword']}".
Secondary keywords: {json.dumps(pick.get('secondary_keywords', []))}. Search intent: {pick.get('search_intent', '')}. Cluster: {cluster['name']}.
{tpl_text}

OUTPUT: an HTML body only (no h1, html or body tags), plain formatting, in this order:
1. Intro: 2-3 short sentences, under 80 words, containing the exact primary keyword once.
2. Do NOT write a Quick answer paragraph or a 'Key takeaways' section in the html. The Quick answer goes in the JSON field quick_answer (see the end),
   and the system inserts it right after the intro.
3. The body sections from the template. {h2_rule} <h3> where useful. Paragraphs of 2-3 sentences.
4. <h2>FAQ</h2> with exactly 4 questions as <h3>, phrased as people search, each with a short answer paragraph. Nothing after the FAQ.
Do NOT write a risk disclaimer, a conclusion about disclaimers, an author line, chart or calendar markers, or any 'add your view' line: the system adds those.

HEADINGS AND TITLE: natural, written for humans. The exact primary keyword appears in the title, in the intro and in at most TWO headings in total; other
headings use plain wording or secondary keywords. No stuffed phrases (bad: 'Best Risk Management Strategy Trading Framework'). Title under 60 characters
and something a person would click.

VOICE: write like an experienced finance editor: specific nouns, varied sentence length, a clear point of view stated as editorial judgement
('Most beginners are better served by...'), concrete explanations, no generic filler, no padding. Never use these phrases: in today's fast-paced world,
it is important to note, delve, landscape, leverage (as a verb; the trading term 'leverage' is fine), comprehensive guide, ultimate guide,
game-changer, unlock, navigate the complexities, whether you are a beginner or a seasoned trader. Never use the words: {BANNED}.
NEVER claim first-person testing or experience (no 'I tested', 'I used', 'in my experience', 'we found'): the owner adds their own view separately.
Do not state prices, fees or plan limits for any product. Only mention well-documented features. No invented anecdotes.
Length: about {mn + 300} words ({mn} minimum, {mx} maximum); each H2 needs 150-250 words of substance.

VISUALS: no section may run longer than about 250 words without a table, a list or a visual; one idea per section. Diagrams are drawn by code from this library:
{vtypes}. Return up to {MAX_VISUALS} in the JSON key visuals and put the marker <!--VISUAL:type--> on its own line right after the paragraph in the section it
belongs to. Use a diagram only when it teaches what that section explains; a post that explains chart patterns needs one for EVERY pattern it explains.
Risk posts may use risk-reward-box or position-size-diagram; candlestick posts may use candlestick-anatomy, doji, hammer or engulfing.
caption = one plain sentence saying what the diagram shows (no prices, no statistics); alt_text = descriptive, uses the topic naturally.
Aim for 2 to {MAX_VISUALS} diagrams when the topic allows; never pad.
Comparison, tool and platform posts: NEVER draw tool interfaces, prices, rankings or fake screenshots. You may add 1 or 2 concept diagrams ONLY from
{", ".join(COMPARISON_CONCEPTS)}, and only when a section really explains that concept in words (for example a position sizing section gets position-size-diagram);
if no concept fits, visuals = []. Always also place 1 to 3 markers <!--SCREENSHOT:describe the exact screenshot the owner should take-->
where a screenshot would help, and list the same descriptions in the JSON key screenshots. Never invent a screenshot or describe one as if it existed.

LINKS
- Up to 5 internal links (aim for 3), natural sentences, descriptive anchor text, exact URLs only from this list. If an entry has pillar=true, link it.
  Link only when the linked post is genuinely about the same trading subject. NEVER draw analogies to non-trading topics and never link
  unrelated posts; fewer links beats an irrelevant link. The whole article stays strictly on trading.
  {json.dumps(cands)}
- 1 to 2 external links to authority pages ONLY on these domains: {ALLOW_DOMAINS}. Only link URLs you are certain exist
  (a domain homepage is safest, e.g. https://www.investor.gov/). Otherwise skip.
HARD RULES: never give buy/sell signals, never promise profit, never claim 'best broker' or 'top broker', never invent prices, statistics, dates or study names
(generic numbers only if clearly labelled as hypothetical examples).
{revise}
Return JSON with keys, in this order:
quick_answer (WRITE THIS FIRST, before the html: 40 to 60 words, 2-3 sentences that answer the title question directly; for a comparison say who should pick what;
  plain text, no heading, no 'Quick answer:' label, no links),
title, meta_description (150-155 characters exactly), slug (short, lowercase-hyphenated), html,
labels (2-3 topical labels such as 'Position Sizing'; reuse existing ones where relevant: {json.dumps(labels)}; NEVER a ticker, symbol or exchange name),
widgets: {{"chart": one of {SYMBOLS} or null, "calendar": true or false, "calendar_currencies": subset of {CALENDAR_CCY}, "reason": one line}}.
  Chart ONLY if the article is about a specific market or instrument (a forex pair, gold, bitcoin, an index) or is a market preview, else null.
  Calendar ONLY for news trading, economic events, central banks or trading-session timing, else false. Tools, platforms, comparisons, psychology and
  generic how-to posts get neither.
visuals: [{{"type": one of the library, "caption": "...", "alt_text": "..."}}] as described above,
screenshots: list of screenshot descriptions (comparison posts only, else []),
owner_questions: exactly 3 specific questions for the blog owner about THIS article's topic (what did you personally use, what surprised you,
  what mistake did you make), so a short personal note takes 2 minutes,
claims_to_verify: list of every product feature or pricing claim in the article (empty list if none),
image_query (2-3 words), image_alt (natural alt text)."""))


_url_cache = {}


def url_ok(u, internal=False):
    """External: must return 200. Internal (URLs from the Blogger API): only a real 404/410 counts as broken,
    because Blogger may throttle or redirect requests from CI runners."""
    if u not in _url_cache:
        try:
            r = requests.get(u, headers=UA, timeout=12, allow_redirects=True, stream=True)
            _url_cache[u] = (r.status_code not in (404, 410)) if internal else r.status_code == 200
            r.close()
        except Exception:
            _url_cache[u] = internal
    return _url_cache[u]


def host_allowed(u):
    h = (urlparse(u).hostname or "").lower()
    return any(h == d or h.endswith("." + d) for d in ALLOW_DOMAINS)


def vet_links(body, internal):
    removed = []

    def fix(m):
        u = m.group(1).split("#")[0]
        good = (u in internal and url_ok(u, True)) or (host_allowed(u) and url_ok(u))
        if not good:
            removed.append(u)
        return m.group(0) if good else m.group(2)
    body = re.sub(r'<a\s[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', fix, body, flags=re.S)
    return body, removed


def fit_meta(m):
    m = " ".join(m.split())
    if len(m) > 155:
        m = m[:155].rsplit(" ", 1)[0].rstrip(",;:- ")
        m = m if m.endswith(".") else m.rstrip(".") + "."
    return m


def meta_filler(m):
    """Banned or filler words found in a meta description (same list as the body, plus META_FILLER)."""
    low = norm(m.lower())
    hit = [b for b in BANNED + VOICE_BANNED if b in low]
    if LEVERAGE_VERB.search(low):
        hit.append("leverage (as a verb)")
    hit += [x.group(0).lower() for x in META_FILLER.finditer(low)]
    return list(dict.fromkeys(hit))


def repair_meta(art, pick):
    for _ in range(3):
        n = len(art["meta_description"])
        bad = meta_filler(art["meta_description"])
        if 150 <= n <= 155 and not bad:
            return
        try:
            r = parse(ask(f"""Rewrite this meta description to be 150-155 characters long (count carefully, it is currently {n}).
Keep the keyword "{pick['primary_keyword']}", make it a compelling search snippet, no quotes. Plain, specific wording; never use these words: {", ".join(bad) or "ultimate, comprehensive, master, discover, unlock"}.
Current: {art['meta_description']}
Return JSON: {{"meta_description": "..."}}"""))
            art["meta_description"] = fit_meta(r["meta_description"])
        except Exception:
            return


def ensure_internal_links(body, cands, internal, need=3):
    need = min(need, len(cands))
    have = {u.split("#")[0] for u in re.findall(r'<a\s[^>]*?href="([^"]+)"', body)} & internal
    pool = [c for c in cands if c["url"] not in have and url_ok(c["url"], True)]
    pillar = [c for c in pool if c["pillar"]]
    others = [c for c in pool if not c["pillar"]]
    extra = (pillar + others[:max(0, need - len(have) - len(pillar))])[:max(0, 5 - len(have))]
    if not extra:
        return body
    block = "<h3>Related reading</h3><ul>" + "".join(
        '<li><a href="%s">%s</a></li>' % (c["url"], htmlmod.escape(c["title"])) for c in extra) + "</ul>"
    return place(body, "<!--CALENDAR-->", block + "<!--CALENDAR-->", r"<h2[^>]*>\s*(FAQ|Frequently)", False)


QA_PARA = re.compile(r"<p[^>]*>\s*(?:<[^>]+>\s*)*Quick answer.*?</p>", re.S | re.I)
STRUCTURAL_FAILS = ("H2 sections", "Quick answer")       # repaired in code, never a reason to regenerate


def _sentences(t):
    return [x for x in re.split(r"(?<=[.!?])\s+", " ".join(t.split())) if x]


def build_quick_answer(body):
    """A Quick answer made from the model's own text: the first paragraph under the first <h2>, else the intro. Whole sentences, 40-60 words."""
    paras = []
    m = re.search(r"<h2[^>]*>.*?</h2>(.*)", body, re.S | re.I)
    if m:
        paras += re.findall(r"<p[^>]*>(.*?)</p>", m.group(1), re.S | re.I)[:1]
    paras += re.findall(r"<p[^>]*>(.*?)</p>", body, re.S | re.I)[:1]
    for para in paras:
        sents = _sentences(text_of(para))
        out = []
        for x in sents:
            if len(" ".join(out + [x]).split()) > 60 or len(out) == 3:
                break
            out.append(x)
        if len(out) >= 2 and len(" ".join(out).split()) >= 30:
            return " ".join(out)
    return ""


def ensure_quick_answer(art):
    """The Quick answer comes from the JSON field and is inserted by code right after the intro; the model cannot forget it.
    Returns a note (what was done) for the log."""
    body = art["html"]
    given = " ".join(text_of(str(art.get("quick_answer") or "")).split())
    given = re.sub(r"^quick answer:?\s*", "", given, flags=re.I)
    ok = lambda t: 30 <= len(t.split()) <= 70 and 2 <= sentence_count(t) <= 3
    note = "from the model's quick_answer field"
    if not ok(given):
        existing = QA_PARA.search(body)
        got = re.sub(r"^quick answer:?\s*", "", " ".join(text_of(existing.group(0)).split()), flags=re.I) if existing else ""
        if ok(got):
            return "kept the model's own Quick answer paragraph"
        trimmed = []
        for x in _sentences(got):                     # the model's paragraph is too long: keep whole sentences up to 3 and 60 words
            if len(" ".join(trimmed + [x]).split()) > 60 or len(trimmed) == 3:
                break
            trimmed.append(x)
        if got and ok(" ".join(trimmed)):
            given, note = " ".join(trimmed), "REPAIRED in code: trimmed the model's own Quick answer paragraph"
        else:
            given = build_quick_answer(QA_PARA.sub("", body))
            note = "REPAIRED in code: built from the model's own opening text"
        if not ok(given):
            return "no usable Quick answer (the quality gate will flag it)"
    body = QA_PARA.sub("", body)
    para = "<p><strong>Quick answer:</strong> %s</p>" % htmlmod.escape(given, quote=False)
    m = re.search(r"</p>", body)
    art["html"] = (body[:m.end()] + para + body[m.end():]) if m else para + body
    return note


def merge_sections(art, limit=7):
    """Too many <h2>: merge the two shortest adjacent sections (never the FAQ) by turning the second heading into an <h3>. Returns the merge count."""
    merged = 0
    while True:
        body = art["html"]
        h2s = list(re.finditer(r"<h2[^>]*>(.*?)</h2>", body, re.S | re.I))
        if len(h2s) <= limit:
            return merged
        spans = []
        for i, h in enumerate(h2s):
            end = h2s[i + 1].start() if i + 1 < len(h2s) else len(body)
            spans.append((h, len(text_of(body[h.end():end]).split()), text_of(h.group(1)).strip().lower().startswith(("faq", "frequently"))))
        best = None
        for i in range(len(spans) - 1):
            if spans[i][2] or spans[i + 1][2]:
                continue
            size = spans[i][1] + spans[i + 1][1]
            if best is None or size < best[0]:
                best = (size, i + 1)
        if best is None:
            return merged
        h = spans[best[1]][0]
        body = body[:h.start()] + "<h3>" + h.group(1) + "</h3>" + body[h.end():]
        art["html"] = body
        merged += 1


def repair_structure(art, quiet=False):
    """Repairs in code the two failures that used to burn retries: missing Quick answer and too many <h2>. Log lines say what was done."""
    note = ensure_quick_answer(art)
    n = merge_sections(art)
    if n or not quiet:
        print("Structure: Quick answer %s%s" % (note, ("; merged %d pair(s) of sections to get to 7 H2 or fewer" % n) if n else ""))


def expand(art, pick):
    MIN_WORDS = pick.get("min_words", globals()["MIN_WORDS"])
    for _ in range(2):
        body = art["html"]
        n = len(text_of(body).split())
        if n >= MIN_WORDS + 60:
            return
        sections = max(1, -(-(MIN_WORDS + 150 - n) // 230))
        heads = re.findall(r"<h2[^>]*>(.*?)</h2>", body, flags=re.S)
        room = 7 - len(heads)
        if room < sections:
            kind = ("%d NEW <h2> sections" % room if room > 0 else "NEW <h3> subsections only (no new <h2>)")
            sections = max(room, 0) or sections
        else:
            kind = "%d NEW <h2> sections" % sections
        try:
            r = parse(ask(models=WRITER_MODELS, prompt=f"""The trading article about "{pick['primary_keyword']}" is {n} words, too short.
Write {kind} (about {sections} blocks, each 230-300 words, with <h3> or a <ul>/<ol>/<table> where it fits) that add real value:
worked examples with clearly hypothetical numbers, common mistakes, step-by-step process, practical checklist.
Must not repeat these existing headings: {json.dumps(heads)}. Strictly trading-related, educational, no signals, no profit promises,
no links. Return JSON: {{"extra_html": "..."}}"""), )
            extra = r["extra_html"]
        except Exception as e:
            print("Expand failed:", str(e)[:80])
            return
        art["html"] = place(body, "<!--CALENDAR-->", extra + "<!--CALENDAR-->", r"<h2[^>]*>\s*(FAQ|Frequently)", False)


def norm(s):
    return s.replace("’", "'").replace("‘", "'")


def paragraphs(body):
    return [" ".join(text_of(p).split()) for p in re.findall(r"<p[^>]*>(.*?)</p>", body, flags=re.S | re.I)]


def sentence_count(t):
    return len([s for s in re.split(r"(?<=[.!?])\s+", t.strip()) if s])


def rule_checks(art, body, pick, internal, n_cands=3, pillar_url=None):
    fails = []
    timely = pick.get("content_type") == "timely"
    tpl = pick.get("template", "explainer")
    mn, mx = pick.get("min_words", MIN_WORDS), (TIMELY_MAX if timely else MAX_WORDS)
    kw = pick["primary_keyword"].lower()
    plain = " ".join(text_of(body).split())
    n = len(plain.split())
    title = art["title"]
    if len(title) > 60:
        fails.append("title is %d chars, must be under 60" % len(title))
    kwt = [w for w in re.findall(r"[a-z0-9]+", kw) if len(w) > 2]
    if kwt and sum(1 for w in kwt if w in title.lower()) < 0.6 * len(kwt):
        fails.append("title must contain the main words of the primary keyword")
    tw = [w for w in re.findall(r"[a-z]+", title.lower()) if len(w) > 3 and w not in STOP]
    if any(c >= 3 for c in Counter(tw).values()):
        fails.append("title repeats a word 3 times, it looks stuffed")
    if not 150 <= len(art["meta_description"]) <= 155:
        fails.append("meta_description is %d chars, must be 150-155" % len(art["meta_description"]))
    mf = meta_filler(art["meta_description"])
    if mf:
        fails.append("meta_description uses banned or filler words: " + ", ".join(mf))
    if kw not in " ".join(plain.split()[:100]).lower():
        fails.append("exact primary keyword '%s' missing from first 100 words" % kw)
    heads = re.findall(r"<h[23][^>]*>(.*?)</h[23]>", body, flags=re.S | re.I)
    if sum(1 for h in heads if kw in text_of(h).lower()) > 2:
        fails.append("exact primary keyword appears in more than 2 headings; use natural wording in the others")
    if re.search(r"<h2[^>]*>\s*Key takeaways", body, re.I):
        fails.append("remove the 'Key takeaways' heading; use a Quick answer paragraph instead")
    h2n = len(re.findall(r"<h2", body, re.I))
    if not 5 <= h2n <= 7:
        fails.append("has %d H2 sections, need 5 to 7" % h2n)
    paras = paragraphs(body)
    if not paras or len(paras[0].split()) >= 80:
        fails.append("intro is %d words, must be under 80" % (len(paras[0].split()) if paras else 0))
    qa = [p for p in paras[:3] if p.lower().startswith("quick answer")]
    if not qa:
        fails.append("missing the 'Quick answer:' paragraph right after the intro")
    elif not 2 <= sentence_count(re.sub(r"^quick answer:?\s*", "", qa[0], flags=re.I)) <= 3:
        fails.append("Quick answer must be 2 to 3 sentences")
    elif not 30 <= len(re.sub(r"^quick answer:?\s*", "", qa[0], flags=re.I).split()) <= 70:
        fails.append("Quick answer must be about 40 to 60 words")
    faq = re.split(r"<h2[^>]*>\s*(?:FAQ|Frequently)", body, flags=re.I)
    if len(faq) < 2 or len(re.findall(r"<h3", faq[-1], re.I)) != 4:
        fails.append("FAQ must have exactly 4 H3 questions")
    links = [m.split("#")[0] for m in re.findall(r'<a\s[^>]*?href="([^"]+)"', body)]
    links = {u for u in links if u in internal}
    need = min(3, n_cands)
    if not need <= len(links) <= 5:
        fails.append("internal links (valid, distinct) = %d, need %d-5" % (len(links), need))
    if not mn <= n <= mx:
        fails.append("word count %d outside %d-%d" % (n, mn, mx))
    if pillar_url and pillar_url not in links:
        fails.append("must link the cluster pillar page with descriptive anchor text")
    for href, anchor in re.findall(r'<a\s[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', body, flags=re.S):
        if href.split("#")[0] in internal and text_of(anchor).strip().lower().strip(".:") in VAGUE_ANCHORS:
            fails.append("vague internal anchor text: '%s'" % text_of(anchor).strip())
    low = norm(plain.lower())
    hit = [b for b in BANNED + VOICE_BANNED if b in low]
    if LEVERAGE_VERB.search(low):
        hit.append("leverage (as a verb)")
    if hit:
        fails.append("banned phrases: " + ", ".join(hit))
    if FIRST_PERSON.search(norm(plain)):
        fails.append("first-person testing or experience claim (e.g. 'I tested', 'in my experience'); remove it")
    if tpl == "comparison":
        if "<table" not in body.lower():
            fails.append("comparison needs a criteria <table>")
        if not (re.search(r"\bpros\b", low) and re.search(r"\bcons\b", low) and re.search(r"should not (?:choose|pick|use)|who should skip|not for you", low)):
            fails.append("comparison needs pros, cons and 'who should not choose' for each option")
        if not any(re.search(r"verdict|which .{0,25}(pick|choose)|bottom line|should you (pick|choose)", text_of(h).lower()) for h in heads):
            fails.append("comparison needs a clear verdict section")
        if PRICE_FIG.search(plain):
            fails.append("do not state prices or plan limits; tell the reader to check the official site")
        if "official" not in low:
            fails.append("tell the reader to verify current pricing and limits on the official site")
    if tpl in ("how-to", "explainer") and "hypothetical" not in low:
        fails.append("needs a worked example labelled 'Hypothetical example:'")
    fails += visual_checks(art, body, pick, tpl, heads)
    return fails


def visual_checks(art, body, pick, tpl, heads):
    """Visual plan, pattern-post structure and section length."""
    fails = []
    marks = VISUAL_MARK.findall(body)
    shots = SHOT_MARK.findall(body)
    if tpl == "comparison":
        low = text_of(body).lower()
        if len(marks) > MAX_COMPARISON_VISUALS or len(set(marks)) != len(marks) or any(t not in COMPARISON_CONCEPTS for t in marks):
            fails.append("comparison posts may have at most %d concept diagrams (%s), no other <!--VISUAL:...--> markers" % (MAX_COMPARISON_VISUALS, ", ".join(COMPARISON_CONCEPTS)))
        else:
            for t in marks:
                kw = COMPARISON_CONCEPTS[t]
                if not (all(k in low for k in kw) if t == "support-and-resistance" else any(k in low for k in kw)):
                    fails.append("diagram %s is not explained in the text, remove its marker" % t)
        if not 1 <= len(shots) <= 4:
            fails.append("comparison posts need 1 to 3 <!--SCREENSHOT:describe the screenshot--> markers")
    elif V:
        if any(t not in V.LIBRARY for t in marks) or len(marks) > MAX_VISUALS or len(set(marks)) != len(marks):
            fails.append("visual markers must use library types, be unique, and be at most %d" % MAX_VISUALS)
        if is_pattern_post(pick):
            pats = []
            for h in heads:
                for t in V.patterns_in(text_of(h)):
                    if t not in pats:
                        pats.append(t)
            if len(pats) > MAX_VISUALS:
                fails.append("explains %d chart patterns, explain at most %d so each gets a diagram" % (len(pats), MAX_VISUALS))
            miss = [t for t in pats if t not in marks]
            if miss:
                fails.append("no <!--VISUAL:type--> marker for these patterns: " + ", ".join(miss))
            n = max(1, len(pats))
            if body.lower().count("hypothetical example") < n:
                fails.append("each pattern needs a paragraph starting 'Hypothetical example:'")
            if len(re.findall(r"<ol", body, re.I)) < n:
                fails.append("each pattern needs a numbered <ol> with exactly 3 rules for how to spot it")
            if not any("mistake" in text_of(h).lower() for h in heads):
                fails.append("add a common mistakes section")
            if not re.search(r"next read:?\s*<a|next read:?[^<]{0,40}<a\s", body, re.I):
                fails.append("add one sentence 'Next read:' linking a related post")
    for sec in re.split(r"<h2[^>]*>", body, flags=re.I)[1:]:
        title = text_of(sec.split("</h2>")[0]).strip()
        if title.lower().startswith(("faq", "frequently")):
            continue
        n = len(text_of(sec).split())
        if n > 320 and not re.search(r"<table|<ul|<ol|<!--\s*VISUAL:", sec, re.I):
            fails.append("section '%s' is %d words with no table, list or visual; add one or split it" % (title[:40], n))
    return fails


def editor(art, body, pick):
    try:
        r = parse(ask(f"""You are a strict senior finance editor and SEO. Score this trading blog draft 0-100 against this spec and give concrete fixes.
Spec: title under 60 chars, natural, with primary keyword "{pick['primary_keyword']}"; exact keyword in the intro; a 2-3 sentence Quick answer paragraph
right after the intro (no 'Key takeaways'); 5+ H2 with natural headings (keyword in at most 2 headings), secondary keywords {json.dumps(pick.get('secondary_keywords', []))}
used naturally; table or steps where the intent fits; 4 FAQ as real searches; 3-5 internal links with descriptive anchors; the voice of an experienced writer
(specific nouns, varied sentences, a clear view, no filler, no padding); no signals, no profit promises, no invented numbers or prices, no first-person
testing claims; helpful and original. Template: {pick.get('template')}.
Title: {art['title']}
Meta: {art['meta_description']}
HTML: {body}
Return JSON: {{"score": int, "fixes": [short concrete fixes, max 8]}}"""))
        return int(r.get("score", 0)), [str(x) for x in r.get("fixes", [])][:8]
    except Exception as e:
        print("Editor pass failed:", str(e)[:80])
        return 0, ["editor pass failed"]


def polish(body, art, pick):
    """Second pass as a strict senior editor: rewrite weak or generic paragraphs, cut padding, fix awkward headings."""
    mn = pick.get("min_words", MIN_WORDS)
    try:
        r = parse(ask(models=WRITER_MODELS, prompt=f"""You are a strict senior finance editor with 15 years of experience. Improve this draft about
"{pick['primary_keyword']}" by editing, not by starting over:
- rewrite weak, vague or generic paragraphs with specific nouns and a clear point of view; vary sentence length;
- cut padding, repeated points and filler; fix awkward or stuffed headings (exact keyword in at most 2 headings);
- KEEP exactly: every <a> link and its URL, every <!--VISUAL:...--> and <!--SCREENSHOT:...--> marker in place, the intro (under 80 words), the
  'Quick answer:' paragraph (2-3 sentences), the FAQ with exactly 4 <h3>, the number of H2 (5-7), tables, and the 'Hypothetical example' label if present;
- do NOT add facts, numbers, prices, dates, product claims, first-person experience, a disclaimer, or any of these phrases: {BANNED + VOICE_BANNED};
- stay at or above {mn} words (do not shorten by more than 8%).
Title: {art['title']}
HTML: {body}
Return JSON: {{"html": "..."}}"""))
        return r["html"] if isinstance(r.get("html"), str) and len(r["html"]) > 500 else body
    except Exception as e:
        print("Polish pass failed:", str(e)[:80])
        return body


def audit_numbers(body):
    t = " ".join(text_of(body).split())
    pats = [r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:k|m|million|billion))?", r"\d+(?:\.\d+)?\s?%",
            r"\b(?:19|20)\d{2}\b",
            r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s\d{1,2}(?:,\s?\d{4})?"]
    found = []
    for p in pats:
        found += re.findall(p, t)
    return list(dict.fromkeys(f.strip() for f in found))[:30]


DISCLAIMER_P = re.compile(r"disclaimer|not (?:be )?(?:construed as )?(?:financial|investment|trading|legal) advice|"
                          r"for educational (?:purposes|use)|educational (?:purposes )?only", re.I)


def clean_body(body):
    """Drop chart/calendar markers, any affiliate line, and any disclaimer paragraph the model wrote (the system adds exactly one)."""
    body = re.sub(r"<!--\s*(?:CHART|CALENDAR)\s*-->", "", body)

    def drop(m):
        t = " ".join(text_of(m.group(0)).split())
        if "[AFFILIATE" in t.upper() or t.lower().startswith("affiliate disclosure"):
            return ""                                   # no affiliate lines, ever
        return "" if len(t.split()) < 70 and DISCLAIMER_P.search(t) else m.group(0)
    return re.sub(r"<p[^>]*>.*?</p>", drop, body, flags=re.S | re.I)


def finish(html, cands, internal):
    body, removed = vet_links(html, internal)
    body = ensure_internal_links(body, cands, internal)
    return clean_body(body), removed


def generate(pick, cluster, existing, pillar_url, labels):
    internal = {p["url"] for p in existing}
    cands = related_candidates(pick["primary_keyword"], existing, pillar_url)
    best, prior, feedback = None, None, None
    for attempt in range(3):
        try:
            art = write_article(pick, cluster, cands, labels, prior, feedback)
            art["html"], art["title"], art["meta_description"]
        except Exception as e:
            print("Generation error:", str(e)[:100])
            continue
        art["meta_description"] = fit_meta(art["meta_description"])
        repair_meta(art, pick)
        repair_structure(art)
        expand(art, pick)
        repair_structure(art, quiet=True)               # expand may add sections; the Quick answer is already in place, this only re-merges
        body, removed = finish(art["html"], cands, internal)
        if removed:
            print("Removed bad links:", removed)
        fails = rule_checks(art, body, pick, internal, len(cands), pillar_url)
        if not fails:                                   # senior-editor rewrite pass, kept only if every check still passes
            pol = polish(body, art, pick)
            if pol != body:
                pbody, _ = finish(pol, cands, internal)
                pfails = rule_checks(art, pbody, pick, internal, len(cands), pillar_url)
                print("Polish pass:", "applied" if not pfails else "rejected (%s)" % "; ".join(scrub(pfails))[:160])
                if not pfails:
                    body = pbody
        score, fixes = editor(art, body, pick)
        print("Attempt %d: SEO score %d, failed checks: %s" % (attempt + 1, score, scrub(fails) or "none"))
        cand = {"art": art, "body": body, "fails": fails, "score": score}
        if best is None or (len(fails), -score) < (len(best["fails"]), -best["score"]):
            best = cand
        if not fails and score >= PASS_SCORE:
            break
        real = [f for f in fails if not any(k in f for k in STRUCTURAL_FAILS)]
        if fails and not real and score >= PASS_SCORE:
            print("Only structure checks remain and code could not repair them; not spending more quota on retries.")
            break
        prior = {"html": art["html"]}
        feedback = fails + fixes
        feedback.append("current word count is %d; the minimum for this post is %d, expand sections with concrete explanation and examples"
                        % (len(text_of(body).split()), pick.get("min_words", MIN_WORDS)))
        if removed:
            feedback.append("these links were broken or not allowed and removed, replace with valid ones: %s" % removed)
    if best is None:
        raise SystemExit("Article generation failed")
    return best


# ---------- assembling the post ----------------------------------------------
TV_CSS = ("<style>.tvw{position:relative;display:block;clear:both;width:100%;max-width:100%;box-sizing:border-box;"
          "overflow:hidden;margin:24px 0;contain:layout paint}.tvw-chart{height:320px}.tvw-cal{height:380px}"
          "@media(min-width:601px){.tvw-chart{height:420px}.tvw-cal{height:450px}}"
          ".tvw .tradingview-widget-container{width:100%;height:100%}"
          ".tvw .tradingview-widget-container__widget{width:100%;height:calc(100% - 24px)}"
          ".tvw .tradingview-widget-copyright{height:24px;line-height:24px;font-size:12px;overflow:hidden;"
          "white-space:nowrap;text-align:center}</style>")
# Loads each widget script once, only when its box nears the viewport.
TV_LOADER = ("<script>(function(){if(window.__tvLazy)return;window.__tvLazy=1;"
             "function load(b){if(b.getAttribute('data-loaded'))return;b.setAttribute('data-loaded','1');"
             "var c=b.querySelector('.tradingview-widget-container');var s=document.createElement('script');"
             "s.async=true;s.src=b.getAttribute('data-src');s.text=b.getAttribute('data-config');c.appendChild(s);}"
             "function init(){var bx=document.querySelectorAll('.tvw');"
             "if(!('IntersectionObserver' in window)){for(var i=0;i<bx.length;i++)load(bx[i]);return;}"
             "var o=new IntersectionObserver(function(en){en.forEach(function(e){if(e.isIntersecting){o.unobserve(e.target);load(e.target);}});},{rootMargin:'300px 0px'});"
             "for(var j=0;j<bx.length;j++)o.observe(bx[j]);}"
             "if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();})();</script>")


def tv_widget(kind, src, cfg, link, label, first):
    uid = "tvw-%s-%s" % (kind, "".join(random.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=6)))
    return ((TV_CSS + TV_LOADER if first else "") +
            '<div class="tvw tvw-%s" id="%s" data-src="%s" data-config="%s">'
            '<div class="tradingview-widget-container"><div class="tradingview-widget-container__widget"></div>'
            '<div class="tradingview-widget-copyright"><a href="%s" rel="noopener nofollow" target="_blank">'
            '<span>%s</span></a></div></div></div>'
            % (kind, uid, src, htmlmod.escape(json.dumps(cfg), True), link, label))


def tv_chart(symbol, first=True):
    return tv_widget("chart", "https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js",
                     {"autosize": True, "width": "100%", "height": "100%", "symbol": symbol, "interval": "D",
                      "timezone": "Etc/UTC", "theme": "light", "style": "1", "locale": "en",
                      "allow_symbol_change": False, "hide_side_toolbar": True, "hide_volume": True,
                      "save_image": False, "details": False, "support_host": "https://www.tradingview.com"},
                     "https://www.tradingview.com/", "Track all markets on TradingView", first)


def tv_calendar(currencies, first=False):
    """High-importance events only, and only for the currencies the post is about."""
    return tv_widget("cal", "https://s3.tradingview.com/external-embedding/embed-widget-events.js",
                     {"colorTheme": "light", "isTransparent": False, "width": "100%", "height": "100%",
                      "locale": "en", "importanceFilter": "1", "currencyFilter": ",".join(currencies)},
                     "https://www.tradingview.com/economic-calendar/", "Economic calendar by TradingView", first)


def endpoint_ok():
    """The Apps Script web app answers a plain GET with 'ok' when it is deployed for 'Anyone'. A sign-in page means visitors could not subscribe."""
    try:
        r = requests.get(NEWSLETTER_ENDPOINT, timeout=25)
        return r.status_code == 200 and r.text.strip() == "ok"
    except Exception:
        return False


def newsletter_inline():
    if NEWSLETTER_ENDPOINT.startswith("PASTE_"):
        print("WARNING: NEWSLETTER_ENDPOINT not set, inline signup block skipped.")
        return ""
    if not endpoint_ok():
        print("WARNING: the newsletter endpoint did not answer 'ok' (deploy the Apps Script as Web app, access: Anyone). Inline signup block skipped.")
        return ""
    try:
        t = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "newsletter-inline.html"), encoding="utf-8").read()
    except OSError:
        return ""
    for k, v in {"UID": "".join(random.choices("abcdef0123456789", k=6)), "PRIVACY_URL": PRIVACY_URL,
                 "CHECKLIST_URL": CHECKLIST_URL, "ENDPOINT": NEWSLETTER_ENDPOINT}.items():
        t = t.replace("{{%s}}" % k, v)
    return t


def insert_newsletter(body):
    """The inline signup box goes into every new draft exactly once, right before the FAQ (or at the end when there is no FAQ)."""
    block = newsletter_inline()
    if not block or "nli-" in body:
        return body
    m = re.search(r"<h2[^>]*>\s*(?:FAQ|Frequently)", body, re.I)
    return body[:m.start()] + block + body[m.start():] if m else body + block


def place(body, marker, block, anchor_re, after):
    if marker in body:
        return body.replace(marker, block, 1)
    m = re.search(anchor_re, body, re.I)
    if not m:
        return body + block if after else block + body
    i = m.end() if after else m.start()
    return body[:i] + block + body[i:]


def _digits_or_claims(t):
    return bool(re.search(r"[\d$%]", t)) or any(b in t.lower() for b in BANNED + VOICE_BANNED)


def plan_visuals(art, body, pick):
    """Validated visual plan: library types only, at most MAX_VISUALS (comparison posts: concept diagrams only, at most 2).
    Each entry: {type, caption, alt}. Captions with numbers or claims fall back to a plain description."""
    if not V:
        return []
    comparison = pick.get("template") == "comparison"
    raw = {v.get("type"): v for v in (art.get("visuals") or []) if isinstance(v, dict)}
    order = [t for t in VISUAL_MARK.findall(body) if t in V.LIBRARY]
    order += [t for t in raw if t in V.LIBRARY and t not in order]
    if comparison:                      # concept diagrams only, and only where the body has a marker for them
        order = [t for t in VISUAL_MARK.findall(body) if t in COMPARISON_CONCEPTS]
    plan = []
    for t in dict.fromkeys(order):
        if len(plan) >= (MAX_COMPARISON_VISUALS if comparison else MAX_VISUALS):
            break
        v, (_, ttl, default_alt) = raw.get(t, {}), V.LIBRARY[t]
        cap = " ".join(str(v.get("caption", "")).split())
        if not 15 <= len(cap) <= 220 or _digits_or_claims(cap):
            cap = "%s on synthetic candles, labelled to show how the pattern is read." % ttl
        alt = V.clean_alt(v.get("alt_text", ""))
        if len(alt.split()) < 5 or len(alt) > 160 or _digits_or_claims(alt):
            alt = default_alt
        plan.append({"type": t, "caption": cap.rstrip(".") + ". Illustration, not real market data.", "alt": alt})
    return plan


def make_images(plan, title, cluster_name, blog_name, slug):
    """Render the featured image and every planned diagram. Returns ([(name, bytes, w, h)], meta). Never raises."""
    meta = {"featured": None, "visuals": {}}
    if not V:
        return [], meta
    files = []
    try:
        b, w, h = V.render_featured(title, cluster_name, blog_name)
        name = "%s-featured.webp" % slug
        files.append((name, b, w, h))
        meta["featured"] = {"name": name, "w": w, "h": h}
        for p in plan:
            b, w, h = V.render_visual(p["type"])
            name = V.LIBRARY[p["type"]][0] + ".webp"
            files.append((name, b, w, h))
            meta["visuals"][p["type"]] = {"name": name, "w": w, "h": h}
    except Exception as e:
        print("WARNING: image rendering failed, saving the draft without images:", str(e)[:120])
        return [], {"featured": None, "visuals": {}}
    return files, meta


def attach_urls(meta, urls):
    """meta + {name: url} -> imgs with urls filled in (None when hosting failed)."""
    if not urls:
        return None
    imgs = {"featured": None, "visuals": {}}
    if meta["featured"]:
        imgs["featured"] = dict(meta["featured"], url=urls[meta["featured"]["name"]])
    for t, i in meta["visuals"].items():
        imgs["visuals"][t] = dict(i, url=urls[i["name"]])
    return imgs


def apply_visuals(body, plan, imgs):
    """Replace <!--VISUAL:type--> markers with figures (or remove them when there is no image)."""
    figs = {}
    for p in plan:
        i = (imgs or {}).get("visuals", {}).get(p["type"])
        if i:
            figs[p["type"]] = V.figure_html(i["url"], p["alt"], i["w"], i["h"], p["caption"])
    placed = set()

    def sub(m):
        t = m.group(1)
        if t in figs and t not in placed:
            placed.add(t)
            return figs[t]
        return ""
    body = VISUAL_MARK.sub(sub, body)
    for t, fig in figs.items():          # planned but no marker: put it after the first paragraph under a matching heading
        if t in placed:
            continue
        for h in re.finditer(r"<h[23][^>]*>(.*?)</h[23]>", body, re.S | re.I):
            if t in V.patterns_in(text_of(h.group(1))):
                q = body.find("</p>", h.end())
                if q != -1:
                    body = body[:q + 4] + fig + body[q + 4:]
                    break
    return body


def long_sections(body, limit=250):
    """Headings of sections over `limit` words that have no image, list or table (FAQ excluded)."""
    out = []
    for sec in re.split(r"<h2[^>]*>", body, flags=re.I)[1:]:
        title = text_of(sec.split("</h2>")[0]).strip()
        if title.lower().startswith(("faq", "frequently")):
            continue
        if len(text_of(sec).split()) > limit and not re.search(r"<img|<figure|<table|<ul|<ol", sec, re.I):
            out.append(title[:60])
    return out


def apply_screenshots(body):
    """<!--SCREENSHOT:desc--> markers become invisible HTML comments for the owner; also returns the list."""
    shots = []

    def sub(m):
        d = " ".join(m.group(1).split()).replace("--", "-").replace(">", "")
        shots.append(d)
        return "<!-- SCREENSHOT HERE: %s -->" % d
    return SHOT_MARK.sub(sub, body), shots


# Widgets only when they help. The model proposes a plan; code validates it against the verified symbol list and the post topic.
INSTRUMENTS = [
    (r"\beur\s*/?\s*usd\b|\beuro dollar\b", "FX:EURUSD"), (r"\bgbp\s*/?\s*usd\b|\bpound dollar\b", "FX:GBPUSD"),
    (r"\busd\s*/?\s*jpy\b|\bdollar yen\b", "FX:USDJPY"), (r"\baud\s*/?\s*usd\b|\baussie dollar\b", "FX:AUDUSD"),
    (r"\busd\s*/?\s*cad\b", "FX:USDCAD"), (r"\busd\s*/?\s*chf\b", "FX:USDCHF"), (r"\bnzd\s*/?\s*usd\b", "FX:NZDUSD"),
    (r"\beur\s*/?\s*gbp\b", "FX:EURGBP"), (r"\beur\s*/?\s*jpy\b", "FX:EURJPY"), (r"\bgbp\s*/?\s*jpy\b", "FX:GBPJPY"),
    (r"\bgold\b|\bxau\b", "OANDA:XAUUSD"), (r"\bsilver\b|\bxag\b", "OANDA:XAGUSD"), (r"\b(?:crude )?oil\b|\bwti\b", "TVC:USOIL"),
    (r"\bbitcoin\b|\bbtc\b", "BITSTAMP:BTCUSD"), (r"\bethereum\b|\beth\b", "BITSTAMP:ETHUSD"),
    (r"\bs&p ?500\b|\bspx\b", "OANDA:SPX500USD"), (r"\bnasdaq\b", "OANDA:NAS100USD"), (r"\bdow jones\b|\bus30\b|\bdji\b", "OANDA:US30USD"),
]
NEWS_RE = re.compile(r"\b(news|economic (?:calendar|events?|data|releases?)|central banks?|fomc|fed|ecb|boe|boj|rba|interest rates?|rate decisions?|"
                     r"cpi|inflation|nfp|non-?farm|payrolls?|gdp|trading sessions?|session times?|market hours|london session|new york session|tokyo session)\b", re.I)
CCY_HINTS = {"USD": r"\b(usd|dollar|fed|fomc|nfp|non-?farm|payrolls?)\b", "EUR": r"\b(eur|euro|ecb)\b", "GBP": r"\b(gbp|pound|sterling|boe|bank of england)\b",
             "JPY": r"\b(jpy|yen|boj|bank of japan)\b", "AUD": r"\b(aud|aussie|rba)\b", "CAD": r"\b(cad|loonie|boc)\b",
             "CHF": r"\b(chf|franc|snb)\b", "NZD": r"\b(nzd|kiwi|rbnz)\b"}
PREVIEW_CCY = ["USD", "EUR", "GBP", "JPY"]


def plan_widgets(art, pick):
    """Returns (chart symbol or None, calendar currencies or None, reason). The calendar shows high-importance events only."""
    w = art.get("widgets") if isinstance(art.get("widgets"), dict) else {}
    text = (art["title"] + " " + pick["primary_keyword"]).lower()
    ask_sym = w.get("chart") if isinstance(w.get("chart"), str) else None
    if pick.get("content_type") == "timely":                     # Monday weekly preview: chart + calendar
        sym = ask_sym if ask_sym in SYMBOLS and ask_sym.startswith("FX:") else ("FX:EURUSD" if "FX:EURUSD" in SYMBOLS else None)
        return sym, PREVIEW_CCY, "weekly preview: chart and high-importance calendar"
    if pick.get("template") == "comparison":
        return None, None, "tools and comparison posts get no chart and no calendar"
    sym = None
    found = [s for rx, s in INSTRUMENTS if re.search(rx, text) and s in SYMBOLS]
    if ask_sym and found:                                       # model must ask AND the post must be about a specific instrument
        sym = ask_sym if ask_sym in found else found[0]
    cal = None
    if w.get("calendar") is True and NEWS_RE.search(text):
        cc = w.get("calendar_currencies") if isinstance(w.get("calendar_currencies"), list) else []
        cc = [c for c in cc if c in CALENDAR_CCY] or [c for c, rx in CCY_HINTS.items() if re.search(rx, text)]
        cal = cc or None                                        # no identifiable currency: drop the calendar
    reason = str(w.get("reason", ""))[:120] or ("chart for %s" % sym if sym else "no widget needed")
    return sym, cal, reason


EXCHANGE_NAMES = {"fx", "oanda", "bitstamp", "coinbase", "nasdaq", "nyse", "tvc", "forexcom", "capitalcom", "amex", "binance", "kraken",
                  "cboe", "sp", "spx", "ndx", "dji", "dxy", "spy", "qqq", "us500", "us30", "nas100"}
SYMBOL_CODES = set(CALENDAR_CCY) | {"XAU", "XAG", "BTC", "ETH", "USDT", "CNY", "SEK", "NOK", "MXN", "ZAR", "TRY", "SGD", "HKD"}


def bad_label(label):
    s = label.strip()
    u = re.sub(r"[^A-Za-z]", "", s).upper()
    return (":" in s or s.lower() in EXCHANGE_NAMES or u in SYMBOL_CODES
            or (len(u) == 6 and u[:3] in SYMBOL_CODES and u[3:] in SYMBOL_CODES) or not s)


BLOCKED_LABELS = {"news", "blog", "general", "uncategorized", "uncategorised", "updates", "misc", "other", "post", "posts", "article", "articles",
                  "market news", "trading news", "latest news", "tips", "featured"}


def _stem(w):
    return w[:-1] if len(w) > 3 and w.endswith("s") else w


def _tokens(t):
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", t.lower()) if len(w) > 2}


def clean_labels(cluster_name, model_labels, needs_review, context="", other_clusters=None, strong=""):
    """Cluster name plus up to 3 topical labels. Never symbols, tickers, exchange names, generic labels such as 'News', or labels that do not
    appear in the post (context = title, keywords and headings). Another cluster's name is only kept when the post's title or primary keyword
    (strong) says so."""
    if other_clusters is None:
        try:
            other_clusters = [c["name"] for c in json.load(open("clusters.json", encoding="utf-8"))]
        except Exception:
            other_clusters = []
    other = {c.lower() for c in other_clusters if c.lower() != cluster_name.lower()}
    ctx, strong_ctx = _tokens(context), _tokens(strong)
    out = [cluster_name]
    for l in model_labels or []:
        l = " ".join(str(l).split())
        low = l.lower()
        if not l or bad_label(l) or low in BLOCKED_LABELS or low in [x.lower() for x in out] or len(out) >= 4:
            continue
        toks = _tokens(l)
        if not toks or not toks <= ctx:                   # every word of the label must appear in the post's own title, keywords or headings
            continue
        if low in other and not toks <= strong_ctx:       # a different cluster's name needs support in the title or primary keyword itself
            continue
        out.append(l)
    return out + (["needs-review"] if needs_review else [])


def author_block():
    return "<hr/><p><b>%s</b></p><p>%s</p>" % (htmlmod.escape(AUTHOR_NAME), htmlmod.escape(AUTHOR_BIO))


def build_post(best, pick, cluster, plan=None, imgs=None, img_note=""):
    art, body, fails, score = best["art"], clean_body(best["body"]), best["fails"], best["score"]
    numbers = audit_numbers(body)
    sym, cal, why = plan_widgets(art, pick)
    plan = plan_visuals(art, body, pick) if plan is None else plan
    body = apply_visuals(body, plan, imgs) if V else VISUAL_MARK.sub("", body)
    body, shots = apply_screenshots(body)
    broker_claim = bool(BROKER_CLAIM.search(art["title"] + " " + text_of(body)))

    # Top group, right after the Quick answer: featured image, chart.
    feat = imgs.get("featured") if imgs else None
    feat_html = V.figure_html(feat["url"], V.featured_alt(art["title"]), feat["w"], feat["h"], "", featured=True) if feat else ""
    group = feat_html + (tv_chart(sym, True) if sym else "")
    m = re.search(r"<p[^>]*>\s*(?:<[^>]+>\s*)*Quick answer.*?</p>", body, re.S | re.I)
    if m:
        body = body[:m.end()] + group + body[m.end():]
    else:
        m = re.search(r"</p>", body)
        body = (body[:m.end()] + group + body[m.end():]) if m else group + body
    if cal:
        body = place(body, "<!--CALENDAR-->", tv_calendar(cal, first=not sym), r"<h2[^>]*>\s*(FAQ|Frequently)", False)
    body = insert_newsletter(body)
    body = "<p><em>Last updated: %s</em></p>" % date.today().strftime("%B %Y") + body

    clean = lambda s: " ".join(str(s).split()).replace("--", "-")
    slug = re.sub(r"[^a-z0-9-]+", "-", art.get("slug", "").lower()).strip("-")
    needs_review = bool(fails) or score < PASS_SCORE
    qs = [clean(q) for q in (art.get("owner_questions") or []) if str(q).strip()][:3]
    while len(qs) < 3:
        qs.append(["What did you personally use for this, and for how long?", "What surprised you most when you first tried it?",
                   "What mistake did you make with this, and what did it cost you?"][len(qs)])
    claims = [clean(c) for c in (art.get("claims_to_verify") or []) if str(c).strip()]
    lines = ["META: " + clean(art["meta_description"]), "SLUG: " + slug, "PRIMARY KEYWORD: " + clean(pick["primary_keyword"]),
             "SECONDARY KEYWORDS: " + clean(", ".join(pick.get("secondary_keywords", []))), "TEMPLATE: %s" % pick.get("template"),
             "WIDGETS: chart=%s calendar=%s (%s)" % (sym or "none", ("high-importance " + "/".join(cal)) if cal else "none", clean(why)),
             "IMAGES: " + (("featured + %d diagram(s): %s" % (len(imgs["visuals"]), ", ".join([imgs["featured"]["name"]] + [i["name"] for i in imgs["visuals"].values()])))
                           if imgs else (("not hosted (%s)" if img_note.startswith("dry run") else "failed - %s") % (clean(img_note) or "images were not rendered"))),
             "SEO SCORE: %d%s" % (score, (" (failed checks: %s)" % clean("; ".join(fails))) if fails else ""),
             "NUMBERS TO CHECK: " + (clean(" | ".join(numbers)) or "none found"),
             "CLAIMS TO VERIFY: " + (clean(" | ".join(claims)) or "none listed"),
             "OWNER QUESTIONS (optional, add your own view if you want): 1) %s 2) %s 3) %s" % tuple(qs)]
    if shots:
        lines.append("SCREENSHOTS TO ADD (take these yourself; look for the SCREENSHOT HERE comments in the post): "
                     + " | ".join("%d) %s" % (i + 1, clean(s)) for i, s in enumerate(shots)))
    if broker_claim:
        lines.append("BROKER CLAIM FOUND (best/top broker wording): rewrite the claim or verify it")
    longs = long_sections(body)
    if longs:
        lines.append("LONG SECTIONS (over ~250 words, no image, list or table; consider adding one): " + clean(" | ".join(longs)))
        print("WARNING: %d section(s) run over about 250 words with no image, list or table" % len(longs))
    comment = "<!--\n" + "\n".join(lines) + "\n-->\n"

    ctx = " ".join([art["title"], pick["primary_keyword"], " ".join(pick.get("secondary_keywords", []))]
                   + [text_of(h) for h in re.findall(r"<h[23][^>]*>(.*?)</h[23]>", body, re.S | re.I)])
    labels = clean_labels(cluster["name"], art.get("labels", []), needs_review, ctx, strong=art["title"] + " " + pick["primary_keyword"])
    return comment + body + DISCLAIMER + author_block(), labels, needs_review


RUNS_HEADER = ["date", "content_type", "cluster", "primary_keyword", "title", "word_count", "seo_score",
               "images_status", "topic_score", "score_breakdown", "max_similarity"]


def check_author():
    if AUTHOR_NAME.strip().lower() in ("", "your name") or "your name" in AUTHOR_NAME.lower():
        raise SystemExit("STOP: AUTHOR_NAME in main.py is still the placeholder 'Your Name'. Set AUTHOR_NAME to your real name "
                         "and AUTHOR_BIO to one true sentence about you (no invented credentials), then run again.")


def draft_created_today(blogger, blog_id, day=None):
    """Why a new draft should be skipped, or '' when none was created on `day` (default: today, UTC). Checks the bot's own run log and the draft
    list. `day` (YYYY-MM-DD) exists so a dry run can show what the guard would do on another date."""
    today = day or datetime.now(timezone.utc).date().isoformat()
    try:
        rows = list(csv.DictReader(open("runs.csv", encoding="utf-8", newline="")))
        if any(r.get("date") == today for r in rows):
            return "runs.csv already records a draft for that day"
    except OSError:
        pass
    try:
        items = blogger.posts().list(blogId=blog_id, status="DRAFT", maxResults=50, fields="items(title,published)").execute().get("items", [])
        for it in items:
            if it.get("title", "").startswith(("BACKUP", "Image test")) or not it.get("published"):
                continue
            if datetime.fromisoformat(it["published"]).astimezone(timezone.utc).date().isoformat() == today:
                return "a draft created that day already exists in Blogger"
    except Exception as e:
        print("WARNING: could not check the draft list for today:", str(e)[:100])
    return ""


def verify_saved_images(blogger, blog_id, saved, imgs, img_note):
    """Re-read the saved draft and count its images, so a missing image can never go unnoticed. Returns the images_status text."""
    expected = (1 + len(imgs["visuals"])) if imgs else 0
    if not imgs:
        status = "failed: " + (" ".join(img_note.split())[:150] or "images were not rendered")
        print("IMAGES: " + status)
        return status
    try:
        # posts.get returns 404 for drafts, so read the draft list (with bodies) and find the post by id
        items = blogger.posts().list(blogId=blog_id, status="DRAFT", fetchBodies=True, maxResults=500).execute().get("items", [])
        post = next(i for i in items if i["id"] == saved["id"])
        found = len(re.findall(r"<img\b[^>]*src=\"[^\"]*/assets/", post.get("content", "")))
    except Exception as e:
        found = -1
        print("WARNING: could not re-read the saved draft:", str(e)[:100])
    if found == expected:
        status = "ok: %d image(s), checked in the saved draft" % found
    else:
        status = "failed: saved draft has %d of %d expected images" % (found, expected)
    print("SAVED DRAFT IMAGES: found %d, expected %d" % (found, expected))
    return status


def main():
    check_author()
    used = json.load(open("used.json")) if os.path.exists("used.json") else []
    creds = Credentials(None, refresh_token=os.environ["BLOGGER_REFRESH_TOKEN"],
                        client_id=os.environ["GOOGLE_CLIENT_ID"], client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
                        token_uri="https://oauth2.googleapis.com/token")
    blogger = build("blogger", "v3", credentials=creds)
    blog_id = os.environ["BLOG_ID"]

    if DRY_RUN:                                                  # show what the guard would do, for today and for any dates asked for
        for d in [datetime.now(timezone.utc).date().isoformat()] + [x.strip() for x in os.environ.get("GUARD_TEST_DATES", "").split(",") if x.strip()]:
            wd = date.fromisoformat(d).weekday()
            why = draft_created_today(blogger, blog_id, d)
            print("GUARD CHECK %s (%s): %s%s" % (d, "Monday, preview exempt" if wd == 0 else "weekday", ("would SKIP: " + why) if why else "would RUN",
                                                  " (exempt anyway)" if (why and wd == 0) else ""))
    # One draft per day. The Monday preview is exempt (it has its own once-per-week guard); FORCE=1 or the dry run skip the guard.
    if not DRY_RUN and not os.environ.get("FORCE") and date.today().weekday() != 0:
        why = draft_created_today(blogger, blog_id)
        if why:
            print("SKIPPED today: %s. Nothing saved. (Run with the force option to override.)" % why)
            return

    existing = get_existing(blogger, blog_id)
    print("Existing live posts:", len(existing))
    blog = blogger.blogs().get(blogId=blog_id, fields="url,name").execute()
    blog_url = blog["url"]
    blog_name = blog.get("name") or urlparse(blog_url).netloc

    freq = {}
    for p in existing:
        for l in p["labels"]:
            freq[l] = freq.get(l, 0) + 1
    labels = [l for l in sorted(freq, key=lambda l: -freq[l]) if not bad_label(l)][:60]

    ctype, rejected, best = choose_type(), [], None
    for _ in range(3):
        pick, cluster, pillar_url = pick_topic(existing, used, creds, blog_url, ctype, rejected)
        ctype = pick["content_type"]
        pick["template"] = choose_template(pick, cluster, pillar_url, used)
        print("TOPIC: type %s | template %s | cluster %s | difficulty %s\nTOPIC SCORE: %s %s" % (   # the keyword and title stay out of public logs
            ctype, pick["template"], cluster["name"], pick.get("difficulty"), pick.get("topic_score"), json.dumps(pick.get("breakdown", {}))))
        best = generate(pick, cluster, existing, pillar_url, labels)
        sim, sim_title = max_similarity(text_of(best["body"]), existing)
        print("Similarity guard: max cosine %.2f vs '%s' (limit %.2f)" % (sim, sim_title, SIM_LIMIT))
        if sim < SIM_LIMIT:
            break
        print("Rejected: draft too similar to an existing post.")
        rejected.append(pick["primary_keyword"])
        best = None
    if best is None:
        print("SKIPPED today: every candidate was too similar to an existing post. Nothing saved.")
        return

    # Images: render, host through jsDelivr, verify every URL. Any failure means a draft without images, never a blocked run.
    art = best["art"]
    plan = plan_visuals(art, clean_body(best["body"]), pick)
    slug_ = re.sub(r"[^a-z0-9-]+", "-", art.get("slug", "").lower()).strip("-")[:50] or re.sub(r"[^a-z0-9]+", "-", art["title"].lower()).strip("-")[:50]
    files, meta = make_images(plan, art["title"], cluster["name"], blog_name, slug_)
    imgs, img_note = None, "no images rendered"
    if files and DRY_RUN:
        img_note = "dry run: %d image(s) rendered, %d KB total, not hosted" % (len(files), sum(len(f[1]) for f in files) // 1024)
    elif files:
        urls, err = V.host_images(files, IMAGE_REPO)
        imgs = attach_urls(meta, urls)
        img_note = err or ""
        if err:
            print("WARNING: image hosting failed, saving the draft without images:", err)
    print("VISUALS: featured=%s diagrams=%s %s" % (bool(meta["featured"]), [p["type"] for p in plan], ("(" + img_note + ")") if img_note else ""))

    body, post_labels, needs_review = build_post(best, pick, cluster, plan, imgs, img_note)
    title = best["art"]["title"]
    words_n = len(text_of(best["body"]).split())
    print("RESULT: seo_score=%d needs_review=%s failed_checks=%s" % (best["score"], needs_review, scrub(best["fails"]) or "none"))
    if needs_review:
        print("needs-review kept because: " + ("; ".join(scrub(best["fails"])) if best["fails"] else "SEO score %d is below %d" % (best["score"], PASS_SCORE)))
    else:
        print("All checks pass after repair: no needs-review label.")
    print("STRUCTURE: %d H2 section(s) including the FAQ, Quick answer present: %s" % (
        len(re.findall(r"<h2", best["body"], re.I)), bool(QA_PARA.search(best["body"]))))

    if DRY_RUN:
        if os.environ.get("GITHUB_ACTIONS"):                     # workflow logs are public: never print the article there
            print("DRY RUN, not inserting. Article not printed in public logs (%d characters). Run it on your own computer to see it." % len(body))
        else:
            print("DRY RUN, not inserting. LABELS:", post_labels)
            print(body)
        return
    saved = blogger.posts().insert(blogId=blog_id, isDraft=True,
                                   body={"title": title, "content": body, "labels": post_labels}).execute()
    images_status = verify_saved_images(blogger, blog_id, saved, imgs, img_note)
    used.append(pick.get("used_key", pick["primary_keyword"]))
    json.dump(used, open("used.json", "w"), indent=1)
    new_file = not os.path.exists("runs.csv")
    with open("runs.csv", "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(RUNS_HEADER)
        w.writerow([date.today().isoformat(), ctype, cluster["name"], pick["primary_keyword"], title, words_n,
                    best["score"], images_status, pick.get("topic_score"), json.dumps(pick.get("breakdown", {})), round(sim, 2)])
    slug = re.sub(r"[^a-z0-9-]+", "-", best["art"].get("slug", "").lower()).strip("-")
    print("Draft saved.")


if __name__ == "__main__":
    main()
