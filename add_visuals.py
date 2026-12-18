"""Add a featured image and chart diagrams to an EXISTING Blogger draft. Images only: no text, link, label, widget, comment,
affiliate line or owner note is touched. Never publishes, never calls Gemini.

    python add_visuals.py "Exact draft title"            # plan only (nothing changes)
    python add_visuals.py "Exact draft title" --apply     # backup, host images, update the draft, verify it is still a draft

Auth: browser login (InstalledAppFlow, client_secret.json kept OUTSIDE the repo, credentials in memory only), or the
BLOGGER_REFRESH_TOKEN / GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET environment variables when they are set.
Needs the public images repo (see README) and must run from inside the repo folder.
"""
import os
import re
import sys

import requests

import visuals as V

BLOG_ID = os.environ.get("BLOG_ID", "9026806461013472576")
IMAGE_REPO = os.environ.get("GITHUB_REPOSITORY") or "AbishaGill/Blogger"
CLIENT_SECRET = r"C:\Users\Tech Treasure\Documents\Blog\client_secret.json"
SCOPES = ["https://www.googleapis.com/auth/blogger"]
API = "https://www.googleapis.com/blogger/v3/blogs/%s" % BLOG_ID
MAX_IMAGES = 6


def get_creds():
    if os.environ.get("BLOGGER_REFRESH_TOKEN"):
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        c = Credentials(None, refresh_token=os.environ["BLOGGER_REFRESH_TOKEN"], client_id=os.environ["GOOGLE_CLIENT_ID"],
                        client_secret=os.environ["GOOGLE_CLIENT_SECRET"], token_uri="https://oauth2.googleapis.com/token")
        c.refresh(Request())
        return c
    from google_auth_oauthlib.flow import InstalledAppFlow
    return InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET, SCOPES).run_local_server(port=0)


def _hdr(creds):
    if creds.expired or not creds.token:
        from google.auth.transport.requests import Request
        creds.refresh(Request())
    return {"Authorization": "Bearer " + creds.token}


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:50]


def find_draft(title, creds):
    r = requests.get(API + "/posts", headers=_hdr(creds), timeout=60,
                     params={"status": "DRAFT", "fetchBodies": "true", "maxResults": 500, "orderBy": "updated"})
    r.raise_for_status()
    hits = [p for p in r.json().get("items", []) if p.get("title", "").strip() == title.strip()]
    if not hits:
        raise SystemExit("No draft found with the exact title: %r" % title)
    hits.sort(key=lambda p: p.get("updated", ""), reverse=True)
    if len(hits) > 1:
        print("NOTE: %d drafts have this title, using the newest (updated %s, id %s)" % (len(hits), hits[0].get("updated"), hits[0]["id"]))
    return hits[0]


def plan_insertions(content, title, cluster):
    """[(kind, type_or_None, filename, alt, caption)] for the featured image and every pattern the post explains (max MAX_IMAGES)."""
    items = [("featured", None, _slug(title) + "-featured.webp", "%s: %s" % (title, cluster), "")]
    seen = []
    for h in re.finditer(r"<h[23][^>]*>(.*?)</h[23]>", content, re.S | re.I):
        for t in V.patterns_in(re.sub(r"<[^>]+>", "", h.group(1))):
            if t not in seen:
                seen.append(t)
    for t in seen[:MAX_IMAGES - 1]:
        name, ttl, alt = V.LIBRARY[t]
        items.append(("diagram", t, name + ".webp", alt,
                      "%s drawn on synthetic candles, with each part of the pattern labelled. Illustration, not real market data." % ttl))
    return items, seen


def insert_images(content, items, urls, dims):
    """Insert figures only. Returns (new_content, inserted_figures)."""
    out, figs = content, []
    for kind, t, name, alt, cap in items:
        w, h = dims[name]
        fig = V.figure_html(urls[name], alt, w, h, cap, featured=(kind == "featured"))
        if kind == "featured":
            m = re.search(r"<p[^>]*>\s*(?:<[^>]+>\s*)*Quick answer.*?</p>", out, re.S | re.I) or re.search(r"</p>", out)
            at = m.end() if m else 0
        else:
            at = None
            for hm in re.finditer(r"<h[23][^>]*>(.*?)</h[23]>", out, re.S | re.I):
                if t in V.patterns_in(re.sub(r"<[^>]+>", "", hm.group(1))):
                    q = out.find("</p>", hm.end())
                    at = q + 4 if q != -1 else hm.end()
                    break
            if at is None:
                continue
        out = out[:at] + fig + out[at:]
        figs.append(fig)
    return out, figs


def add_visuals_to_existing_draft(title, creds=None, apply=False, backup_name=None, repo=IMAGE_REPO):
    creds = creds or get_creds()
    post = find_draft(title, creds)
    content, pid = post["content"], post["id"]
    blog_name = requests.get(API, headers=_hdr(creds), params={"fields": "name,url"}, timeout=30).json().get("name") or "faheemjamal.blogspot.com"
    cluster = (post.get("labels") or ["Trading"])[0]
    items, seen = plan_insertions(content, title, cluster)
    already = [i for i in items if i[2].rsplit(".", 1)[0] in content]
    if already:
        raise SystemExit("This draft already contains images from this tool: %s" % [i[2] for i in already])
    print("Draft id %s | patterns found: %s | images planned: %s" % (pid, seen, [i[2] for i in items]))
    preview = "https://www.blogger.com/blog/post/edit/preview/%s/%s" % (BLOG_ID, pid)
    if not apply:
        return {"post_id": pid, "planned": [i[2] for i in items], "applied": False, "preview": preview}

    os.makedirs("backups", exist_ok=True)                       # backups/ is in .gitignore: draft text stays out of the public repo
    backup = os.path.join("backups", (backup_name or _slug(title)) + ".html")
    open(backup, "w", encoding="utf-8").write(content)
    print("Backup saved:", backup)

    files, dims = [], {}
    for kind, t, name, alt, cap in items:
        b, w, h = V.render_featured(title, cluster, blog_name) if kind == "featured" else V.render_visual(t)
        files.append((name, b, w, h))
        dims[name] = (w, h)
    urls, err = V.host_images(files, repo)
    if err:
        raise SystemExit("Hosting failed, draft NOT changed: " + err)
    new, figs = insert_images(content, items, urls, dims)
    check = new
    for f in figs:
        check = check.replace(f, "", 1)
    assert check == content, "safety check failed: something other than the images changed"       # text untouched, byte for byte
    r = requests.patch(API + "/posts/" + pid, headers=_hdr(creds), json={"content": new}, timeout=60)
    r.raise_for_status()
    after = requests.get(API + "/posts/" + pid, headers=_hdr(creds), params={"fields": "id,status,title"}, timeout=30).json()
    print("Updated. status after update:", after.get("status"))
    if after.get("status") != "DRAFT":
        print("WARNING: the post is not a draft any more, restoring the backup")
        restore_from_backup(pid, backup, creds)
    return {"post_id": pid, "images": [(i[2], urls[i[2]]) for i in items if i[2] in urls], "status": after.get("status"),
            "backup": backup, "preview": preview, "applied": True}


def restore_from_backup(post_id, backup_path, creds):
    r = requests.patch(API + "/posts/" + post_id, headers=_hdr(creds), json={"content": open(backup_path, encoding="utf-8").read()}, timeout=60)
    r.raise_for_status()
    print("Restored draft", post_id, "from", backup_path)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    nm = sys.argv[sys.argv.index("--backup-name") + 1] if "--backup-name" in sys.argv else None
    if nm in args:
        args.remove(nm)
    print(add_visuals_to_existing_draft(args[0], apply="--apply" in sys.argv, backup_name=nm))
