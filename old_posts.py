"""Triage and (optionally) revert OLD live posts. Never deletes, never publishes new content. Run it on your own computer.

    python old_posts.py triage                 # writes backups/triage.csv (title, url, words, labels, category); prints counts only
    python old_posts.py revert                 # backs up, then reverts the 9 software posts (crack/patch, pirated game, software downloads) to DRAFT
    python old_posts.py restore                # re-publishes every post listed in backups/old_posts/manifest.json (with its original date)

Auth: browser login (client_secret.json outside the repo, credentials in memory only), same as add_visuals.py.
Backups go to backups/ (git-ignored). Reverting is reversible: the post becomes a draft with its content intact, restore publishes it again.
"""
import csv
import html as htmlmod
import json
import os
import re
import sys

import requests

from add_visuals import API, _hdr, get_creds, status_of

BACKUP_DIR = os.path.join("backups", "old_posts")
MANIFEST = os.path.join(BACKUP_DIR, "manifest.json")
REVERT_CATEGORIES = {"software-crack", "software-pirated-game", "software-download"}
EXPECTED_REVERTS = 9

CRACK = re.compile(r"\b(cracks?|cracked|patch(?:ed)?|keygen|key\s?gen|serial\s?(?:keys?|numbers?)|licen[cs]e\s?keys?|product\s?keys?|activat(?:ion|or)|"
                   r"registered\s?version|premium\s?unlocked|mod\s?apk|pre-?activated|torrent|warez|nulled)\b", re.I)
SOFTWARE = re.compile(r"\b(download|setup|installer|install|apk|idm|filmora|driverpack|vlc|avast|firefox|winrar|photoshop|office|windows\s?\d+|"
                      r"antivirus|software|offline|exe|rar|iso|pc\s?game|full\s?game|latest\s?version|crack)\b", re.I)
JOBS = re.compile(r"\b(jobs?|vacanc(?:y|ies)|scholarships?|admissions?|mcqs?|past\s?papers?|css|pms|ombudsman|bps-?\d+|bs-?\d+|recruitment|result|current\s?affairs|"
                  r"general\s?knowledge|pakistan\s?studies)\b", re.I)
RELIGION = re.compile(r"\b(islam\w*|quran|hadith|allah|buddha|iqbal|bayan|maulana|eid|history\s?of|salient\s?feature|constitution)\b", re.I)
GAMES = re.compile(r"\b(games?|gameplay|pubg|gta|fifa|red\s?dead|need\s?for\s?speed|minecraft)\b", re.I)
TRADING = re.compile(r"\b(trad(?:e|es|er|ers|ing)|forex|crypto\w*|bitcoin|btc|ethereum|eth|xrp|stocks?|invest\w*|candlestick|chart|pips?|stop\s?loss|"
                     r"position\s?siz\w*|risk\s?management|price\s?action|technical\s?analysis)\b", re.I)


def text_of(h):
    return " ".join(htmlmod.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style).*?</\1>", " ", h, flags=re.S | re.I))).split())


def categorise(title, body_text):
    """First match wins. software-crack = software wording plus crack, patch, keygen, serial key, activation or 'registered version' wording.
    Only software-crack is ever reverted; the other software categories are reported for a human decision."""
    head = title + " " + body_text[:1500]
    if SOFTWARE.search(title + " " + body_text[:400]) and CRACK.search(head):
        return "software-crack"
    if GAMES.search(title) and re.search(r"\b(free\s?download|full\s?version|setup|pc\s?(?:game|full))\b", title, re.I):
        return "software-pirated-game"                      # paid game offered as a free full download: listed, NOT reverted automatically
    if SOFTWARE.search(title) and re.search(r"\b(download|setup|installer|offline|apk|free)\b", title, re.I):
        return "software-download"                          # freeware downloads: listed, NOT reverted automatically
    if GAMES.search(title):
        return "games"
    if JOBS.search(title):
        return "jobs-education"
    if RELIGION.search(title):
        return "religion-history"
    if TRADING.search(title):
        return "trading"
    return "other"


def list_live(creds):
    out, token = [], None
    while True:
        params = {"status": "LIVE", "fetchBodies": "true", "maxResults": 500}
        if token:
            params["pageToken"] = token
        r = requests.get(API + "/posts", headers=_hdr(creds), params=params, timeout=120)
        r.raise_for_status()
        j = r.json()
        out += j.get("items", [])
        token = j.get("nextPageToken")
        if not token:
            return out


def triage(creds):
    posts = list_live(creds)
    rows = []
    for p in posts:
        t = text_of(p.get("content", ""))
        rows.append({"title": p.get("title", ""), "url": p.get("url", ""), "word_count": len(t.split()), "labels": "|".join(p.get("labels", [])),
                     "category": categorise(p.get("title", ""), t), "id": p["id"], "published": p.get("published", "")})
    os.makedirs("backups", exist_ok=True)
    with open(os.path.join("backups", "triage.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["title", "url", "word_count", "labels", "category", "id", "published"])
        w.writeheader()
        w.writerows(rows)
    counts = {}
    for r in rows:
        counts[r["category"]] = counts.get(r["category"], 0) + 1
    print("%d live posts written to backups/triage.csv" % len(rows))
    for k, v in sorted(counts.items(), key=lambda kv: -kv[1]):
        print("  %-18s %d" % (k, v))
    short = sum(1 for r in rows if r["word_count"] < 300)
    print("  under 300 words:    %d" % short)
    return posts


def revert(creds):
    posts = list_live(creds)
    targets = []
    for p in posts:
        t = text_of(p.get("content", ""))
        if categorise(p.get("title", ""), t) in REVERT_CATEGORIES:
            targets.append(p)
    print("%d post(s) in the software group (crack/patch, pirated game, free software downloads)" % len(targets))
    if len(targets) != EXPECTED_REVERTS:                       # the owner approved exactly this group of 9; anything else needs a new decision
        sys.exit("STOP: expected %d posts, found %d. Nothing was changed." % (EXPECTED_REVERTS, len(targets)))
    os.makedirs(BACKUP_DIR, exist_ok=True)
    manifest = json.load(open(MANIFEST, encoding="utf-8")) if os.path.exists(MANIFEST) else {}
    for p in targets:                                         # 1) every backup is written before anything changes
        open(os.path.join(BACKUP_DIR, p["id"] + ".html"), "w", encoding="utf-8").write(p.get("content", ""))
        manifest[p["id"]] = {"title": p.get("title", ""), "url": p.get("url", ""), "published": p.get("published", ""), "labels": p.get("labels", [])}
    json.dump(manifest, open(MANIFEST, "w", encoding="utf-8"), indent=1)
    done = []
    for p in targets:                                         # 2) revert, then confirm it is now a draft
        r = requests.post(API + "/posts/" + p["id"] + "/revert", headers=_hdr(creds), timeout=60)
        r.raise_for_status()
        st = status_of(p["id"], creds)
        print("  %s -> %s" % (p.get("title", "")[:90], st))
        if st == "DRAFT":
            done.append(p["id"])
    print("Reverted to draft: %d of %d. Backups in %s" % (len(done), len(targets), BACKUP_DIR))


def restore(creds):
    manifest = json.load(open(MANIFEST, encoding="utf-8"))
    for pid, m in manifest.items():
        params = {"publishDate": m["published"]} if m.get("published") else {}
        r = requests.post(API + "/posts/" + pid + "/publish", headers=_hdr(creds), params=params, timeout=60)
        r.raise_for_status()
        print("  re-published: %s | now %s" % (m["title"][:80], status_of(pid, creds)))


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action not in ("triage", "revert", "restore"):
        sys.exit(__doc__)
    creds = get_creds()
    {"triage": triage, "revert": revert, "restore": restore}[action](creds)
