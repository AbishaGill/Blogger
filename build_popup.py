"""Builds the popup snippets from newsletter-popup.html (template) and NEWSLETTER_ENDPOINT in main.py. The URL lives in main.py only.

    python build_popup.py

Writes two git-ignored files:
  newsletter-popup.ready.html   for Blogger > Theme > Edit HTML (the theme is XML): the script is wrapped in //<![CDATA[ ... //]]>
  newsletter-popup.gadget.html  for a Layout > Add a Gadget > HTML/JavaScript gadget: plain script, no CDATA
It then proves the theme version is well-formed XML by parsing it inside a dummy wrapper with xml.etree, and prints PASS or FAIL.
"""
import os
import re
import sys
import xml.etree.ElementTree as ET

here = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(here, "main.py"), encoding="utf-8").read()
m = re.search(r'^NEWSLETTER_ENDPOINT\s*=\s*"([^"]+)"', src, re.M)
if not m or not m.group(1).startswith("https://script.google.com/macros/s/") or not m.group(1).endswith("/exec"):
    sys.exit("FAIL: NEWSLETTER_ENDPOINT in main.py is not an Apps Script /exec URL.")
endpoint = m.group(1)

tpl = open(os.path.join(here, "newsletter-popup.html"), encoding="utf-8", newline="").read().replace("\r\n", "\n")
js = tpl[tpl.index("<script>") + len("<script>"):tpl.rindex("</script>")].strip("\n")
js = js.replace("{{ENDPOINT}}", endpoint)
if "]]>" in js or "{{" in js:
    sys.exit("FAIL: the script contains ']]>' or an unfilled placeholder.")

theme = "<script>\n//<![CDATA[\n" + js + "\n//]]>\n</script>\n"      # Theme > Edit HTML (XML)
gadget = "<script>\n" + js + "\n</script>\n"                           # HTML/JavaScript gadget
open(os.path.join(here, "newsletter-popup.ready.html"), "w", encoding="utf-8", newline="\n").write(theme)
open(os.path.join(here, "newsletter-popup.gadget.html"), "w", encoding="utf-8", newline="\n").write(gadget)


def check():
    """Parse the theme snippet inside a dummy Blogger-like XML wrapper; the script text must come back unchanged."""
    wrapper = ('<?xml version="1.0" encoding="UTF-8"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:b="http://www.google.com/2005/gml/b" '
               'xmlns:data="http://www.google.com/2005/gml/data" xmlns:expr="http://www.google.com/2005/gml/expr"><body>%s</body></html>')
    root = ET.fromstring((wrapper % theme).encode("utf-8"))
    scripts = [e for e in root.iter() if e.tag.endswith("script")]
    assert len(scripts) == 1, "expected exactly one script element"
    got = scripts[0].text or ""
    assert js in got, "script text changed by XML parsing"
    assert endpoint in got and "POPUP_ENABLED = true" in got
    # the same JS must contain no stray CDATA terminator and no unescaped entity trouble outside CDATA
    assert theme.count("<![CDATA[") == 1 and theme.count("]]>") == 1


try:
    check()
    print("PASS: newsletter-popup.ready.html is well-formed XML (theme version, CDATA); newsletter-popup.gadget.html written (gadget version, no CDATA).")
except Exception as e:                                  # report only pass or fail, never the endpoint
    print("FAIL: " + str(e).replace(endpoint, "<endpoint>")[:200])
    sys.exit(1)
