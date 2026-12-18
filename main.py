import os, re, csv, json, time, random, html as htmlmod
from datetime import date, timedelta
from urllib.parse import urlparse
import requests
from google import genai
from google.genai import types
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

# ---- Edit these -------------------------------------------------------------
AUTHOR_NAME = "Your Name"
AUTHOR_BIO = "Independent trader writing about risk management and market structure. Educational content only."
# -----------------------------------------------------------------------------

MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]
SYMBOLS = ["FX:EURUSD", "FX:GBPUSD", "FX:USDJPY", "OANDA:XAUUSD",
           "BITSTAMP:BTCUSD", "SP:SPX", "NASDAQ:NDX", "TVC:DXY"]
ALLOW_DOMAINS = ["sec.gov", "cftc.gov", "investor.gov", "fca.org.uk", "nfa.futures.org",
                 "federalreserve.gov", "ecb.europa.eu", "bis.org", "tradingview.com"]
BANNED = ["guaranteed", "risk free", "risk-free", "sure profit", "buy now", "sell now"]
MODIFIERS = ["how to", "what is", "best", "vs", "for beginners", "small account", "strategy", "example"]
WRITER_MODELS = ["gemini-3.5-flash", "gemini-3.5-flash-lite"]
NEWSLETTER_ENDPOINT = "https://assets.mailerlite.com/jsonp/ACCOUNT_ID/forms/FORM_ID/subscribe"  # keep in sync with newsletter-popup.html
NEWSLETTER_EMAIL_FIELD = "fields[email]"       # Brevo: EMAIL
NEWSLETTER_SOURCE_FIELD = "fields[source_url]"
NEWSLETTER_EXTRA = {"ml-submit": "1", "anticsrf": "true"}  # Brevo: {}
PRIVACY_URL = "/p/privacy-policy.html"
DISCLAIMER = ("<p><em>Disclaimer: this content is educational and is not financial advice. "
              "Trading involves risk of loss.</em></p>")
AFFILIATE_DISCLOSURE = ("<p><em>Affiliate disclosure: some links on this page may be affiliate links. "
                        "I may earn a commission at no extra cost to you.</em></p>")
MIN_WORDS, MAX_WORDS, PASS_SCORE = 1400, 2200, 80
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

DRY_RUN = os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "yes")
USE_GSC = os.environ.get("USE_GSC", "").strip().lower() in ("1", "true", "yes")

client = genai.Client()
CFG = types.GenerateContentConfig(response_mime_type="application/json")


# ---------- helpers ----------------------------------------------------------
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
        r = blogger.posts().list(blogId=blog_id, status="LIVE", maxResults=500, fetchBodies=False,
                                 pageToken=token, fields="nextPageToken,items(title,url,labels)").execute()
        posts += [{"title": p["title"], "url": p["url"], "labels": p.get("labels", [])}
                  for p in r.get("items", [])]
        token = r.get("nextPageToken")
        if not token:
            return posts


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
    return best[1]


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


def gsc_data(creds, blog_url, existing, used):
    """Optional Search Console data. Skips silently if the token lacks the scope."""
    if not USE_GSC:
        return [], []
    try:
        sc = build("searchconsole", "v1", credentials=creds)
        host = urlparse(blog_url).netloc
        site = next((s["siteUrl"] for s in sc.sites().list().execute().get("siteEntry", [])
                     if host in s["siteUrl"]), None)
        if not site:
            return [], []
        end = date.today() - timedelta(days=3)
        body = {"startDate": str(end - timedelta(days=90)), "endDate": str(end), "rowLimit": 1000}
        titles = [p["title"] for p in existing]
        rows = sc.searchanalytics().query(siteUrl=site, body={**body, "dimensions": ["query"]}).execute().get("rows", [])
        queries = [r["keys"][0] for r in rows
                   if r["impressions"] >= 50 and 8 <= r["position"] <= 30
                   and not too_close(r["keys"][0], titles + used, 0.5)][:15]
        rows = sc.searchanalytics().query(siteUrl=site, body={**body, "dimensions": ["page"]}).execute().get("rows", [])
        by_url = {p["url"]: p["title"] for p in existing}
        refresh = [(by_url[r["keys"][0]], r["keys"][0], int(r["impressions"]), r["ctr"])
                   for r in rows if r["keys"][0] in by_url and r["impressions"] >= 200 and r["ctr"] < 0.015]
        refresh.sort(key=lambda x: -x[2])
        with open("REFRESH.md", "w", encoding="utf-8") as f:
            f.write("# Posts to refresh (high impressions, low CTR)\n\nGenerated %s. Rewrite title and meta description first.\n\n" % date.today())
            for t, u, imp, ctr in refresh[:30]:
                f.write("- [%s](%s): %d impressions, CTR %.2f%%\n" % (t, u, imp, ctr * 100))
        print("GSC: %d opportunity queries, %d refresh candidates" % (len(queries), len(refresh)))
        return queries, refresh
    except Exception:
        print("GSC skipped.")
        return [], []


def strategist(cluster, pillar_exists, auto, gsc_q, titles, used, rejected):
    mode = ("Write supporting posts for this cluster (the pillar already exists)." if pillar_exists else
            "The cluster PILLAR is missing: all 5 candidates must be broad pillar-style guides for: " + cluster["pillar_topic"])
    out = parse(ask(f"""Act as a senior SEO strategist with 15 years of experience running a trading education blog
monetized with AdSense. Cluster: {cluster['name']}. {mode}
Real search phrases (Google autocomplete): {json.dumps(auto)}
Search Console queries ranking at positions 8-30 that no post targets (prefer these): {json.dumps(gsc_q)}
Existing post titles (avoid overlap and cannibalization): {json.dumps(titles[-250:])}
Already used keywords: {json.dumps(used[-100:])}
Rejected this run: {json.dumps(rejected)}
Return a JSON list of exactly 5 candidates. Each has keys:
primary_keyword (4+ words, a real searchable phrase), secondary_keywords (5-8 strings), search_intent,
why_winnable, difficulty ("low"|"medium"|"high"), monetization_fit, cluster, cannibalization_risk ("low"|"medium"|"high"),
score (0-100 integer). Educational topics only, no signals."""))
    return out if isinstance(out, list) else out.get("candidates", [])


def choose(cands, titles, used, gsc_q):
    ok = []
    for c in cands:
        try:
            kw = c["primary_keyword"].strip()
            if c.get("difficulty", "").lower() == "high" or c.get("cannibalization_risk", "").lower() != "low":
                continue
            if len(kw.split()) < 4 or too_close(kw, titles + used):
                continue
            bonus = 10 if any(overlap(kw, q) >= 0.5 for q in gsc_q) else 0
            ok.append((int(c.get("score", 0)) + bonus, c))
        except Exception:
            continue
    return max(ok, key=lambda x: x[0])[1] if ok else None


def pick_topic(existing, used, creds, blog_url):
    titles = [p["title"] for p in existing]
    clusters = json.load(open("clusters.json", encoding="utf-8"))
    cluster = pick_cluster(clusters, existing, used)
    print("Chosen cluster:", cluster["name"])
    pillar_post = max(existing, key=lambda p: overlap(cluster["pillar_keyword"], p["title"]), default=None)
    pillar_url = pillar_post["url"] if pillar_post and overlap(cluster["pillar_keyword"], pillar_post["title"]) >= 0.5 else None
    pillar_exists = bool(pillar_url) or cluster["pillar_keyword"] in used
    gsc_q, _ = gsc_data(creds, blog_url, existing, used)

    # owner seed file first
    if os.path.exists("topics_seed.txt"):
        for line in open("topics_seed.txt", encoding="utf-8"):
            kw = line.strip()
            if kw and not kw.startswith("#") and kw not in used and not too_close(kw, titles):
                print("Topic from seed file:", kw)
                return {"primary_keyword": kw, "secondary_keywords": [], "search_intent": "from owner seed file",
                        "why_winnable": "owner picked it from Search Console", "difficulty": "n/a", "score": "n/a",
                        "cluster": cluster["name"]}, cluster, pillar_url
    auto = []
    try:
        auto = autocomplete(cluster)
    except Exception:
        print("Autocomplete failed, using model-only ideas.")
    rejected = []
    for _ in range(3):
        cands = strategist(cluster, pillar_exists, auto, gsc_q, titles, used, rejected)
        pick = choose(cands, titles, used, gsc_q)
        if pick:
            return pick, cluster, pillar_url
        rejected += [c.get("primary_keyword", "") for c in cands]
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


def write_article(pick, cluster, cands, labels, prior=None, feedback=None):
    revise = ""
    if prior:
        revise = f"""
REVISION: improve the previous draft instead of starting over. Fix every issue below and keep what already works.
Issues: {json.dumps(feedback)}
Previous draft html: {prior['html']}
"""
    return parse(ask(models=WRITER_MODELS, prompt=f"""Act as a senior SEO content writer (15 years experience) for an educational trading blog.
Write an article for primary keyword: "{pick['primary_keyword']}"
Secondary keywords: {json.dumps(pick.get('secondary_keywords', []))}. Search intent: {pick.get('search_intent', '')}. Cluster: {cluster['name']}.

OUTPUT HTML BODY ONLY (no h1, html or body tags), plain formatting, in this order:
1. Intro under 80 words (2-3 short sentences). The exact primary keyword must appear in it.
2. Marker <!--CHART--> on its own line.
3. <h2>Key takeaways</h2> followed by a normal <ul> with 3-5 <li>.
4. First real <h2> (contains the primary or a secondary keyword), then IMMEDIATELY a direct answer paragraph of 40-55 words.
5. Further sections: 5 to 7 <h2> in total (counting Key takeaways and FAQ), never more than 7, <h3> where useful. Paragraphs of 2-3 sentences, never a wall of text. Use secondary keywords and related
   entities naturally in headings, no stuffing. Use a <table> or numbered <ol> steps where the search intent fits. Short paragraphs.
6. Marker <!--CALENDAR--> on its own line right before the FAQ.
7. <h2>FAQ</h2> with exactly 4 questions as <h3>, phrased the way people search, each with a short answer paragraph.
8. Final <p> risk disclaimer (educational only, not financial advice, trading carries risk of loss).
9. AFFILIATE placeholders: in the body (not intro, not FAQ) write exactly 1 or 2 placeholders in the form [AFFILIATE: product type]
   (for example [AFFILIATE: charting platform], [AFFILIATE: trading journal software]) inside a sentence where a tool recommendation fits
   naturally. Never invent a URL, brand claim or price for them.
Length: aim for about 1800 words ({MIN_WORDS} minimum, {MAX_WORDS} maximum); each H2 section needs 150-250 words of substance (explanations, examples, common mistakes), no padding, original angle, neutral human tone. Do not invent personal anecdotes.

LINKS
- Up to 5 internal links (aim for 3), natural sentences, descriptive anchor text, exact URLs only from this list. If an entry has pillar=true, link it.
  Link only when the linked post is genuinely about the same trading subject. NEVER draw analogies to non-trading topics and never link
  unrelated posts; fewer links beats an irrelevant link. The whole article stays strictly on trading.
  {json.dumps(cands)}
- 1 to 2 external links to authority pages ONLY on these domains: {ALLOW_DOMAINS}. Only link URLs you are certain exist
  (a domain homepage is safest, e.g. https://www.investor.gov/). Otherwise skip.
HARD RULES: never give buy/sell signals, never promise profit, never invent prices, statistics, dates or study names
(generic numbers only if clearly labelled as hypothetical examples). Never use the words: {BANNED}.
{revise}
Return JSON with keys: title (under 60 chars, primary keyword near the front), meta_description (150-155 characters exactly),
slug (short, contains keyword, lowercase-hyphenated), labels (2-3 topical labels; reuse these existing labels where relevant: {json.dumps(labels)}),
symbol (one of {SYMBOLS}), image_query (2-3 words), image_alt (natural alt text containing the topic), html."""))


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


def repair_meta(art, pick):
    for _ in range(3):
        n = len(art["meta_description"])
        if 150 <= n <= 155:
            return
        try:
            r = parse(ask(f"""Rewrite this meta description to be 150-155 characters long (count carefully, it is currently {n}).
Keep the keyword "{pick['primary_keyword']}", make it a compelling search snippet, no quotes.
Current: {art['meta_description']}
Return JSON: {{"meta_description": "..."}}"""))
            art["meta_description"] = fit_meta(r["meta_description"])
        except Exception:
            return


def ensure_internal_links(body, cands, internal, need=3):
    need = min(need, len(cands))
    have = {u.split("#")[0] for u in re.findall(r'<a\s[^>]*?href="([^"]+)"', body)} & internal
    if len(have) >= need:
        return body
    extra = [c for c in cands if c["url"] not in have and url_ok(c["url"], True)][:need - len(have) + 1]
    extra.sort(key=lambda c: not c["pillar"])
    if not extra:
        return body
    block = "<h3>Related reading</h3><ul>" + "".join(
        '<li><a href="%s">%s</a></li>' % (c["url"], htmlmod.escape(c["title"])) for c in extra) + "</ul>"
    return place(body, "<!--CALENDAR-->", block + "<!--CALENDAR-->", r"<h2[^>]*>\s*(FAQ|Frequently)", False)


def expand(art, pick):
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


def rule_checks(art, body, pick, internal, n_cands=3):
    fails = []
    kw = pick["primary_keyword"].lower()
    plain = " ".join(text_of(body).split())
    n = len(plain.split())
    if len(art["title"]) > 60:
        fails.append("title is %d chars, must be under 60" % len(art["title"]))
    if not 150 <= len(art["meta_description"]) <= 155:
        fails.append("meta_description is %d chars, must be 150-155" % len(art["meta_description"]))
    if kw not in " ".join(plain.split()[:100]).lower():
        fails.append("exact primary keyword '%s' missing from first 100 words" % kw)
    h2n = len(re.findall(r"<h2", body, re.I))
    if not 5 <= h2n <= 7:
        fails.append("has %d H2 sections, need 5 to 7" % h2n)
    intro = re.split(r"<!--CHART-->|<h2", body, maxsplit=1, flags=re.I)[0]
    if len(text_of(intro).split()) >= 80:
        fails.append("intro is %d words, must be under 80" % len(text_of(intro).split()))
    aff = len(re.findall(r"\[AFFILIATE:[^\]]+\]", body))
    if not 1 <= aff <= 2:
        fails.append("need 1 or 2 [AFFILIATE: product type] placeholders, found %d" % aff)
    faq = re.split(r"<h2[^>]*>\s*(?:FAQ|Frequently)", body, flags=re.I)
    if len(faq) < 2 or len(re.findall(r"<h3", faq[-1], re.I)) != 4:
        fails.append("FAQ must have exactly 4 H3 questions")
    links = [m.split("#")[0] for m in re.findall(r'<a\s[^>]*?href="([^"]+)"', body)]
    links = {u for u in links if u in internal}
    need = min(3, n_cands)
    if not need <= len(links) <= 5:
        fails.append("internal links (valid, distinct) = %d, need %d-5" % (len(links), need))
    if not MIN_WORDS <= n <= MAX_WORDS:
        fails.append("word count %d outside %d-%d" % (n, MIN_WORDS, MAX_WORDS))
    low = plain.lower()
    hit = [b for b in BANNED if b in low]
    if hit:
        fails.append("banned phrases: " + ", ".join(hit))
    return fails


def editor(art, body, pick):
    try:
        r = parse(ask(f"""You are a strict senior SEO editor. Score this trading blog draft 0-100 against this spec and give concrete fixes.
Spec: title under 60 chars with primary keyword "{pick['primary_keyword']}" near the front; exact keyword in first 100 words;
40-55 word direct answer under the first H2; 5+ H2; secondary keywords {json.dumps(pick.get('secondary_keywords', []))} used naturally in headings;
table or steps where the intent fits; 4 FAQ as real searches; 3-5 internal links with descriptive anchors; no stuffing, no padding, no signals,
no profit promises, no invented numbers; helpful, original, risk disclaimer present.
Title: {art['title']}
Meta: {art['meta_description']}
HTML: {body}
Return JSON: {{"score": int, "fixes": [short concrete fixes, max 8]}}"""))
        return int(r.get("score", 0)), [str(x) for x in r.get("fixes", [])][:8]
    except Exception as e:
        print("Editor pass failed:", str(e)[:80])
        return 0, ["editor pass failed"]


def audit_numbers(body):
    t = " ".join(text_of(body).split())
    pats = [r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:k|m|million|billion))?", r"\d+(?:\.\d+)?\s?%",
            r"\b(?:19|20)\d{2}\b",
            r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s\d{1,2}(?:,\s?\d{4})?"]
    found = []
    for p in pats:
        found += re.findall(p, t)
    return list(dict.fromkeys(f.strip() for f in found))[:30]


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
        expand(art, pick)
        body, removed = vet_links(art["html"], internal)
        body = ensure_internal_links(body, cands, internal)
        if removed:
            print("Removed bad links:", removed)
        fails = rule_checks(art, body, pick, internal, len(cands))
        score, fixes = editor(art, body, pick)
        print("Attempt %d: SEO score %d, failed checks: %s" % (attempt + 1, score, fails or "none"))
        cand = {"art": art, "body": body, "fails": fails, "score": score}
        if best is None or (len(fails), -score) < (len(best["fails"]), -best["score"]):
            best = cand
        if not fails and score >= PASS_SCORE:
            break
        prior = {"html": art["html"]}
        feedback = fails + fixes
        feedback.append("current word count is %d; expand every section with concrete explanation and examples to reach about 1800 words"
                        % len(text_of(body).split()))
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


def tv_calendar(first=False):
    return tv_widget("cal", "https://s3.tradingview.com/external-embedding/embed-widget-events.js",
                     {"colorTheme": "light", "isTransparent": False, "width": "100%", "height": "100%",
                      "locale": "en", "importanceFilter": "-1,0,1", "currencyFilter": "USD,EUR,GBP,JPY"},
                     "https://www.tradingview.com/economic-calendar/", "Economic calendar by TradingView", first)


def newsletter_inline():
    if "ACCOUNT_ID" in NEWSLETTER_ENDPOINT:
        print("WARNING: NEWSLETTER_ENDPOINT not configured, inline signup block skipped.")
        return ""
    try:
        t = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "newsletter-inline.html"), encoding="utf-8").read()
    except OSError:
        return ""
    extra = "".join("d.append(%s,%s);" % (json.dumps(k), json.dumps(v)) for k, v in NEWSLETTER_EXTRA.items())
    for k, v in {"UID": "".join(random.choices("abcdef0123456789", k=6)), "PRIVACY_URL": PRIVACY_URL,
                 "EMAIL_FIELD": NEWSLETTER_EMAIL_FIELD, "SOURCE_FIELD": NEWSLETTER_SOURCE_FIELD,
                 "ENDPOINT": NEWSLETTER_ENDPOINT, "EXTRA_FIELDS_JS": extra}.items():
        t = t.replace("{{%s}}" % k, v)
    return t


def place(body, marker, block, anchor_re, after):
    if marker in body:
        return body.replace(marker, block, 1)
    m = re.search(anchor_re, body, re.I)
    if not m:
        return body + block if after else block + body
    i = m.end() if after else m.start()
    return body[:i] + block + body[i:]


def header_image(query, alt):
    try:
        key = os.environ.get("UNSPLASH_ACCESS_KEY")
        if key:
            r = requests.get("https://api.unsplash.com/search/photos", timeout=15,
                             params={"query": query, "per_page": 1, "orientation": "landscape"},
                             headers={"Authorization": "Client-ID " + key})
            r.raise_for_status()
            p = r.json()["results"][0]
            u = p["user"]
            return ('<figure style="margin:0 0 20px"><img src="%s" alt="%s" style="width:100%%;height:auto"/>'
                    '<figcaption style="font-size:12px">Photo by <a href="%s?utm_source=blog&amp;utm_medium=referral" rel="nofollow">%s</a> on '
                    '<a href="https://unsplash.com/?utm_source=blog&amp;utm_medium=referral" rel="nofollow">Unsplash</a></figcaption></figure>'
                    % (p["urls"]["regular"], htmlmod.escape(alt, True), u["links"]["html"], htmlmod.escape(u["name"])))
        key = os.environ.get("PEXELS_API_KEY")
        if key:
            r = requests.get("https://api.pexels.com/v1/search", timeout=15,
                             params={"query": query, "per_page": 1, "orientation": "landscape"},
                             headers={"Authorization": key})
            r.raise_for_status()
            p = r.json()["photos"][0]
            return ('<figure style="margin:0 0 20px"><img src="%s" alt="%s" style="width:100%%;height:auto"/>'
                    '<figcaption style="font-size:12px">Photo by <a href="%s" rel="nofollow">%s</a> on '
                    '<a href="https://www.pexels.com" rel="nofollow">Pexels</a></figcaption></figure>'
                    % (p["src"]["large"], htmlmod.escape(alt, True), p["photographer_url"], htmlmod.escape(p["photographer"])))
    except Exception as e:
        print("Header image skipped:", str(e)[:100])
    return ""


NOTE_LINE = "<p><b>[Add your own view here, 2 to 3 lines, then delete this line]</b></p>"


def author_block():
    return "<hr/><p><b>%s</b></p><p>%s</p>" % (htmlmod.escape(AUTHOR_NAME), htmlmod.escape(AUTHOR_BIO))


def build_post(best, pick, cluster):
    art, body, fails, score = best["art"], best["body"], best["fails"], best["score"]
    numbers = audit_numbers(body)
    symbol = art.get("symbol") if art.get("symbol") in SYMBOLS else "FX:EURUSD"
    updated = "<p><em>Last updated: %s</em></p>" % date.today().strftime("%B %Y")
    body = place(body, "<!--CHART-->", updated + tv_chart(symbol, True), r"</p>", True)
    body = place(body, "<!--CALENDAR-->", tv_calendar(False), r"<h2[^>]*>\s*(FAQ|Frequently)", False)
    m = re.search(r"<h2[^>]*>\s*Key takeaways.*?</ul>", body, re.S | re.I)
    body = body[:m.end()] + NOTE_LINE + body[m.end():] if m else NOTE_LINE + body
    img = header_image(art.get("image_query", "trading charts"), art.get("image_alt", art["title"]))

    clean = lambda s: " ".join(str(s).split()).replace("--", "-")
    slug = re.sub(r"[^a-z0-9-]+", "-", art.get("slug", "").lower()).strip("-")
    needs_review = bool(fails) or score < PASS_SCORE
    comment = ("<!--\nMETA: %s\nSLUG: %s\nPRIMARY KEYWORD: %s\nSECONDARY KEYWORDS: %s\nSEO SCORE: %d%s\nNUMBERS TO CHECK: %s\n-->\n"
               % (clean(art["meta_description"]), slug, clean(pick["primary_keyword"]),
                  clean(", ".join(pick.get("secondary_keywords", []))), score,
                  (" (failed checks: %s)" % clean("; ".join(fails))) if fails else "",
                  clean(" | ".join(numbers)) or "none found"))

    labels = [cluster["name"]]
    for l in art.get("labels", []):
        if l.lower() not in [x.lower() for x in labels]:
            labels.append(l)
    labels = labels[:4 if needs_review else 5]
    if needs_review:
        labels.append("needs-review")
    aff = re.findall(r"\[AFFILIATE:[^\]]+\]", body)
    if aff:
        comment = comment.replace("\n-->\n", "\nAFFILIATE PLACEHOLDERS TO REPLACE OR DELETE: %s\n-->\n" % clean(" | ".join(aff)))
    tail = ""
    if "not financial advice" not in body.lower():
        tail += DISCLAIMER
    if aff:
        tail += AFFILIATE_DISCLOSURE
    return comment + img + body + tail + author_block() + newsletter_inline(), labels, needs_review


def main():
    used = json.load(open("used.json")) if os.path.exists("used.json") else []
    creds = Credentials(None, refresh_token=os.environ["BLOGGER_REFRESH_TOKEN"],
                        client_id=os.environ["GOOGLE_CLIENT_ID"], client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
                        token_uri="https://oauth2.googleapis.com/token")
    blogger = build("blogger", "v3", credentials=creds)
    blog_id = os.environ["BLOG_ID"]

    existing = get_existing(blogger, blog_id)
    print("Existing live posts:", len(existing))
    blog_url = blogger.blogs().get(blogId=blog_id, fields="url").execute()["url"]
    pick, cluster, pillar_url = pick_topic(existing, used, creds, blog_url)
    print("TOPIC: %s | cluster %s | intent: %s | difficulty %s | score %s\nWHY: %s" % (
        pick["primary_keyword"], cluster["name"], pick.get("search_intent"), pick.get("difficulty"),
        pick.get("score"), pick.get("why_winnable")))

    freq = {}
    for p in existing:
        for l in p["labels"]:
            freq[l] = freq.get(l, 0) + 1
    labels = sorted(freq, key=lambda l: -freq[l])[:60]

    best = generate(pick, cluster, existing, pillar_url, labels)
    body, post_labels, needs_review = build_post(best, pick, cluster)
    title = best["art"]["title"]
    print("RESULT: title=%r seo_score=%d needs_review=%s failed_checks=%s" % (
        title, best["score"], needs_review, best["fails"] or "none"))

    if DRY_RUN:
        print("DRY RUN, not inserting. LABELS:", post_labels)
        print(body)
        return
    blogger.posts().insert(blogId=blog_id, isDraft=True,
                           body={"title": title, "content": body, "labels": post_labels}).execute()
    used.append(pick["primary_keyword"])
    json.dump(used, open("used.json", "w"), indent=1)
    new_file = not os.path.exists("runs.csv")
    with open("runs.csv", "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["date", "keyword", "title", "word_count"])
        w.writerow([date.today().isoformat(), pick["primary_keyword"], title, len(text_of(best["body"]).split())])
    print("Draft saved:", title)


if __name__ == "__main__":
    main()
