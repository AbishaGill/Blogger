import os, re, json, time, html as htmlmod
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
DRY_RUN = os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "yes")

client = genai.Client()
CFG = types.GenerateContentConfig(response_mime_type="application/json")


def ask(prompt):
    last = None
    for attempt in range(6):
        for m in MODELS:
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
    return json.loads(t[min(starts):end + 1])


def words(s):
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 3}


def too_close(topic, titles):
    a = words(topic)
    for t in titles:
        b = words(t)
        if a and b and len(a & b) / len(a | b) >= 0.6:
            return t
    return None


def get_existing(blogger, blog_id):
    posts, token = [], None
    while True:
        r = blogger.posts().list(blogId=blog_id, status="live", maxResults=500, fetchBodies=False,
                                 pageToken=token, fields="nextPageToken,items(title,url,labels)").execute()
        posts += [{"title": p["title"], "url": p["url"], "labels": p.get("labels", [])}
                  for p in r.get("items", [])]
        token = r.get("nextPageToken")
        if not token:
            return posts


def pick_topic(existing, used):
    titles = [p["title"] for p in existing]
    # 1) owner seed keywords first
    if os.path.exists("topics_seed.txt"):
        for line in open("topics_seed.txt", encoding="utf-8"):
            kw = line.strip()
            if kw and not kw.startswith("#") and kw not in used and not too_close(kw, titles):
                print("Topic from seed file:", kw)
                return kw
    # 2) model suggests, code double-checks overlap
    rejected = []
    for _ in range(4):
        out = parse(ask(f"""You plan content for an educational trading blog.
Pick ONE new long-tail article topic with clear search intent (beginner or intermediate questions,
small accounts, risk management, indicators, session timing, position sizing, trading psychology, etc).
It must NOT overlap or cannibalize any existing post below. If it is close to one, pick another topic.
Existing posts: {json.dumps(titles[-300:])}
Already used topics: {json.dumps(used[-100:])}
Rejected this run: {json.dumps(rejected)}
Return JSON: {{"topic": "..."}}"""))
        topic = out["topic"] if isinstance(out, dict) else str(out[0])
        clash = too_close(topic, titles + used)
        if not clash:
            return topic
        print("Rejected topic (too close to '%s'): %s" % (clash, topic))
        rejected.append(topic)
    raise SystemExit("Could not find a non-overlapping topic")


def related_candidates(topic, existing, n=25):
    tw = words(topic)
    scored = sorted(existing, key=lambda p: -len(tw & words(p["title"] + " " + " ".join(p["labels"]))))
    return scored[:n]


def write_article(topic, candidates):
    return parse(ask(f"""Write an educational trading article for a blog about: {topic}

STRUCTURE (HTML body only, no <h1>, no <html>/<body>):
1. Answer-first intro: first 2-3 sentences directly answer the search query.
2. Then the marker <!--CHART--> on its own line.
3. A key takeaways box: <div class="key-takeaways" style="background:#f4f8ff;border-left:4px solid #1a73e8;padding:14px 18px;margin:18px 0"><strong>Key takeaways</strong><ul>3-5 <li>...</li></ul></div>
4. Body with H2 and H3 headings, short paragraphs (2-3 sentences), lists where useful.
5. A how-to / step-by-step section (<ol>) where relevant to the topic.
6. The marker <!--CALENDAR--> on its own line right before the FAQ.
7. FAQ: <h2>FAQ</h2> with exactly 4 questions as <h3> and short answers.
8. Final risk disclaimer paragraph (educational only, not financial advice, trading carries risk of loss).
Length 1500-2000 words. No filler, no repeated points.

RULES
- Never give buy/sell signals or trade calls, never promise profit.
- Never invent prices, statistics, dates, or named studies. Use generic numbers only as clearly labelled examples.
- Educational, neutral, human tone. Leave room for personal experience (do not fake personal anecdotes).
- Internal links: choose 2-3 from the list below that are genuinely relevant and link them naturally inside body
  sentences with descriptive anchor text, as <a href="URL">anchor</a>. Use ONLY URLs from this list, exact match.
  Candidates: {json.dumps([{"title": c["title"], "url": c["url"]} for c in candidates])}

Return valid JSON with keys:
title (under 60 chars), meta_description (under 155 chars), slug (lowercase-hyphenated, 3-6 words),
labels (3-5 strings), symbol (one of {SYMBOLS}, most relevant to the topic),
image_query (2-3 English words for a stock photo search), image_alt (descriptive alt text), html (the body)."""))


def tv_chart(symbol):
    cfg = json.dumps({"autosize": True, "symbol": symbol, "interval": "D", "timezone": "Etc/UTC",
                      "theme": "light", "style": "1", "locale": "en", "allow_symbol_change": True,
                      "support_host": "https://www.tradingview.com"})
    return ('<div class="tradingview-widget-container" style="height:520px;width:100%;margin:20px 0">'
            '<div class="tradingview-widget-container__widget" style="height:calc(100% - 32px);width:100%"></div>'
            '<div class="tradingview-widget-copyright"><a href="https://www.tradingview.com/" rel="noopener nofollow" target="_blank">'
            '<span>Track all markets on TradingView</span></a></div>'
            '<script type="text/javascript" src="https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js" async>'
            + cfg + '</script></div>')


def tv_calendar():
    cfg = json.dumps({"colorTheme": "light", "isTransparent": False, "width": "100%", "height": "450",
                      "locale": "en", "importanceFilter": "-1,0,1", "currencyFilter": "USD,EUR,GBP,JPY"})
    return ('<div class="tradingview-widget-container" style="height:450px;width:100%;margin:20px 0">'
            '<div class="tradingview-widget-container__widget"></div>'
            '<div class="tradingview-widget-copyright"><a href="https://www.tradingview.com/economic-calendar/" rel="noopener nofollow" target="_blank">'
            '<span>Economic calendar by TradingView</span></a></div>'
            '<script type="text/javascript" src="https://s3.tradingview.com/external-embedding/embed-widget-events.js" async>'
            + cfg + '</script></div>')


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
                    '<figcaption style="font-size:12px;color:#666">Photo by <a href="%s?utm_source=blog&amp;utm_medium=referral" rel="nofollow">%s</a> on '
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
                    '<figcaption style="font-size:12px;color:#666">Photo by <a href="%s" rel="nofollow">%s</a> on '
                    '<a href="https://www.pexels.com" rel="nofollow">Pexels</a></figcaption></figure>'
                    % (p["src"]["large"], htmlmod.escape(alt, True), p["photographer_url"], htmlmod.escape(p["photographer"])))
    except Exception as e:
        print("Header image skipped:", str(e)[:100])
    return ""


NOTE_BOX = ('<div style="background:#fff8e1;border:2px dashed #f9a825;padding:14px 18px;margin:18px 0">'
            '<strong>YOUR NOTE:</strong> add 2 to 3 lines of your own view or experience here, then delete this box.</div>')


def author_box():
    return ('<div style="border-top:1px solid #ddd;margin-top:30px;padding-top:14px"><strong>About the author: %s</strong><br>%s</div>'
            % (htmlmod.escape(AUTHOR_NAME), htmlmod.escape(AUTHOR_BIO)))


def clean_links(body, allowed):
    # keep only internal links that exist on the blog; unwrap anything else
    return re.sub(r'<a\s+href="([^"]+)"[^>]*>(.*?)</a>',
                  lambda m: m.group(0) if m.group(1) in allowed else m.group(2), body, flags=re.S)


def build_body(art, existing):
    body = art["html"]
    body = clean_links(body, {p["url"] for p in existing})
    symbol = art.get("symbol") if art.get("symbol") in SYMBOLS else "FX:EURUSD"
    body = place(body, "<!--CHART-->", tv_chart(symbol), r"</p>", True)
    body = place(body, "<!--CALENDAR-->", tv_calendar(), r"<h2[^>]*>\s*(FAQ|Frequently)", False)
    # YOUR NOTE box near the top: after key takeaways if present, else after first paragraph
    m = re.search(r'class="key-takeaways".*?</div>', body, re.S)
    if m:
        body = body[:m.end()] + NOTE_BOX + body[m.end():]
    else:
        body = NOTE_BOX + body
    img = header_image(art.get("image_query", "trading charts"), art.get("image_alt", art["title"]))
    meta = " ".join(art["meta_description"].split())[:155].replace("--", "-")
    slug = re.sub(r"[^a-z0-9-]+", "-", art.get("slug", "").lower()).strip("-")
    return "<!-- META: %s | SLUG: %s -->\n" % (meta, slug) + img + body + author_box()


def main():
    used = json.load(open("used.json")) if os.path.exists("used.json") else []
    creds = Credentials(None, refresh_token=os.environ["BLOGGER_REFRESH_TOKEN"],
                        client_id=os.environ["GOOGLE_CLIENT_ID"], client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
                        token_uri="https://oauth2.googleapis.com/token")
    blogger = build("blogger", "v3", credentials=creds)
    blog_id = os.environ["BLOG_ID"]

    existing = get_existing(blogger, blog_id)
    print("Existing live posts:", len(existing))
    topic = pick_topic(existing, used)
    print("Topic:", topic)

    art = None
    for _ in range(3):
        try:
            art = write_article(topic, related_candidates(topic, existing))
            art["html"], art["title"], art["meta_description"]
            break
        except Exception as e:
            print("Parse or API error, retrying:", str(e)[:100])
            art = None
    if art is None:
        raise SystemExit("Article generation failed")

    body = build_body(art, existing)
    if DRY_RUN:
        print("DRY RUN, not inserting.\nTITLE:", art["title"], "\nLABELS:", art.get("labels"))
        print(body)
        return
    blogger.posts().insert(blogId=blog_id, isDraft=True,
                           body={"title": art["title"], "content": body, "labels": art.get("labels", [])}).execute()
    used.append(topic)
    json.dump(used, open("used.json", "w"), indent=1)
    print("Draft saved:", art["title"])


if __name__ == "__main__":
    main()
