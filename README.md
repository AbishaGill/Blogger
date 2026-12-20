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

## Article templates and voice
Each post uses one template: comparison/best-of, how-to, explainer, weekly preview or pillar guide.
- Comparison: a criteria table, pros, cons and "who should not choose it" per option, and a verdict. No prices or plan limits (the reader is told to check the official site); every feature claim is listed under CLAIMS TO VERIFY in the top comment.
- How-to and explainer: a worked example labelled "Hypothetical example:".
- Every post: intro (keyword once), a 2-3 sentence **Quick answer** paragraph (no "Key takeaways" heading), natural headings (exact keyword in at most 2), FAQ with 4 questions.
- The writer never claims first-person testing or experience. Your own view goes in the single `[Add your own view here ...]` line; the top comment has 3 questions to answer.
- A second pass as a strict senior editor rewrites weak paragraphs and cuts padding; it is kept only if every check still passes.
- Exactly one risk disclaimer at the end (added by code). One affiliate disclosure near the top, only when `[AFFILIATE: ...]` placeholders exist; each placeholder sits on its own line.
- Labels: the cluster name plus up to 3 topical labels. Tickers, symbols and exchange names are filtered out.

## Widgets only when they help
The model proposes a widget plan; code validates it.
- **Chart**: only for posts about a specific market (a forex pair, gold, silver, oil, bitcoin, ethereum, S&P 500, Nasdaq, Dow) and for the Monday preview. The symbol must be in `symbols.json`.
- **Calendar**: only for news, central banks, economic events, session timing and the Monday preview. It shows **high importance** events for the currencies in the post only (preview: USD, EUR, GBP, JPY). If no currency can be identified, the calendar is dropped.
- Tools, platform, comparison, psychology and generic how-to posts get neither.
- `symbols.json` is the verified list. Re-check it with `python verify_symbols.py` (needs `pip install playwright`); it renders each symbol in Chromium and keeps only those without "This symbol isn't available here". `TVC:DXY`, `SP:SPX`, `NASDAQ:NDX` and `TVC:DJI` fail and are excluded.
- The top comment shows the plan under WIDGETS.

## Images (drawn in code, no stock photos)
`visuals.py` (matplotlib + numpy) draws everything from synthetic candles. Nothing is real market data and every diagram says so.
- **Featured image** (1200x630): branded card with the post title, cluster and blog name. Every post gets one, placed under the Quick answer.
- **21 diagrams**: head and shoulders (and inverse), double top and bottom, ascending/descending/symmetrical triangle, bull and bear flag, rising and falling wedge, cup and handle, support and resistance, trend channel, breakout and retest, candlestick anatomy, doji, hammer, engulfing, risk-reward box, position size diagram. Colours: blue and orange (colour-blind safe) on white.
- The model returns a visual plan in the same JSON as the article (no extra Gemini call) and puts `<!--VISUAL:type-->` markers in the text. Code validates the types, keeps at most 4 diagrams, and a post that explains chart patterns must have one diagram per pattern (so it explains at most 4).
- Tools, platform and comparison posts get only the featured image plus invisible `<!-- SCREENSHOT HERE: ... -->` comments. The top comment lists them under SCREENSHOTS TO ADD; take those screenshots yourself.
- HTML: `figure` + `figcaption` (diagrams), descriptive alt text, `width`/`height` (no layout shift), `loading="lazy"` below the featured image, descriptive file names (for example `head-and-shoulders-pattern-example.webp`), each file well under 150 KB.
- Pattern posts follow a fixed structure: 3 rules to spot it, what confirms or invalidates it, where it fails, a "Hypothetical example:", a common mistakes section and a "Next read:" link.
- No section runs past about 300 words without a table, list or image.

## Image hosting (public repo + jsDelivr)
The Blogger API cannot upload images, so the bot commits them to `assets/` in this repo and serves them from
`https://cdn.jsdelivr.net/gh/USER/REPO@COMMIT_SHA/assets/file.webp` (pinned to the commit, so caching never serves an old file).
This works only while the repo is **public**. Do not put secrets, tokens or private notes in this repo; secrets live in GitHub Secrets.
Every image URL is checked (HTTP 200) before the post is inserted. If hosting fails, the draft is still saved without images and a WARNING is logged; the run is never blocked.
`backups/` is git-ignored so draft text never becomes public.

## Add images to an existing draft (no login needed)
Run it from GitHub: **Actions > draft-tools > Run workflow**. It uses the bot's saved permission, so the blog owner never has to sign in or verify on a phone.
Fill in the exact draft title and choose an action: `plan` (show only), `apply` (back up the draft, host the images, insert them, confirm it is still a draft),
`restore` (put the backup back), `image-test` / `delete-image-test` (a tiny draft titled "Image test").
Only images are inserted; the text is verified byte-for-byte unchanged. On GitHub the backup is a private Blogger draft titled "BACKUP before images: ..." (delete it when you are happy).
The same code runs locally with `python add_visuals.py "Exact draft title" --apply` (needs a browser login as the blog owner); there `backups/` is git-ignored so draft text never becomes public.
In code: `add_visuals_to_existing_draft(title)`.

## Quality gate
Code checks title length and naturalness, meta length, keyword in the intro, headings, Quick answer, 5-7 H2, intro under 80 words, 4 FAQ, 3-5 internal links (cluster pillar required, no vague anchors like "click here"), 1400-2200 words (1000-1800 for the weekly preview), 1-2 affiliate placeholders on their own lines, banned phrases (including filler such as "delve", "landscape", "unlock", "ultimate guide"; "leverage" is only banned as a verb), first-person experience claims, and template rules (comparison table, verdict, no prices). "Best/top broker" wording is allowed only with the affiliate disclosure line, which code adds and flags in the top comment.
Every link is checked (HTTP 200, external only from an authority allowlist). A second Gemini pass scores the draft; up to 2 rewrites.
Below 80 or any failed check: the draft is still saved with the label `needs-review`.
The run stops with a clear message if `AUTHOR_NAME` in `main.py` is still "Your Name".

## 10-minute daily routine
1. Blogger > Posts > Drafts > open the draft. **Edit in HTML view only** (pencil icon, top-left of the toolbar). Compose view can strip the TradingView scripts.
2. Read the first HTML comment: META, SLUG, WIDGETS, SEO SCORE, failed checks, NUMBERS TO CHECK, CLAIMS TO VERIFY and YOUR NOTE (3 questions).
3. Click Preview: check the chart and economic calendar load (if the post has them).
3b. Replace each `[AFFILIATE: product type]` line with your real affiliate link, or delete it. If none stay, delete the affiliate disclosure line near the top. Never publish a leftover placeholder.
4. Replace the bold line `[Add your own view here ...]` with 2-3 lines answering the questions in the comment. Only write what is true.
5. Verify or delete every number in NUMBERS TO CHECK, and check each item in CLAIMS TO VERIFY on the official site. Check the links.
6. Post settings: paste META into Search description, SLUG into Permalink (custom). Delete the comment.
7. If labelled `needs-review`, read it more carefully, then remove that label.
8. Publish.
Set AUTHOR_NAME (real name) and AUTHOR_BIO (one true sentence) at the top of `main.py` once.

## Options
- Dry run: Actions > daily-drafts > Run workflow > tick `dry_run`. Prints the article, inserts nothing.
- Search Console (optional): set repo variable `USE_GSC=true`. Needs a refresh token that also has the
  `webmasters.readonly` scope; otherwise it is skipped silently. It prioritizes queries at positions 8-30 and writes `REFRESH.md`.
- Secrets: BLOGGER_REFRESH_TOKEN, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, BLOG_ID, GEMINI_API_KEY.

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
- `symbols.json`: verified TradingView symbols (see above).
- Widgets: TradingView boxes have fixed heights and load only when scrolled near, so they cause no layout shift (measured CLS under 0.001).
