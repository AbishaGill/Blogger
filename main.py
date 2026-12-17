import os, json
from google import genai
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

MODEL = "gemini-3.5-flash-lite"
client = genai.Client()

def ask(prompt):
    r = client.models.generate_content(model=MODEL, contents=prompt)
    return r.text

def parse(t):
    t = t.strip().removeprefix("```json").removesuffix("```").strip()
    return json.loads(t)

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
    body = f"<!-- META: {art['meta_description']} -->\n" + art["html"]
    blogger.posts().insert(blogId=os.environ["BLOG_ID"], isDraft=True,
        body={"title": art["title"], "content": body,
              "labels": art["labels"]}).execute()
    used.append(topic)
    print("Draft saved:", art["title"])

json.dump(used, open("used.json", "w"), indent=1)
