"""One-off script: create the Privacy Policy and Trading Checklist static pages on Blogger.

Usage (from the repo folder):
  python create_pages.py --email you@example.com --preview   # prints the page bodies, no login, nothing sent
  python create_pages.py --email you@example.com --publish   # browser login, then pages.insert (REST) (live)

Auth: InstalledAppFlow with client_secret.json kept OUTSIDE the repo. Credentials stay in memory only;
no token file is written and nothing about the token is printed.
"""
import argparse
import re
import sys
from pathlib import Path

import requests

BLOG_ID = "9026806461013472576"
BLOG_URL = "https://faheemjamal.blogspot.com"
SCOPES = ["https://www.googleapis.com/auth/blogger"]
CLIENT_SECRET = r"C:\Users\Tech Treasure\Documents\Blog\client_secret.json"
HERE = Path(__file__).resolve().parent

PAGES = [  # (exact title, body file, expected address)
    ("Privacy Policy", "privacy-policy.html", "/p/privacy-policy.html"),
    ("Trading Checklist", "checklist-page.html", "/p/trading-checklist.html"),
]


def body_for(fname, email):
    html = (HERE / fname).read_text(encoding="utf-8").lstrip("\ufeff")
    html = re.sub(r"^\s*<!--.*?-->\s*", "", html, count=1, flags=re.S)  # drop the instruction comment
    return html.replace("{{CONTACT_EMAIL}}", email).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True, help="public contact email for the privacy policy")
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--publish", action="store_true")
    a = ap.parse_args()
    if not re.fullmatch(r"[^@\s<>\"']+@[^@\s<>\"']+\.[A-Za-z]{2,}", a.email):
        sys.exit("That does not look like an email address.")
    bodies = {t: body_for(f, a.email) for t, f, _ in PAGES}
    if a.preview or not a.publish:
        for t, b in bodies.items():
            print("=" * 30, t, "=" * 30)
            print(b)
        return

    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET, SCOPES).run_local_server(port=0)
    api = f"https://www.googleapis.com/blogger/v3/blogs/{BLOG_ID}/pages"
    hdr = {"Authorization": "Bearer " + creds.token}  # in memory only, never printed

    r = requests.get(api, headers=hdr, params={"status": ["live", "draft"], "fetchBodies": "false"}, timeout=30)
    if not r.ok:
        sys.exit(f"pages.list failed: HTTP {r.status_code} {r.json().get('error', {}).get('message', '')}")
    existing = r.json().get("items", [])
    have = {p["title"].strip().lower(): p for p in existing}
    results = {}
    for title, _, want in PAGES:
        if title.lower() in have:
            print(f"SKIP {title!r}: a page with this title already exists -> {have[title.lower()].get('url')}")
            results[title] = have[title.lower()].get("url")
            continue
        r = requests.post(api, headers=hdr, params={"isDraft": "false"}, timeout=60,
                          json={"title": title, "content": bodies[title]})
        if not r.ok:
            sys.exit(f"pages.insert failed: HTTP {r.status_code} {r.json().get('error', {}).get('message', '')}")
        p = r.json()
        results[title] = p.get("url")
        print(f"CREATED {title!r}: {p.get('url')}")

    print("\nChecks:")
    for title, _, want in PAGES:
        url = results.get(title)
        if not url:
            print(f"  {title}: no URL"); continue
        try:
            r = requests.get(url, timeout=30, allow_redirects=True)
            code, final = r.status_code, r.url
        except Exception as e:
            code, final = f"error {type(e).__name__}", url
        ok_addr = final.split("?")[0].endswith(want)
        print(f"  {title}: HTTP {code}  {final}  address {'OK' if ok_addr else 'DIFFERENT from ' + want}")


if __name__ == "__main__":
    main()
