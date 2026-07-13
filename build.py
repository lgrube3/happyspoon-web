#!/usr/bin/env python3
"""Build the static HappySpoon landing site from the design-canvas bundle.

Input:  _source/bundle.html (the .dc compiled artifact)
Output: index.html, privacy.html, terms.html, fonts/*.woff2 — plain static
        files, no runtime JS, full SEO head. Legal page bodies live in
        _source/privacy-body.html and _source/terms-body.html.
"""
import json, re, base64, gzip, os, html

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "_source", "bundle.html")
SITE = "https://happyspoonapp.com"
APP_STORE_URL = "https://apps.apple.com/us/app/happyspoon-easy-meal-planning/id6790193157"
APP_STORE_ID = "6790193157"
TODAY = "2026-07-12"

s = open(SRC).read()
def block(kind):
    return re.search(r'<script type="__bundler/' + kind + r'">\s*(.*?)\s*</script>', s, re.S).group(1)

manifest = json.loads(block("manifest"))
template = json.loads(block("template"))

# ── 1. fonts → fonts/<uuid8>.woff2 ──────────────────────────────────────────
os.makedirs(os.path.join(ROOT, "fonts"), exist_ok=True)
for uuid, entry in manifest.items():
    if entry["mime"] != "font/woff2":
        continue
    raw = base64.b64decode(entry["data"])
    if entry.get("compressed"):
        raw = gzip.decompress(raw)
    open(os.path.join(ROOT, "fonts", uuid[:8] + ".woff2"), "wb").write(raw)
    template = template.replace(uuid, "/fonts/" + uuid[:8] + ".woff2")

# ── 2. peel the design-canvas wrapper ────────────────────────────────────────
template = re.sub(r'<script src="[0-9a-f-]{36}"></script>\n?', "", template)
template = template.replace("<x-dc>\n", "").replace("</x-dc>\n", "").replace("<x-dc>", "").replace("</x-dc>", "")
template = re.sub(r'<script type="text/x-dc".*?</script>\n?', "", template, flags=re.S)
# helmet children belong in <head>
m = re.search(r"<helmet>\s*(.*?)\s*</helmet>", template, re.S)
helmet_inner = m.group(1)
template = template.replace(m.group(0), "")
# fonts are local now — no Google Fonts preconnects
helmet_inner = re.sub(r'<link rel="preconnect"[^>]*>\n?', "", helmet_inner)
template = template.replace("</head>", helmet_inner + "\n</head>")
template = template.replace("sc-camel-view-box", "viewBox")
template = template.replace("<html>", '<html lang="en">')

# ── mobile nav: class hooks + media rules (the only rigid row on the page —
# logo + two text links + CTA ≈ 590px, collides under ~680px) ──
template = template.replace('<a href="#how" style=', '<a href="#how" class="nav-link" style=')
template = template.replace('<a href="#rules" style=', '<a href="#rules" class="nav-link" style=')
template = template.replace(
    '<a href="#start" style="background:#0E3B31;',
    '<a href="#start" class="nav-cta" style="background:#0E3B31;',
)
template = template.replace(
    '<div style="display:flex; align-items:center; gap:28px;">',
    '<div class="nav-links" style="display:flex; align-items:center; gap:28px;">',
)
template = template.replace(
    "font-weight:800; font-size:21px; letter-spacing:-0.4px;\">HappySpoon</span>",
    "font-weight:800; font-size:21px; letter-spacing:-0.4px;\" class=\"nav-wordmark\">HappySpoon</span>",
)

# ── 3. resolve template data (mirrors the dc-script renderVals) ─────────────
raw_plan = [
    ("Breakfast", "Greek yogurt, berries & granola", "5 min", True),
    ("Lunch", "Chickpea & feta grain bowl", "15 min", True),
    ("Dinner", "Sheet-pan tofu & greens", "30 min", False),
    ("Snack", "Apple & almond butter", "2 min", False),
]
data = {
    "plan": [
        {
            "day": d, "meal": meal, "time": t,
            "check": "✓" if done else "",
            "ringBg": "#0E3B31" if done else "transparent",
            "ringBorder": "#0E3B31" if done else "rgba(22,53,44,.2)",
            "nameColor": "#9AA79E" if done else "#16352C",
        }
        for d, meal, t, done in raw_plan
    ],
    "ruleChips": [
        {"name": "High protein", "color": "#9FCB86"},
        {"name": "No pork", "color": "#E7C6AC"},
        {"name": "Quick weeknights", "color": "#A7CBD3"},
        {"name": "Dairy-free breakfasts", "color": "#DBE070"},
        {"name": "Anti-inflammatory", "color": "#BFB4DA"},
    ],
    "simpleStats": [
        {"num": "≤ 45", "label": "minutes per meal"},
        {"num": "~7", "label": "ingredients, typical"},
        {"num": "1", "label": "shopping trip a week"},
    ],
}
template = template.replace("{{ heroA }}", "Every meal,").replace("{{ heroB }}", "handled.")
template = template.replace("{{ tilt }}", "rotate(1.4deg)")

def expand_for(mt):
    lst, var, inner = mt.group(1), mt.group(2), mt.group(3)
    out = []
    for item in data[lst]:
        row = inner
        for k, v in item.items():
            row = row.replace("{{ %s.%s }}" % (var, k), str(v))
        out.append(row)
    return "".join(out)

template = re.sub(
    r'<sc-for list="\{\{ (\w+) \}\}" as="(\w+)"[^>]*>(.*?)</sc-for>',
    expand_for, template, flags=re.S,
)

# ── 4. the HappySpoon mark, statically (mirrors HappySpoonMark.dc.html) ─────
def make_mark(size, bg):
    bg_color = {"pine": "#0E3B31", "dark": "#082821", "lime": "#B9EA6E", "none": "transparent"}.get(bg, "#F4F0E6")
    bowl = "#0E3B31" if bg in ("cream", "lime", "none") else "#F4F0E6"
    radius = round(size * 0.225)
    scale = size / 200
    return (
        '<span aria-hidden="true" style="display:block; width:{s}px; height:{s}px; border-radius:{r}px; background:{bgc}; overflow:hidden; position:relative;">'
        '<span style="position:absolute; top:50%; left:50%; width:200px; height:200px; transform:translate(-50%,-50%) scale({sc});">'
        '<span style="position:absolute; top:52px; left:0; right:0; display:flex; gap:14px; justify-content:center;">'
        '<span style="width:24px; height:24px; border-radius:50%; background:#DBE070;"></span>'
        '<span style="width:30px; height:30px; border-radius:50%; background:#9FCB86; margin-top:-6px;"></span>'
        '<span style="width:24px; height:24px; border-radius:50%; background:#E7C6AC;"></span>'
        "</span>"
        '<span style="position:absolute; bottom:38px; left:50%; transform:translateX(-50%); width:132px; height:66px; background:{bowl}; border-radius:0 0 999px 999px;"></span>'
        "</span></span>"
    ).format(s=size, r=radius, bgc=bg_color, sc=scale, bowl=bowl)

template = re.sub(
    r'<dc-import name="HappySpoonMark" size="(\d+)" bg="(\w+)"[^>]*></dc-import>',
    lambda m: make_mark(int(m.group(1)), m.group(2)), template,
)

# ── 5. links: legal real, store CTAs honest "coming soon" ────────────────────
template = template.replace('<a href="#" style="color:#7A897F;">Privacy</a>', '<a href="/privacy" style="color:#7A897F;">Privacy</a>')
template = template.replace('<a href="#" style="color:#7A897F;">Terms</a>', '<a href="/terms" style="color:#7A897F;">Terms</a>')
template = template.replace('<a href="#" style="color:#7A897F;">Contact</a>', '<a href="mailto:hello@happyspoonapp.com" style="color:#7A897F;">Contact</a>')
# iOS is live — App Store badges and the lime CTA link to the store.
# Google Play is still pending: keep those badges as quiet non-links.
template = template.replace(
    '<a href="#" aria-label="Download on the App Store"',
    f'<a href="{APP_STORE_URL}" aria-label="Download on the App Store"',
)
template = re.sub(
    r'<a href="#" (aria-label="Get it on Google Play") style="([^"]*)"(.*?)</a>',
    r'<span \1 data-store-badge title="Coming soon" style="\2 opacity:.55; cursor:default;"\3</span>',
    template, flags=re.S,
)
template = template.replace(
    '<a href="#" style="background:#B9EA6E; color:#0E3B31; font-weight:700; font-size:17px; padding:17px 34px; border-radius:14px;">Plan your first week</a>',
    f'<a href="{APP_STORE_URL}" style="display:inline-block; background:#B9EA6E; color:#0E3B31; font-weight:700; font-size:17px; padding:17px 34px; border-radius:14px;">Plan your first week</a>',
)

# ── 6. SEO head ──────────────────────────────────────────────────────────────
TITLE = "HappySpoon — Every meal, handled. Weekly meal planning for your household"
DESC = ("HappySpoon plans your household's whole week of meals around your goals and rules — "
        "breakfast, lunch, and dinner, plus one consolidated shopping list. Set your rules once; "
        "cook all week without deciding.")
head = f"""<title>{TITLE}</title>
<meta name="description" content="{DESC}">
<link rel="canonical" href="{SITE}/">
<meta property="og:type" content="website">
<meta property="og:site_name" content="HappySpoon">
<meta property="og:title" content="{TITLE}">
<meta property="og:description" content="{DESC}">
<meta property="og:url" content="{SITE}/">
<meta property="og:image" content="{SITE}/og-image.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{TITLE}">
<meta name="twitter:description" content="{DESC}">
<meta name="twitter:image" content="{SITE}/og-image.png">
<link rel="icon" type="image/png" href="/icon.png">
<link rel="apple-touch-icon" href="/icon.png">
<meta name="theme-color" content="#0E3B31">
<meta name="apple-itunes-app" content="app-id={APP_STORE_ID}">
<style>
/* mobile nav: collapse text links on phones, compact the CTA on small phones */
@media (max-width: 680px) {{
  .nav-link {{ display: none; }}
}}
@media (max-width: 400px) {{
  .nav-wordmark {{ font-size: 18px !important; }}
  .nav-cta {{ padding: 10px 14px !important; font-size: 14px !important; }}
}}
</style>
<script type="application/ld+json">{{"@context":"https://schema.org","@graph":[{{"@type":"Organization","name":"HappySpoon","url":"{SITE}","logo":"{SITE}/icon.png","email":"hello@happyspoonapp.com"}},{{"@type":"SoftwareApplication","name":"HappySpoon","operatingSystem":"iOS, Android","applicationCategory":"LifestyleApplication","description":"{DESC}","installUrl":"{APP_STORE_URL}","offers":{{"@type":"Offer","price":"0","priceCurrency":"USD"}}}}]}}</script>"""
template = template.replace('<meta name="viewport" content="width=device-width, initial-scale=1">',
                            '<meta name="viewport" content="width=device-width, initial-scale=1">\n' + head)

open(os.path.join(ROOT, "index.html"), "w").write(template)

# ── 7. legal pages share the fonts + a quiet shell ───────────────────────────
font_css = re.search(r"<style>(/\* vietnamese \*/.*?)</style>", template, re.S).group(1)

def legal_page(slug, title, body):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — HappySpoon</title>
<meta name="description" content="{title} for HappySpoon, the weekly household meal planning app.">
<link rel="canonical" href="{SITE}/{slug}">
<meta name="robots" content="index,follow">
<link rel="icon" type="image/png" href="/icon.png">
<meta name="theme-color" content="#0E3B31">
<style>
/* mobile nav: collapse text links on phones, compact the CTA on small phones */
@media (max-width: 680px) {{
  .nav-link {{ display: none; }}
}}
@media (max-width: 400px) {{
  .nav-wordmark {{ font-size: 18px !important; }}
  .nav-cta {{ padding: 10px 14px !important; font-size: 14px !important; }}
}}
</style>
<style>{font_css}
body {{ margin:0; background:#F4F0E6; color:#16352C; font-family:'Plus Jakarta Sans',-apple-system,sans-serif; }}
.wrap {{ max-width:720px; margin:0 auto; padding:0 24px; }}
nav {{ border-bottom:1px solid rgba(22,53,44,.08); }}
nav .wrap {{ display:flex; align-items:center; gap:11px; height:68px; }}
nav a {{ display:flex; align-items:center; gap:11px; color:#16352C; text-decoration:none; font-family:'Bricolage Grotesque',sans-serif; font-weight:800; font-size:19px; }}
main {{ padding:56px 0 96px; }}
h1 {{ font-family:'Bricolage Grotesque',sans-serif; font-weight:800; font-size:clamp(34px,5vw,46px); letter-spacing:-1px; margin:0 0 8px; }}
.date {{ color:#7A897F; font-size:14px; margin-bottom:40px; }}
h2 {{ font-family:'Bricolage Grotesque',sans-serif; font-weight:700; font-size:22px; letter-spacing:-0.3px; margin:36px 0 10px; }}
p, li {{ font-size:16px; line-height:1.65; color:#3D4A43; }}
ul {{ padding-left:22px; }}
a {{ color:#1C7A66; }}
footer {{ border-top:1px solid rgba(22,53,44,.08); padding:28px 0 48px; }}
footer .wrap {{ display:flex; justify-content:space-between; flex-wrap:wrap; gap:12px; font-size:14px; color:#7A897F; }}
footer a {{ color:#7A897F; }}
</style>
</head>
<body>
<nav><div class="wrap"><a href="/">{make_mark(30, "pine")}<span>HappySpoon</span></a></div></nav>
<main class="wrap">
<h1>{title}</h1>
<div class="date">Effective {TODAY}</div>
{body}
</main>
<footer><div class="wrap"><span>© 2026 HappySpoon · taplove designs</span><span><a href="/privacy">Privacy</a> · <a href="/terms">Terms</a> · <a href="mailto:hello@happyspoonapp.com">Contact</a></span></div></footer>
</body>
</html>"""

privacy_body = open(os.path.join(ROOT, "_source", "privacy-body.html")).read()
terms_body = open(os.path.join(ROOT, "_source", "terms-body.html")).read()
open(os.path.join(ROOT, "privacy.html"), "w").write(legal_page("privacy", "Privacy Policy", privacy_body))
open(os.path.join(ROOT, "terms.html"), "w").write(legal_page("terms", "Terms of Service", terms_body))

# ── 8. robots + sitemap ──────────────────────────────────────────────────────
open(os.path.join(ROOT, "robots.txt"), "w").write(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n")
urls = "".join(
    f"<url><loc>{SITE}{p}</loc><lastmod>{TODAY}</lastmod></url>" for p in ["/", "/privacy", "/terms"]
)
open(os.path.join(ROOT, "sitemap.xml"), "w").write(
    f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n'
)

# ── 9. verify ────────────────────────────────────────────────────────────────
out = open(os.path.join(ROOT, "index.html")).read()
problems = []
for pat in [r"\{\{", r"<sc-for", r"<dc-import", r"__bundler", r'href="#"', r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"]:
    if re.search(pat, out):
        problems.append(pat)
print("index.html:", len(out) // 1024, "KB", "| problems:", problems or "none")
print("fonts:", len(os.listdir(os.path.join(ROOT, "fonts"))), "files")
