# Trading blog draft bot

Every day at 09:00 PKT, GitHub Actions saves ONE draft to Blogger. It never publishes.

## 10-minute daily routine
1. Blogger > Posts > Drafts > open the new draft. **Use HTML view only**: Compose view can strip the TradingView widget scripts.
2. Click Preview. Check the chart and economic calendar load.
3. Replace the yellow **YOUR NOTE** box with 2-3 lines of your own view or experience.
4. Delete any invented price, stat or date. Check the internal links.
5. Copy the first line (`<!-- META: ... | SLUG: ... -->`): paste the META text into Search description and the SLUG into Permalink (custom). The API cannot set these. You can then delete that comment.
6. Edit AUTHOR_NAME / AUTHOR_BIO at the top of `main.py` once.
7. Publish.

## Options
- `topics_seed.txt`: one keyword per line (from Search Console). Unused lines are used first.
- Dry run: Actions > daily-drafts > Run workflow > tick `dry_run`. Prints the article in the log, inserts nothing.
- Secrets: BLOGGER_REFRESH_TOKEN, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, BLOG_ID, GEMINI_API_KEY; optional UNSPLASH_ACCESS_KEY or PEXELS_API_KEY for a header photo.
