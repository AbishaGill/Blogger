import os, json, time
from google import genai
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]
client = genai.Client()

def ask(prompt):
    last = None
    for attempt in range(6):
        for m in MODELS:
            try:
                return client.models.generate_content(model=m, contents=prompt).text
            except Exception as e:
                last = e
                print("Retry", attempt + 1, m, str(e)[:100])
        time.sleep(20 * (attempt + 1))
    raise last

def parse(t):
    t = t.strip()
    starts = [i for i in (t.find("{"), t.find("[")) if i != -1]
    start = min(starts)
    end = max(t.rfind("}"), t.rfind("]"))
    return json.loads(t[start:end + 1])

used = json.load(open("used.json")) if os.path.exists("used.json") else []

topics = parse(ask(f"""You run an educational trading blog.
Suggest 2 new long tail article topics with real search demand.
Avoid these used topics: {used[-100:]}
Return only a JSON list of 2 strings."""))

creds = Credentials(None,
    refresh_token=os.environ["BLOGGER_REFRESH_TOKEN"],
    client_id=os.environ["GOOGLE_CLIENT_ID"],
    client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
    token_uri="https://oauth2.googleapis.com/token")
blogger = build("blogger", "v3", credentials=creds)

for topic in topics:
    art = None
    for _ in range(3):
        try:
            art = parse(ask(f"""Write an SEO optimized educational trading article on: {topic}
Rules:
- 1200 to 1800 words, clear search intent, human tone, no fluff
- Use H2 and H3 tags, short paragraphs, one FAQ section with 4 questions
- Never give direct buy or sell advice, no guaranteed profit claims
- Never invent prices, stats or dates
- End with a short risk disclaimer
Return only valid JSON with keys:
title (under 60 chars), meta_description (under 155 chars),
labels (list of 3 to 5 strings), html (article body as HTML, no h1)"""))
            break
        except Exception as e:
            print("Parse or API error, retrying:", str(e)[:100])
    if art is None:
        print("Skipped topic:", topic)
        continue
    body = f"<!-- META: {art['meta_description']} -->\n" + art["html"]
    blogger.posts().insert(blogId=os.environ["BLOG_ID"], isDraft=True,
        body={"title": art["title"], "content": body,
              "labels": art["labels"]}).execute()
    used.append(topic)
    json.dump(used, open("used.json", "w"), indent=1)
    print("Draft saved:", art["title"])
