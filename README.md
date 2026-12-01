# HappySpoon — Landing Site

Static marketing site + legal pages for happyspoonapp.com. No build step at
deploy time: `build.py` writes the finished site to `public/`, which is
committed and is the only directory Vercel serves (`outputDirectory`).

## Layout
- `public/` — generated output, the whole deployed site:
  `index.html`, `privacy.html`, `terms.html`, `404.html` (cleanUrls: /privacy,
  /terms), `fonts/` (self-hosted woff2, subsetted and content-hashed, served
  `immutable, max-age=1y` via vercel.json), `icon.png`, `og-image.png`,
  `robots.txt`, `sitemap.xml`, the IndexNow key file
- `_source/` — NOT deployed: the original design-canvas bundle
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

## Content pages
Everything except the landing and legal pages is Markdown in `content/`
(`content/switch/mealime.md` is served at `/switch/mealime`). `sitegen/` renders
them through `templates/page.html.j2` with the shared stylesheet in
`assets_src/css/site.css`; `build.py` calls it, so there is still one command.
The build fails on duplicate titles, thin pages, broken internal links, orphan
pages, em dashes, medical-claim words and characters outside the font charset.
A page's "Updated" date, `dateModified` and sitemap `lastmod` all come from the
last commit that touched its content file.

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
