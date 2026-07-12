# HappySpoon — Landing Site

Static marketing site + legal pages for happyspoonapp.com. No runtime JS, no
build step at deploy time — everything in this folder deploys as-is.

## Layout
- `index.html`, `privacy.html`, `terms.html` — the site (cleanUrls: /privacy, /terms)
- `fonts/` — self-hosted woff2 (immutable-cached via vercel.json)
- `icon.png`, `og-image.png`, `robots.txt`, `sitemap.xml`
- `_source/` — NOT deployed (.vercelignore): the original design-canvas bundle
  (`bundle.html`) and the legal page bodies
- `build.py` — regenerates index/privacy/terms/fonts from `_source/`

## Editing
- Landing content/design: edit in the design project, export a new bundle to
  `_source/bundle.html`, run `python3 build.py`.
- Legal text: edit `_source/privacy-body.html` / `_source/terms-body.html`,
  run `python3 build.py`.
- Store links: badges are `data-store-badge` spans ("Coming soon") — swap to
  real App Store / Google Play URLs at launch.

## Deploy
`vercel deploy --prod` from this folder (project: happyspoon-landing,
domain: happyspoonapp.com).
