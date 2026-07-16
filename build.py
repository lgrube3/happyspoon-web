#!/usr/bin/env python3
"""Build the static HappySpoon landing site from the design-canvas bundle.

Input:  _source/bundle.html (the .dc compiled artifact)
Output: index.html, privacy.html, terms.html, fonts/*.woff2 — plain static
        files, no runtime JS, full SEO head. Legal page bodies live in
        _source/privacy-body.html and _source/terms-body.html.
"""
import json, re, base64, gzip, os, html, subprocess, datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "_source", "bundle.html")
SITE = "https://happyspoonapp.com"
# country-code-free URL: Apple 301s each visitor to their own storefront
APP_STORE_URL = "https://apps.apple.com/app/happyspoon-easy-meal-planning/id6790193157"
APP_STORE_ID = "6790193157"
PLAY_STORE_URL = "https://play.google.com/store/apps/details?id=com.taplovedesigns.happyspoon"
EFFECTIVE = "2026-07-12"  # legal pages' effective date — frozen, never bump on rebuild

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
        {"num": "1", "label": "grocery trip a week"},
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

# ── 5. links: legal + store CTAs (both stores live) ─────────────────────────
template = template.replace('<a href="#" style="color:#7A897F;">Privacy</a>', '<a href="/privacy" style="color:#7A897F;">Privacy</a>')
template = template.replace('<a href="#" style="color:#7A897F;">Terms</a>', '<a href="/terms" style="color:#7A897F;">Terms</a>')
template = template.replace('<a href="#" style="color:#7A897F;">Contact</a>', '<a href="mailto:hello@happyspoonapp.com" style="color:#7A897F;">Contact</a>')
# Both stores are live — every badge and the lime CTA link out.
template = template.replace(
    '<a href="#" aria-label="Download on the App Store"',
    f'<a href="{APP_STORE_URL}" aria-label="Download on the App Store"',
)
template = template.replace(
    '<a href="#" aria-label="Get it on Google Play"',
    f'<a href="{PLAY_STORE_URL}" aria-label="Get it on Google Play"',
)

# ── 5b. closing CTA: both stores, not just Apple ─────────────────────────────
# The nav CTA funnels everyone to #start; a single App Store button there
# dead-ends Android visitors. Cream badges read on the pine section.
def store_badges(bg, fg, sub):
    style = f"display:flex; align-items:center; gap:11px; background:{bg}; color:{fg}; padding:12px 20px; border-radius:14px;"
    return (
        f'<a href="{APP_STORE_URL}" aria-label="Download on the App Store" style="{style}">'
        f'<svg width="24" height="24" viewBox="0 0 24 24" fill="{fg}"><path d="M16.5 12.6c0-2 1.6-3 1.7-3-.9-1.4-2.4-1.5-2.9-1.6-1.2-.1-2.4.7-3 .7s-1.6-.7-2.6-.7c-1.3 0-2.6.8-3.3 2-1.4 2.4-.4 6 1 8 .7 1 1.4 2 2.4 2 1 0 1.3-.6 2.5-.6s1.5.6 2.5.6 1.7-1 2.3-2c.7-1.1 1-2.2 1-2.3-.1 0-2.1-.8-2.1-3.1zM14.6 5.9c.5-.7.9-1.6.8-2.6-.8 0-1.8.5-2.4 1.2-.5.6-1 1.5-.8 2.4.9.1 1.8-.4 2.4-1z"></path></svg>'
        f'<span style="display:flex; flex-direction:column; line-height:1; text-align:left;"><span style="font-size:10px; letter-spacing:.5px; color:{sub};">Download on the</span>'
        f'<span style="font-family:\'Bricolage Grotesque\',sans-serif; font-weight:800; font-size:17px; margin-top:2px;">App Store</span></span></a>'
        f'<a href="{PLAY_STORE_URL}" aria-label="Get it on Google Play" style="{style}">'
        f'<svg width="22" height="22" viewBox="0 0 24 24"><path d="M3.5 2.3c-.3.2-.5.6-.5 1.1v17.2c0 .5.2.9.5 1.1l9.3-9.7L3.5 2.3z" fill="#9FCB86"></path><path d="M16.5 8.4l-3.7-2.1L4 2.1C3.8 2 3.6 2 3.5 2.3l9.3 9.7 3.7-3.6z" fill="#B9EA6E"></path><path d="M16.5 15.6l-3.7-3.6L3.5 21.7c.1.3.3.3.5.2l8.8-4.2 3.7-2.1z" fill="#E7C6AC"></path><path d="M20.5 10.9l-4-2.5-3.7 3.6 3.7 3.6 4-2.5c.7-.4.7-1.8 0-2.2z" fill="#DBE070"></path></svg>'
        f'<span style="display:flex; flex-direction:column; line-height:1; text-align:left;"><span style="font-size:10px; letter-spacing:.5px; color:{sub};">Get it on</span>'
        f'<span style="font-family:\'Bricolage Grotesque\',sans-serif; font-weight:800; font-size:17px; margin-top:2px;">Google Play</span></span></a>'
    )

template = template.replace(
    '<a href="#" style="background:#B9EA6E; color:#0E3B31; font-weight:700; font-size:17px; padding:17px 34px; border-radius:14px;">Plan your first week</a>',
    '<div style="display:flex; justify-content:center; gap:12px; flex-wrap:wrap;">'
    + store_badges("#F4F0E6", "#0E3B31", "#7A897F")
    + "</div>",
)

# ── 5c. SEO copy: name the category in prose ─────────────────────────────────
# The page never said "meal plan", "family", or "grocery" in visible text —
# invisible for the queries it should rank for. One natural mention each.
template = template.replace(
    "One weekly plan, built around your household's goals. Breakfast, lunch, dinner, and the shopping list. Done.",
    "One weekly meal plan, built around your family's goals. Breakfast, lunch, dinner, and the grocery list. Done.",
)
template = template.replace(">Simple by design.</h2>", ">Meal planning, simple by design.</h2>")
template = template.replace(">Made for the household.</h2>", ">A meal planner made for the whole family.</h2>")

# ── 5d. FAQ: crawlable prose answering real pre-install questions ────────────
# The page had ~280 words of visible text — too thin for any non-brand query.
FAQS = [
    ("How does HappySpoon plan my week?",
     "Tell it your household's goals and rules — high protein, no pork, quick weeknights, "
     "whatever matters at your table. HappySpoon builds the whole week in seconds: breakfast, "
     "lunch, and dinner for every day, and any meal swaps out with a tap."),
    ("Does HappySpoon make a grocery list?",
     "Yes. Every weekly meal plan folds into one consolidated grocery list, with amounts summed "
     "across recipes and sized the way you actually shop. Check items off in the store — it "
     "syncs live for everyone in your household."),
    ("Can my family share one meal plan?",
     "That's the point. Invite your household with a code and everyone sees the same week — "
     "anyone can swap a meal, mark a night out, or tick off groceries, and it updates on every "
     "phone in real time."),
    ("Is HappySpoon free?",
     "HappySpoon is free to download on the App Store and Google Play. Planning your weeks by "
     "hand is free forever, and AI planning is free to try — HappySpoon+ unlocks ongoing "
     "AI-planned weeks."),
    ("What makes HappySpoon different from other meal planning apps?",
     "Most meal planning apps hand you recipes and leave the deciding to you. HappySpoon "
     "decides — one plan for the whole week that already fits your rules, your goals, and your "
     "grocery run. You just cook."),
]
faq_cards = "".join(
    '<div style="flex:1 1 340px; min-width:280px; background:#fff; border-radius:20px; padding:28px;">'
    f'<h3 style="font-family:\'Bricolage Grotesque\',sans-serif; font-weight:700; font-size:20px; letter-spacing:-0.3px; margin:0;">{q}</h3>'
    f'<p style="font-size:16px; line-height:1.6; color:#5B6B62; margin:12px 0 0;">{a}</p>'
    "</div>"
    for q, a in FAQS
)
faq_section = (
    '<section id="faq" class="sec" style="padding-top:0; padding-bottom:112px;">'
    '<div class="wrap">'
    '<div style="font-weight:600; font-size:13px; letter-spacing:2px; text-transform:uppercase; color:#1C7A66; margin-bottom:18px;">Questions</div>'
    '<h2 style="font-family:\'Bricolage Grotesque\',sans-serif; font-weight:800; font-size:clamp(32px,4.2vw,48px); line-height:1.05; letter-spacing:-1px; margin:0;">Fair questions, quick answers.</h2>'
    '<p style="font-size:18px; line-height:1.6; color:#5B6B62; max-width:560px; margin:22px 0 0;">The short version: HappySpoon is a family meal planner and grocery list app for iPhone, iPad, and Android.</p>'
    f'<div style="display:flex; gap:20px; flex-wrap:wrap; margin-top:40px;">{faq_cards}</div>'
    "</div></section>\n\n  "
)
template = template.replace(
    "<!-- ============ CLOSING CTA (pine) ============ -->",
    faq_section + "<!-- ============ CLOSING CTA (pine) ============ -->",
)

# ── 6. SEO head ──────────────────────────────────────────────────────────────
# <=60 chars so Google shows it untruncated and doesn't rewrite it;
# the longer tagline variant stays on the social cards, which allow ~70.
TITLE = "HappySpoon — Weekly Meal Planner App for Families"
OG_TITLE = "HappySpoon — Every meal, handled. Weekly meal planning for your household"
# <=155 chars: Google's snippet budget — the value prop must land before the cut
DESC = ("HappySpoon plans your household's whole week of meals — breakfast, lunch, and dinner "
        "around your goals and rules — with one consolidated grocery list.")
assert len(TITLE) <= 60, f"TITLE is {len(TITLE)} chars (SERP truncates ~60)"
assert len(DESC) <= 155, f"DESC is {len(DESC)} chars (SERP truncates ~155)"

OG_IMAGE = f"{SITE}/og-image.png?v=2"  # bump ?v= when the image changes: scrapers cache by URL

LD = json.dumps({
    "@context": "https://schema.org",
    "@graph": [
        {"@type": "Organization", "@id": f"{SITE}/#org", "name": "HappySpoon",
         "url": SITE, "logo": f"{SITE}/icon.png", "email": "hello@happyspoonapp.com",
         "sameAs": [APP_STORE_URL, PLAY_STORE_URL]},
        # WebSite node = Google's preferred signal for the site name shown in SERPs
        {"@type": "WebSite", "@id": f"{SITE}/#website", "url": f"{SITE}/",
         "name": "HappySpoon", "alternateName": "HappySpoon App",
         "publisher": {"@id": f"{SITE}/#org"}},
        {"@type": "SoftwareApplication", "name": "HappySpoon", "url": f"{SITE}/",
         "operatingSystem": "iOS, Android", "applicationCategory": "LifestyleApplication",
         "description": DESC,
         "installUrl": [APP_STORE_URL, PLAY_STORE_URL],
         "sameAs": [APP_STORE_URL, PLAY_STORE_URL],
         "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}},
    ],
}, separators=(",", ":"))

head = f"""<title>{TITLE}</title>
<meta name="description" content="{DESC}">
<link rel="canonical" href="{SITE}/">
<meta property="og:type" content="website">
<meta property="og:site_name" content="HappySpoon">
<meta property="og:locale" content="en_US">
<meta property="og:title" content="{OG_TITLE}">
<meta property="og:description" content="{DESC}">
<meta property="og:url" content="{SITE}/">
<meta property="og:image" content="{OG_IMAGE}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="HappySpoon — Every meal, handled.">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{OG_TITLE}">
<meta name="twitter:description" content="{DESC}">
<meta name="twitter:image" content="{OG_IMAGE}">
<meta name="twitter:image:alt" content="HappySpoon — Every meal, handled.">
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
<script type="application/ld+json">{LD}</script>"""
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
<div class="date">Effective {EFFECTIVE}</div>
{body}
</main>
<footer><div class="wrap"><span>© 2026 HappySpoon · taplove designs</span><span><a href="/privacy">Privacy</a> · <a href="/terms">Terms</a> · <a href="mailto:hello@happyspoonapp.com">Contact</a></span></div></footer>
</body>
</html>"""

privacy_body = open(os.path.join(ROOT, "_source", "privacy-body.html")).read()
terms_body = open(os.path.join(ROOT, "_source", "terms-body.html")).read()
open(os.path.join(ROOT, "privacy.html"), "w").write(legal_page("privacy", "Privacy Policy", privacy_body))
open(os.path.join(ROOT, "terms.html"), "w").write(legal_page("terms", "Terms of Service", terms_body))

# ── 7b. 404 — Vercel serves a top-level 404.html for unmatched routes with the
# 404 status intact. noindex, no canonical; all URLs root-absolute since it
# renders at arbitrary nested paths.
open(os.path.join(ROOT, "404.html"), "w").write(f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page not found — HappySpoon</title>
<meta name="robots" content="noindex">
<link rel="icon" type="image/png" href="/icon.png">
<meta name="theme-color" content="#0E3B31">
<style>{font_css}
body {{ margin:0; background:#F4F0E6; color:#16352C; font-family:'Plus Jakarta Sans',-apple-system,sans-serif; }}
.wrap {{ max-width:720px; margin:0 auto; padding:0 24px; }}
nav {{ border-bottom:1px solid rgba(22,53,44,.08); }}
nav .wrap {{ display:flex; align-items:center; gap:11px; height:68px; }}
nav a {{ display:flex; align-items:center; gap:11px; color:#16352C; text-decoration:none; font-family:'Bricolage Grotesque',sans-serif; font-weight:800; font-size:19px; }}
main {{ padding:96px 0 128px; text-align:center; }}
h1 {{ font-family:'Bricolage Grotesque',sans-serif; font-weight:800; font-size:clamp(38px,6vw,56px); letter-spacing:-1.5px; margin:0 0 12px; }}
p {{ font-size:17px; line-height:1.6; color:#5B6B62; margin:0 0 32px; }}
.home {{ display:inline-block; background:#0E3B31; color:#F4F0E6; font-weight:700; font-size:16px; padding:14px 28px; border-radius:14px; text-decoration:none; }}
.stores {{ margin-top:28px; font-size:15px; }}
.stores a {{ color:#1C7A66; }}
</style>
</head>
<body>
<nav><div class="wrap"><a href="/">{make_mark(30, "pine")}<span>HappySpoon</span></a></div></nav>
<main class="wrap">
<h1>That page isn't on the menu.</h1>
<p>The link may be old or mistyped — but the week still needs planning.</p>
<a class="home" href="/">Back to HappySpoon</a>
<div class="stores">Or get the app on the <a href="{APP_STORE_URL}">App Store</a> and <a href="{PLAY_STORE_URL}">Google Play</a>.</div>
</main>
</body>
</html>""")

# ── 8. robots + sitemap ──────────────────────────────────────────────────────
open(os.path.join(ROOT, "robots.txt"), "w").write(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n")

def lastmod(generated_file):
    """Truthful <lastmod>: the generated page's last-commit date, or today when
    this build actually changed it (it gets committed with the build). Google
    ignores lastmod site-wide once it catches it lying, so when git can't
    answer, omit the tag rather than guess."""
    try:
        dirty = subprocess.run(["git", "status", "--porcelain", "--", generated_file],
                               cwd=ROOT, capture_output=True, text=True).stdout.strip()
        if dirty:
            return datetime.date.today().isoformat()
        out = subprocess.run(["git", "log", "-1", "--format=%cs", "--", generated_file],
                             cwd=ROOT, capture_output=True, text=True).stdout.strip()
        return out or None
    except OSError:
        return None

urls = ""
for p, f in {"/": "index.html", "/privacy": "privacy.html", "/terms": "terms.html"}.items():
    lm = lastmod(f)
    urls += f"<url><loc>{SITE}{p}</loc>" + (f"<lastmod>{lm}</lastmod>" if lm else "") + "</url>"
open(os.path.join(ROOT, "sitemap.xml"), "w").write(
    f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n'
)

# ── 9. verify ────────────────────────────────────────────────────────────────
out = open(os.path.join(ROOT, "index.html")).read()
problems = []
for pat in [r"\{\{", r"<sc-for", r"<dc-import", r"__bundler", r'href="#"', r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"]:
    if re.search(pat, out):
        problems.append(pat)
if out.count("<a ") != out.count("</a>"):
    problems.append("unbalanced <a> tags")
if "apps.apple.com/us/" in out:
    problems.append("storefront-pinned /us/ App Store URL")
body_text = re.sub(r"\s+", " ", re.sub(r"<(style|script)[^>]*>.*?</\1>|<[^>]+>", " ", out.split("<body", 1)[1], flags=re.S))
for phrase in ["meal planning app", "family meal planner", "weekly meal plan", "grocery list", "family", "household"]:
    if phrase not in body_text.lower():
        problems.append(f"missing search phrase: {phrase}")
print("index.html:", len(out) // 1024, "KB,", len(body_text.split()), "words | problems:", problems or "none")
print("fonts:", len(os.listdir(os.path.join(ROOT, "fonts"))), "files")
