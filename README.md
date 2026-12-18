# Trading blog draft bot

Every day at 09:00 PKT, GitHub Actions saves ONE draft to Blogger. It never publishes.

## How it picks a topic
- `clusters.json` defines 8 clusters. Each run picks the cluster with the fewest posts vs its target (pillar first, then supporting posts that link to the pillar).
- Weekly content mix (about 60% evergreen how-to, 20% comparison/tool posts, 20% timely): Monday is always a **weekly forex market preview**
  (qualitative only, no price targets, uses the chart and calendar); other days balance evergreen and comparison using the last 10 rows of `runs.csv`.
- Real phrases come from Google autocomplete. Gemini (as SEO strategist) returns 5 candidates with sub-scores; **code** computes
  `topic_score = 30 winnability + 20 intent + 25 monetization + 15 cluster gap + 10 freshness (+5 if a Search Console query matches)`.
  Weights are constants at the top of `main.py`. Candidates with high difficulty, non-low cannibalization risk, under 4 words or 60%+ title overlap are dropped.
- `topics_seed.txt` (one keyword per line) is used first when it has unused lines.
- **Similarity guard** (standard library cosine similarity on word counts): the finished draft is compared to the text of every live post.
  At 0.60 or above it is rejected and another topic is tried; after 3 rejections nothing is saved that day.

## Quality gate
Code checks title length, meta length, keyword in first 100 words, 5-7 H2, intro under 80 words, 4 FAQ, 3-5 internal links (cluster pillar required, no vague anchors like "click here"), 1400-2200 words (1000-1800 for the weekly preview), 1-2 affiliate placeholders, banned phrases. "Best/top broker" wording is allowed only with the affiliate disclosure line, which code adds and flags in the top comment.
Every link is checked (HTTP 200, external only from an authority allowlist). A second Gemini pass scores the draft; up to 2 rewrites.
Below 80 or any failed check: the draft is still saved with the label `needs-review`.

## 10-minute daily routine
1. Blogger > Posts > Drafts > open the draft. **Edit in HTML view only** (pencil icon, top-left of the toolbar). Compose view can strip the TradingView scripts.
2. Read the first HTML comment: META, SLUG, SEO SCORE, failed checks and NUMBERS TO CHECK.
3. Click Preview: check the chart and economic calendar load.
3b. Replace each `[AFFILIATE: product type]` with your real affiliate link, or delete that sentence. Never publish a leftover placeholder.
4. Replace the bold line `[Add your own view here ...]` with 2-3 lines of your own view or experience.
5. Verify or delete every number in NUMBERS TO CHECK (prices, percentages, years, dates). Check the links.
6. Post settings: paste META into Search description, SLUG into Permalink (custom). Delete the comment.
7. If labelled `needs-review`, read it more carefully, then remove that label.
8. Publish.
Set AUTHOR_NAME and AUTHOR_BIO at the top of `main.py` once.

## Options
- Dry run: Actions > daily-drafts > Run workflow > tick `dry_run`. Prints the article, inserts nothing.
- Search Console (optional): set repo variable `USE_GSC=true`. Needs a refresh token that also has the
  `webmasters.readonly` scope; otherwise it is skipped silently. It prioritizes queries at positions 8-30 and writes `REFRESH.md`.
- Secrets: BLOGGER_REFRESH_TOKEN, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, BLOG_ID, GEMINI_API_KEY; optional UNSPLASH_ACCESS_KEY or PEXELS_API_KEY.

## Email capture (collect only, no sending)
Emails go into a Google Sheet through a free Apps Script web app. Nothing is sent to subscribers.
1. Create a Google Sheet (any name). Extensions > Apps Script. Paste `apps-script-collector.gs`, save.
2. Deploy > New deployment > type Web app > Execute as **Me**, Who has access **Anyone** > Deploy, authorize. Copy the `/exec` URL.
3. Paste that URL over `PASTE_APPS_SCRIPT_URL_HERE` in `main.py` (`NEWSLETTER_ENDPOINT`) and in `newsletter-popup.html` (`ENDPOINT`). Commit and push `main.py`.
   Until it is replaced, the inline form is not added to posts and the popup stays off.
4. Blogger > Pages > New page, HTML view, paste `checklist-page.html`, permalink `/p/trading-checklist.html`, publish.
5. Privacy Policy page (`/p/privacy-policy.html`) must say that email addresses submitted through the blog forms are stored in a Google Sheet
   and used for occasional emails, how to ask for deletion, and mention cookies/AdSense.
6. The sheet `Subscribers` (timestamp, email, source_url) is created automatically. Only those 3 fields are stored, no IP.
7. Popup: off by default (`POPUP_ENABLED = false` at the top of `newsletter-popup.html`). The inline block under each article is always on.
   To use the popup later: set it to `true` and paste the file once into Theme > Edit HTML before `</body>`.
8. The form shows the checklist link right away. "Success" means the request was sent, not confirmed (the browser cannot read the Apps Script reply).
   After editing the script, deploy a **new version** of the web app or the old code keeps running.

## Files the bot writes
- `runs.csv`: date, content_type, cluster, primary_keyword, title, word_count, seo_score, affiliate_slots, topic_score, score_breakdown, max_similarity.
- `LINKS-TO-ADD.md`: for each new draft, older posts that should link to it. Add those links by hand; published posts are never edited automatically.
- `REFRESH.md` (Mondays, only with `USE_GSC=true` and the Search Console scope): pages at positions 8-30 and pages with high impressions but low CTR, with suggested title and meta.
- `revenue.csv`: empty template (date, url, clicks, impressions, adsense_earnings). Fill it in by hand each week.
- Widgets: TradingView boxes have fixed heights and load only when scrolled near, so they cause no layout shift (measured CLS under 0.001).
