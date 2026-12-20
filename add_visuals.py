"""Add a featured image and chart diagrams to an EXISTING Blogger draft. Images only: no text, link, label, widget, comment,
affiliate line or owner note is touched. Never publishes, never calls Gemini.

    python add_visuals.py "Exact draft title"            # plan only (nothing changes)
    python add_visuals.py "Exact draft title" --apply     # backup, host images, update the draft, verify it is still a draft

Without any login: run it from GitHub (Actions > draft-tools > Run workflow). It uses the bot's saved permission, so the blog
owner never has to verify a sign-in. Actions: plan, apply, restore, image-test, delete-image-test.

Auth: browser login (InstalledAppFlow, client_secret.json kept OUTSIDE the repo, credentials in memory only), or the
BLOGGER_REFRESH_TOKEN / GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET environment variables when they are set.
Needs the public images repo (see README) and must run from inside the repo folder.
"""
import html as htmlmod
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
BACKUP_PREFIX = "BACKUP before images: "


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


def status_of(pid, creds):
    """'DRAFT', 'LIVE' or 'UNKNOWN', decided from the list endpoints (a single post's status field is not reliable for drafts)."""
    for st in ("DRAFT", "LIVE"):
        r = requests.get(API + "/posts", headers=_hdr(creds), timeout=60, params={"status": st, "maxResults": 500, "fields": "items(id)"})
        r.raise_for_status()
        if any(p["id"] == pid for p in r.json().get("items", [])):
            return st
    return "UNKNOWN"


def find_draft(title, creds):
    r = requests.get(API + "/posts", headers=_hdr(creds), timeout=60,
                     params={"status": "DRAFT", "fetchBodies": "true", "maxResults": 500, "orderBy": "updated"})
    r.raise_for_status()
    norm = lambda t: t.replace("\u2019", "'").replace("\u2018", "'").strip()
    items = r.json().get("items", [])
    hits = [p for p in items if norm(p.get("title", "")) == norm(title)]
    if not hits:
        raise SystemExit("No draft found with the exact title %r. %d draft(s) are visible (titles are not printed: workflow logs are public)." % (title, len(items)))
    hits.sort(key=lambda p: p.get("updated", ""), reverse=True)
    if len(hits) > 1:
        print("NOTE: %d drafts have this title, using the newest (updated %s, id %s)" % (len(hits), hits[0].get("updated"), hits[0]["id"]))
    return hits[0]


def plan_insertions(content, title, cluster):
    """[(kind, type_or_None, filename, alt, caption)] for the featured image and every pattern the post explains (max MAX_IMAGES)."""
    items = [("featured", None, _slug(title) + "-featured.webp", V.featured_alt(title), "")]
    seen = []
    for h in re.finditer(r"<h[23][^>]*>(.*?)</h[23]>", content, re.S | re.I):
        for t in V.patterns_in(re.sub(r"<[^>]+>", "", h.group(1))):
            if t not in seen:
                seen.append(t)
    generic = {"support-and-resistance", "candlestick-anatomy", "trend-channel", "breakout-and-retest"}   # too common in prose: heading only
    counts = {}
    for p in re.findall(r"<p[^>]*>(.*?)</p>", content, re.S | re.I):
        for t in V.patterns_in(re.sub(r"<[^>]+>", " ", p)):
            counts[t] = counts.get(t, 0) + 1
    for t, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        if n >= 2 and t not in seen and t not in generic:
            seen.append(t)
    print("Pattern mentions in the body (counts only):", counts)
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
                for pm in re.finditer(r"<p[^>]*>(.*?)</p>", out, re.S | re.I):
                    if t in V.patterns_in(re.sub(r"<[^>]+>", " ", pm.group(1))):
                        at = pm.end()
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
    already = [i for i in items if "/assets/" + i[2] in content]      # real image URLs only, not the file names listed in the top comment
    if already:
        raise SystemExit("This draft already contains images from this tool: %s" % [i[2] for i in already])
    print("Draft id %s | patterns found: %s | images planned: %s" % (pid, seen, [i[2] for i in items]))
    preview = "https://www.blogger.com/blog/post/edit/preview/%s/%s" % (BLOG_ID, pid)
    status0 = status_of(pid, creds)
    print("Status:", status0)
    if apply and status0 != "DRAFT":
        raise SystemExit("Refusing to change this post: it is not confirmed to be a draft (%s)." % status0)
    if not apply:
        return {"post_id": pid, "planned": [i[2] for i in items], "applied": False, "preview": preview}

    os.makedirs("backups", exist_ok=True)                       # backups/ is in .gitignore: draft text stays out of the public repo
    backup = os.path.join("backups", (backup_name or _slug(title)) + ".html")
    open(backup, "w", encoding="utf-8").write(content)
    print("Backup saved:", backup)
    backup_draft = None
    if os.environ.get("GITHUB_ACTIONS"):                        # the runner's disk disappears and this repo is public: keep the backup as a private Blogger draft
        try:
            old = find_draft(BACKUP_PREFIX + title, creds)
            r = requests.patch(API + "/posts/" + old["id"], headers=_hdr(creds), json={"content": content}, timeout=60)
            backup_draft = old["id"]
        except SystemExit:
            r = requests.post(API + "/posts", headers=_hdr(creds), params={"isDraft": "true"}, timeout=60,
                              json={"title": BACKUP_PREFIX + title, "content": content, "labels": ["backup"]})
            backup_draft = r.json().get("id") if r.ok else None
        r.raise_for_status()
        print("Backup draft created in Blogger: id", backup_draft)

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
    status = status_of(pid, creds)
    print("Updated. status after update:", status)
    if status != "DRAFT":
        print("WARNING: could not confirm the post is still a draft (%s), restoring the backup" % status)
        restore_from_backup(pid, backup, creds)
    return {"post_id": pid, "images": [(i[2], urls[i[2]]) for i in items if i[2] in urls], "status": status,
            "backup": backup, "backup_draft_id": backup_draft, "preview": preview, "applied": True}


def restore_from_backup(post_id, backup_path, creds):
    r = requests.patch(API + "/posts/" + post_id, headers=_hdr(creds), json={"content": open(backup_path, encoding="utf-8").read()}, timeout=60)
    r.raise_for_status()
    print("Restored draft", post_id, "from", backup_path)


def restore_from_backup_draft(title, creds):
    """Copy the saved backup draft back into the original draft (GitHub route)."""
    backup = find_draft(BACKUP_PREFIX + title, creds)
    orig = find_draft(title, creds)
    r = requests.patch(API + "/posts/" + orig["id"], headers=_hdr(creds), json={"content": backup["content"]}, timeout=60)
    r.raise_for_status()
    print("Restored draft", orig["id"], "from backup draft", backup["id"])


def image_test(creds, repo=IMAGE_REPO):
    """Tiny draft titled 'Image test' with a featured card and one diagram, to check images show in Blogger Preview."""
    blog_name = requests.get(API, headers=_hdr(creds), params={"fields": "name"}, timeout=30).json().get("name") or "faheemjamal.blogspot.com"
    fb, fw, fh = V.render_featured("Image test", "Trading Platforms", blog_name)
    db, dw, dh = V.render_visual("head-and-shoulders")
    files = [("image-test-featured.webp", fb, fw, fh), ("head-and-shoulders-pattern-example.webp", db, dw, dh)]
    urls, err = V.host_images(files, repo)
    if err:
        raise SystemExit("Hosting failed: " + err)
    html = (V.figure_html(urls[files[0][0]], "Image test featured card", fw, fh, "", featured=True)
            + "<p>Image test: the branded card above and the diagram below are hosted on jsDelivr. Delete this draft after checking.</p>"
            + V.figure_html(urls[files[1][0]], "Head and shoulders chart pattern with neckline", dw, dh,
                            "Head and shoulders drawn on synthetic candles. Illustration, not real market data."))
    r = requests.post(API + "/posts", headers=_hdr(creds), params={"isDraft": "true"}, json={"title": "Image test", "content": html}, timeout=60)
    r.raise_for_status()
    p = r.json()
    print("Image test draft id %s status %s" % (p["id"], p.get("status")))
    print("PREVIEW: https://www.blogger.com/blog/post/edit/preview/%s/%s" % (BLOG_ID, p["id"]))


def inspect_draft(title, creds):
    """Read-only. Prints counts only (workflow logs are public): images in the saved draft, their URLs' HTTP status, the IMAGES comment line."""
    p = find_draft(title, creds)
    c = p.get("content", "")
    srcs = re.findall(r'<img[^>]+src="([^"]+)"', c)
    print("post id %s | %d <img> tag(s), %d <figure> tag(s) | updated %s" % (p["id"], len(srcs), c.count("<figure"), p.get("updated")))
    print("status %s | chart widgets %d | calendar widgets %d | signup boxes %d | H2 sections %d | Quick answer %s | disclaimers %d | affiliate text %s" % (
        status_of(p["id"], creds), c.count("tvw-chart"), c.count("tvw-cal"), c.count('class="nli"'), len(re.findall(r"<h2\b", c)),
        "yes" if re.search(r"Quick answer", c) else "no", c.count("Disclaimer:"), "yes" if re.search(r"affiliate", re.sub(r"<!--.*?-->", "", c, flags=re.S), re.I) else "no"))
    m = re.search(r"IMAGES:[^\n]*", c)
    print("top comment:", m.group(0)[:300] if m else "no IMAGES line")
    first_p = c.lower().find("quick answer")
    for m in re.finditer(r'<img[^>]+src="([^"]+)"', c):
        pre = c[:m.start()]
        print("   position:", "%s | after section %d of %d | %s Quick answer" % (m.group(1).split("/")[-1], len(re.findall(r"<h2\b", pre)),
              len(re.findall(r"<h2\b", c)), "after" if 0 <= first_p < m.start() else "before"))
    for u in srcs:
        try:
            r = requests.get(u, timeout=30)
            print("  ", u.split("/")[-1], r.status_code, r.headers.get("content-type"))
        except Exception as e:
            print("  ", u.split("/")[-1], "error", str(e)[:80])


def fix_featured_alt(title, creds):
    """Replace ONLY the alt text of the featured image in an existing draft (new wording, no labels, no &#x27;). Backs up first; keeps it a draft."""
    post = find_draft(title, creds)
    pid, old = post["id"], post["content"]
    if status_of(pid, creds) != "DRAFT":
        raise SystemExit("Refusing: the post is not confirmed as a draft.")
    pat = re.compile(r'(<img\b[^>]*?\ssrc="[^"]*-featured\.webp"[^>]*?\salt=")([^"]*)(")')
    ms = list(pat.finditer(old))
    if len(ms) != 1:
        raise SystemExit("Expected exactly one featured image, found %d. Nothing changed." % len(ms))
    new_alt = V.attr_escape(V.featured_alt(htmlmod.unescape(post["title"])))
    new = old[:ms[0].start(2)] + new_alt + old[ms[0].end(2):]
    if new.replace(new_alt, ms[0].group(2), 1) != old:                       # nothing but the alt attribute may differ
        raise SystemExit("Safety check failed. Nothing changed.")
    os.makedirs("backups", exist_ok=True)
    path = os.path.join("backups", "%s-before-alt.html" % _slug(title))
    open(path, "w", encoding="utf-8").write(old)
    print("Backup written to", path)
    print("old alt:", htmlmod.unescape(ms[0].group(2)))
    print("new alt:", htmlmod.unescape(new_alt))
    r = requests.patch(API + "/posts/" + pid, headers=_hdr(creds), json={"content": new}, timeout=60)
    r.raise_for_status()
    st = status_of(pid, creds)
    print("updated; status now", st)
    if st != "DRAFT":
        requests.patch(API + "/posts/" + pid, headers=_hdr(creds), json={"content": old}, timeout=60)
        raise SystemExit("Not a draft after the update: restored from the backup.")


def delete_draft(title, creds):
    """Delete a DRAFT by exact title. Refuses anything except the test and backup drafts this tool creates."""
    if not (title == "Image test" or title.startswith(BACKUP_PREFIX)):
        raise SystemExit("Refusing to delete %r: only 'Image test' and backup drafts can be deleted here." % title)
    p = find_draft(title, creds)
    r = requests.delete(API + "/posts/" + p["id"], headers=_hdr(creds), timeout=60)
    print("Deleted draft", p["id"], "->", r.status_code)


if __name__ == "__main__":
    argv = sys.argv[1:]
    action = "plan"
    if "--action" in argv:
        i = argv.index("--action")
        action = argv[i + 1]
        del argv[i:i + 2]
    if "--apply" in argv:
        action = "apply"
    nm = None
    if "--backup-name" in argv:
        i = argv.index("--backup-name")
        nm = argv[i + 1]
        del argv[i:i + 2]
    args = [a for a in argv if not a.startswith("--")]
    if action not in ("image-test",) and not args:
        sys.exit(__doc__)
    creds = get_creds()
    if action == "image-test":
        image_test(creds)
    elif action == "delete-image-test":
        delete_draft("Image test", creds)
    elif action == "fix-alt":
        fix_featured_alt(args[0], creds)
    elif action == "inspect":
        inspect_draft(args[0], creds)
    elif action == "restore":
        restore_from_backup_draft(args[0], creds)
    elif action in ("plan", "apply"):
        print(add_visuals_to_existing_draft(args[0], creds=creds, apply=(action == "apply"), backup_name=nm))
    else:
        sys.exit("Unknown action: " + action)
