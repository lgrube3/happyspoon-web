# HappySpoon — Landing Site

Static marketing site + legal pages for happyspoonapp.com. No runtime JS, no
build step at deploy time — everything in this folder deploys as-is.

## Layout
- `index.html`, `privacy.html`, `terms.html`, `404.html` — the site
  (cleanUrls: /privacy, /terms)
- `fonts/` — self-hosted woff2, subsetted and content-hashed by the build,
  served `immutable, max-age=1y` via vercel.json
- `icon.png`, `og-image.png`, `robots.txt`, `sitemap.xml`
- `_source/` — NOT deployed (.vercelignore): the original design-canvas bundle
  (`bundle.html`) and the legal page bodies
- `build.py` — regenerates every page and every font from `_source/`

## Building
```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # once
.venv/bin/python build.py
```
fontTools is only needed for font subsetting — plain `python3 build.py` still
produces a correct site, just with the full ~274 KB of Google Fonts latin
instead of ~125 KB. The build prints the difference and fails loudly on a
broken title, canonical, JSON-LD blob, dangling font, or missing landmark.

Font filenames are a hash of the subsetted bytes, so a rebuild that changes
nothing changes no URLs (`SOURCE_DATE_EPOCH` is pinned to keep fontTools
deterministic). Stale files are pruned automatically.

## Editing
- Landing content/design: edit in the design project, export a new bundle to
  `_source/bundle.html`, rebuild.
- Legal text: edit `_source/privacy-body.html` / `_source/terms-body.html`,
  rebuild.
- FAQ copy: `FAQS` in `build.py` — it renders as visible prose *and* as
  FAQPage JSON-LD from the same source, which the build asserts.

## SEO notes
- Every indexable page carries a self-referencing canonical; `404.html` is the
  only `noindex`.
- `www.` and `happyspoon-landing.vercel.app` 308 to the apex in vercel.json.
  Google reports these as "Page with redirect" and `.html`/trailing-slash
  variants as "Alternate page with proper canonical tag" — both are the
  intended outcome, not errors to fix.
- Preview deployments get Vercel's automatic `X-Robots-Tag: noindex`, so they
  are deliberately *not* caught by the redirect rule.

## Deploy
`vercel deploy --prod` from this folder (project: happyspoon-landing,
domain: happyspoonapp.com).
