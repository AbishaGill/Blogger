# Trading blog draft bot

Every day at 09:00 PKT, GitHub Actions saves ONE draft to Blogger. It never publishes.

## How it picks a topic
`clusters.json` defines 8 topic clusters (pillar keyword, seeds, target post count). Each run picks the cluster with the fewest posts vs target,
writes the missing pillar first, then supporting posts that link to the pillar. Real phrases come from Google autocomplete;
Gemini (as SEO strategist) proposes 5 candidates and code picks the best one that is not high difficulty, has low cannibalization risk,
has a 4+ word keyword and is under 60% word overlap with any existing title. `topics_seed.txt` (one keyword per line) is used first.

## Quality gate
Code checks title length, meta length, keyword in first 100 words, 5+ H2, 4 FAQ, 3-5 internal links, 1400-2200 words, banned phrases.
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

## Newsletter and monetization
- `newsletter-popup.html`: paste once into Blogger > Theme > Edit HTML, just before `</body>`. Edit the constants at its top (ENDPOINT, PRIVACY_URL, DELAY_SECONDS).
- `newsletter-inline.html`: template appended to every draft. Its endpoint and field names come from the constants at the top of `main.py` (keep them equal to the popup's). Until `NEWSLETTER_ENDPOINT` is set, the block is skipped and the popup stays off.
- Each draft carries the disclaimer, 1-2 `[AFFILIATE: ...]` placeholders and an affiliate disclosure line. Never invent links.
- `runs.csv` logs date, keyword, title and word count for each real run.
