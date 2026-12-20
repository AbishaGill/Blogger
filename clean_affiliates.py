"""One-off cleanup: strip affiliate disclosure lines, [AFFILIATE: ...] paragraphs and the '[Add your own view ...]' owner line
from the existing Blogger DRAFTS. Nothing else is touched. Never publishes, never calls Gemini.

    python clean_affiliates.py            # plan: lists every draft and what would be removed (changes nothing)
    python clean_affiliates.py --apply    # back up each changed draft to backups/drafts/, update it, confirm it is still a draft
    python clean_affiliates.py --restore  # put every backed-up draft back exactly as it was

Run it on your own computer (titles are printed, so do not run it in public GitHub logs). Backups stay in backups/ (git-ignored).
"""
import json
import os
import re
import sys

import requests

from add_visuals import API, _hdr, get_creds, status_of

BACKUP_DIR = os.path.join("backups", "drafts")
SKIP_PREFIXES = ("BACKUP before", "Image test")          # our own safety copies and test drafts are never touched

P = r"<p\b[^>]*>(?:(?!</p>).)*?</p>"
EMPTY_P = r"(?:\s*<p\b[^>]*>\s*(?:<br\s*/?>|&nbsp;|\s)*</p>)?"
DISCLOSURE = re.compile(r"[ \t]*<p\b[^>]*>(?:(?!</p>).)*?Affiliate disclosure(?:(?!</p>).)*?</p>[ \t]*\n?" + EMPTY_P, re.S | re.I)
OWNER = re.compile(r"[ \t]*<p\b[^>]*>(?:(?!</p>).)*?\[Add your own view(?:(?!</p>).)*?</p>[ \t]*\n?" + EMPTY_P, re.S | re.I)
AFF_P = re.compile(r"[ \t]*(" + P + r")[ \t]*\n?" + EMPTY_P, re.S | re.I)
MANUAL_TEXT = []
AFF_COMMENT = re.compile(r"^AFFILIATE PLACEHOLDERS TO REPLACE OR DELETE[^\n]*\n", re.M)


def words(html):
    return len(re.sub(r"<[^>]+>", " ", html).split())


def clean(content):
    """Returns (new_content, counts, manual) where manual = placeholders inside longer paragraphs (left alone, reported)."""
    counts = {"disclosure": 0, "affiliate_lines": 0, "owner_line": 0, "comment_line": 0}
    new, counts["disclosure"] = DISCLOSURE.subn("", content)
    new, counts["owner_line"] = OWNER.subn("", new)

    manual = 0

    def aff(m):
        nonlocal manual
        para = m.group(1)
        if "[AFFILIATE" not in para.upper():
            return m.group(0)
        if words(para) <= 14:                               # a lead-in plus the placeholder, e.g. "Tool I would start with: [AFFILIATE: x]"
            counts["affiliate_lines"] += 1
            return ""
        manual += 1
        MANUAL_TEXT.append(" ".join(re.sub(r"<[^>]+>", " ", para).split()))
        return m.group(0)
    new = AFF_P.sub(aff, new)
    new, counts["comment_line"] = AFF_COMMENT.subn("", new)
    return new, counts, manual


def structure(c):
    return (len(re.findall(r"<h[1-6]\b", c)), len(re.findall(r"<a\s", c)), len(re.findall(r"<img\b", c)), len(re.findall(r"<table\b", c)),
            len(re.findall(r"<script\b", c)), c.count("<!--"))


def list_drafts(creds):
    out, token = [], None
    while True:
        params = {"status": "DRAFT", "fetchBodies": "true", "maxResults": 500, "orderBy": "updated"}
        if token:
            params["pageToken"] = token
        r = requests.get(API + "/posts", headers=_hdr(creds), params=params, timeout=90)
        r.raise_for_status()
        j = r.json()
        out += j.get("items", [])
        token = j.get("nextPageToken")
        if not token:
            return out


INLINE = re.compile(r"\[AFFILIATE:\s*([^\]]+?)\s*\]", re.I)


def inline_main():
    """Replace each leftover inline [AFFILIATE: label] with its plain label; nothing else changes. Backs up the current text first."""
    creds = get_creds()
    for p in list_drafts(creds):
        title, pid, content = p.get("title", ""), p["id"], p.get("content", "")
        if title.startswith(SKIP_PREFIXES) or "[AFFILIATE" not in content.upper():
            continue
        new, n = INLINE.subn(lambda m: m.group(1), content)
        old_paras = [x for x in re.findall(r"<p\b[^>]*>(?:(?!</p>).)*?</p>", content, re.S) if "[AFFILIATE" in x.upper()]
        new_paras = [INLINE.sub(lambda m: m.group(1), x) for x in old_paras]
        print("%s | %d token(s)" % (title[:70], n))
        for a, b in zip(old_paras, new_paras):
            print("   BEFORE:", " ".join(re.sub(r"<[^>]+>", " ", a).split())[:600])
            print("   AFTER :", " ".join(re.sub(r"<[^>]+>", " ", b).split())[:600])
        os.makedirs(BACKUP_DIR, exist_ok=True)
        open(os.path.join(BACKUP_DIR, pid + ".before-inline.html"), "w", encoding="utf-8").write(content)
        requests.patch(API + "/posts/" + pid, headers=_hdr(creds), json={"content": new}, timeout=60).raise_for_status()
        st = status_of(pid, creds)
        print("   updated, now a %s" % st)
        if st != "DRAFT":
            requests.patch(API + "/posts/" + pid, headers=_hdr(creds), json={"content": content}, timeout=60)
            sys.exit("STOP: not a draft after the update; restored.")


def main():
    if "--inline" in sys.argv:
        return inline_main()
    apply, restore = "--apply" in sys.argv, "--restore" in sys.argv
    creds = get_creds()
    if restore:
        manifest = json.load(open(os.path.join(BACKUP_DIR, "manifest.json"), encoding="utf-8"))
        for pid, title in manifest.items():
            c = open(os.path.join(BACKUP_DIR, pid + ".html"), encoding="utf-8").read()
            requests.patch(API + "/posts/" + pid, headers=_hdr(creds), json={"content": c}, timeout=60).raise_for_status()
            print("restored %s: %s | still a %s" % (pid, title, status_of(pid, creds)))
        return
    drafts = list_drafts(creds)
    print("%d draft(s) found\n" % len(drafts))
    manifest_path = os.path.join(BACKUP_DIR, "manifest.json")
    manifest = json.load(open(manifest_path, encoding="utf-8")) if os.path.exists(manifest_path) else {}
    changed = 0
    for p in drafts:
        title, pid, content = p.get("title", ""), p["id"], p.get("content", "")
        if title.startswith(SKIP_PREFIXES):
            print("SKIP (our own safety copy)  %s" % title)
            continue
        del MANUAL_TEXT[:]
        new, counts, manual = clean(content)
        for t in MANUAL_TEXT:
            print("      manual paragraph: " + t[:400])
        n = sum(counts.values())
        print("%-9s %s | %s%s" % ("CHANGE" if new != content else "nothing", title[:70], counts, ("  MANUAL: %d placeholder(s) inside a longer paragraph" % manual) if manual else ""))
        if new == content or not apply:
            continue
        # safety: only paragraphs/comment lines were removed, structure is otherwise identical
        a, b = structure(content), structure(new)
        assert a[:5] == b[:5] and a[5] - b[5] in (0,), "structure changed unexpectedly for %s: %s -> %s" % (pid, a, b)
        os.makedirs(BACKUP_DIR, exist_ok=True)
        open(os.path.join(BACKUP_DIR, pid + ".html"), "w", encoding="utf-8").write(content)
        manifest[pid] = title
        json.dump(manifest, open(manifest_path, "w", encoding="utf-8"), indent=1)
        r = requests.patch(API + "/posts/" + pid, headers=_hdr(creds), json={"content": new}, timeout=60)
        r.raise_for_status()
        st = status_of(pid, creds)
        print("   updated, now a %s" % st)
        if st != "DRAFT":
            requests.patch(API + "/posts/" + pid, headers=_hdr(creds), json={"content": content}, timeout=60)
            sys.exit("STOP: %s is not a draft after the update; restored it from the backup." % pid)
        changed += 1
    print("\n%s: %d draft(s) %s." % ("APPLIED" if apply else "PLAN ONLY", changed if apply else 0, "updated" if apply else "changed"))


if __name__ == "__main__":
    main()
