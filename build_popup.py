"""Fills the Apps Script URL from NEWSLETTER_ENDPOINT in main.py into newsletter-popup.html and writes newsletter-popup.ready.html
(git-ignored). Paste the .ready file once into Blogger > Theme > Edit HTML, just before </body>. The URL lives in main.py only.

    python build_popup.py
"""
import os
import re
import sys

here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, "main.py"), encoding="utf-8").read()
m = re.search(r'^NEWSLETTER_ENDPOINT\s*=\s*"([^"]+)"', src, re.M)
if not m or not m.group(1).startswith("https://script.google.com/macros/s/") or not m.group(1).endswith("/exec"):
    sys.exit("NEWSLETTER_ENDPOINT in main.py is not an Apps Script /exec URL.")
tpl = open(os.path.join(here, "newsletter-popup.html"), encoding="utf-8").read()
out = tpl.replace("{{ENDPOINT}}", m.group(1))
open(os.path.join(here, "newsletter-popup.ready.html"), "w", encoding="utf-8").write(out)
print("Wrote newsletter-popup.ready.html (%d bytes). Paste it once into Theme > Edit HTML, just before </body>." % len(out.encode("utf-8")))
