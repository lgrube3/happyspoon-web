#!/usr/bin/env python3
"""Build the static HappySpoon landing site from the design-canvas bundle.

Input:  _source/bundle.html (the .dc compiled artifact)
Output: index.html, privacy.html, terms.html, fonts/*.woff2 — plain static
        files, no runtime JS, full SEO head. Legal page bodies live in
        _source/privacy-body.html and _source/terms-body.html.
"""
import json, re, base64, gzip, os, html, subprocess, datetime, hashlib, io

# fontTools stamps head.modified with the build time, which would give every
# rebuild a fresh content hash — and so a fresh URL for a byte-identical font,
# throwing away a warm year-long cache. Pin it: same input, same output.
os.environ.setdefault("SOURCE_DATE_EPOCH", "1609459200")  # 2021-01-01

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "_source", "bundle.html")
# Everything Vercel serves lives in public/ (vercel.json outputDirectory) —
# sources, drafts and tooling can never leak into a deploy by omission.
OUT = os.path.join(ROOT, "public")
os.makedirs(OUT, exist_ok=True)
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

# ── 1. fonts → decoded into memory, keyed by their bundle uuid ──────────────
# The uuid stays in the markup as a placeholder all the way through the build:
# the real filename is a hash of the *subsetted* bytes, which can't be known
# until every page's text exists (§7c does the swap).
FONTS = {}
for uuid, entry in manifest.items():
    if entry["mime"] != "font/woff2":
        continue
    raw = base64.b64decode(entry["data"])
    if entry.get("compressed"):
        raw = gzip.decompress(raw)
    FONTS[uuid] = raw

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

# ── 2b. collapse the @font-face wall ────────────────────────────────────────
# Google Fonts emits one face per weight per subset — 45 blocks here, 5 of
# which are byte-identical Bricolage rules pointing at the same variable file.
# Variable fonts want ONE face per (family, style, subset) with a weight
# *range*; the duplicates are pure inline-CSS weight on every page.
FACE_RE = re.compile(r"@font-face\s*\{(.*?)\}", re.S)


def parse_faces(css):
    faces = []
    for m in FACE_RE.finditer(css):
        b = m.group(1)

        def prop(k, default=None):
            hit = re.search(k + r":\s*([^;]+);", b)
            return hit.group(1).strip() if hit else default

        faces.append({
            "family": prop("font-family").strip("'\""),
            "style": prop("font-style", "normal"),
            "weight": int(prop("font-weight")),
            "stretch": prop("font-stretch"),
            "display": prop("font-display", "swap"),
            "src": re.search(r'url\("([^"]+)"\)', b).group(1),
            "urange": prop("unicode-range"),
        })
    return faces


def subset_name(urange):
    """latin / latin-ext / other — the only distinction that matters is which
    one an English page actually downloads (latin)."""
    if urange.startswith("U+0000-00FF"):
        return "latin"
    if urange.startswith("U+0100"):
        return "latin-ext"
    return "other"


FONT_CSS_RE = re.compile(r"<style>((?:[^<]|<(?!/style>))*?@font-face.*?)</style>", re.S)
_font_css_src = FONT_CSS_RE.search(template).group(1)
FACES = parse_faces(_font_css_src)

# group identical faces, keeping the full declared weight span
groups = {}
for f in FACES:
    key = (f["family"], f["style"], f["src"], f["urange"])
    g = groups.setdefault(key, {**f, "wmin": f["weight"], "wmax": f["weight"]})
    g["wmin"], g["wmax"] = min(g["wmin"], f["weight"]), max(g["wmax"], f["weight"])

font_css_blocks = []
for g in groups.values():
    weight = str(g["wmin"]) if g["wmin"] == g["wmax"] else f'{g["wmin"]} {g["wmax"]}'
    stretch = f'\n  font-stretch: {g["stretch"]};' if g["stretch"] else ""
    font_css_blocks.append(
        f'/* {g["family"]} {g["style"]} {subset_name(g["urange"])} */\n'
        "@font-face {\n"
        f'  font-family: \'{g["family"]}\';\n'
        f'  font-style: {g["style"]};\n'
        f"  font-weight: {weight};{stretch}\n"
        f'  font-display: {g["display"]};\n'
        f'  src: url("{g["src"]}") format(\'woff2\');\n'
        f'  unicode-range: {g["urange"]};\n'
        "}"
    )
FONT_CSS = "\n".join(font_css_blocks)
template = template.replace(_font_css_src, FONT_CSS)

# the latin faces are the only ones an English page ever fetches — those are
# the files worth subsetting, and the ones worth preloading
LATIN_SRCS = [g["src"] for g in groups.values() if subset_name(g["urange"]) == "latin"]
WEIGHT_SPAN = {g["src"]: (g["wmin"], g["wmax"]) for g in groups.values()}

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

# ── 2c. landmarks: the design bundle emits <nav>/<header>/<section>/<footer>
# but no <main>, so assistive tech and crawlers have no "content starts here".
# A skip link on top of that satisfies the bypass-blocks rule.
template = template.replace(
    '<nav style="position:sticky;',
    '<a class="skip" href="#main">Skip to content</a>\n  <nav aria-label="Main" style="position:sticky;',
)
template = template.replace(
    "</nav>\n\n  <!-- ============ HERO ============ -->",
    '</nav>\n\n  <main id="main">\n\n  <!-- ============ HERO ============ -->',
)
template = template.replace(
    "  <!-- ============ FOOTER ============ -->",
    "  </main>\n\n  <!-- ============ FOOTER ============ -->",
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
# the landing footer also carries the content pages, so every one of them is
# one click from the home page
template = template.replace(
    '<a href="#" style="color:#7A897F;">Privacy</a>',
    '<a href="/pricing" style="color:#7A897F;">Pricing</a>'
    '<a href="/guides" style="color:#7A897F;">Guides</a>'
    '<a href="/meal-planning" style="color:#7A897F;">Meal planning help</a>'
    '<a href="/press" style="color:#7A897F;">Press</a>'
    '<a href="/switch/mealime" style="color:#7A897F;">Mealime alternative</a>'
    '<a href="/switch/ollie" style="color:#7A897F;">Ollie alternative</a>'
    '<a href="/privacy" style="color:#7A897F;">Privacy</a>')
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
    "HappySpoon is a meal planner app for iPhone and Android. It plans your household's whole week, "
    "breakfast, lunch, and dinner, around your family's goals and rules, then builds one shared grocery list.",
)
# The h1 said only "Every meal, handled." — nothing a search engine or an AI
# index (which keeps the title + ~200 chars from the h1) can file under a
# category. The eyebrow line moves INSIDE the h1, restyled identically, so the
# design is unchanged and the heading now names what this is.
EYEBROW_OLD = ('<div style="font-family:\'Plus Jakarta Sans\',sans-serif; font-weight:600; font-size:13px; '
               'letter-spacing:2px; text-transform:uppercase; color:#1C7A66; margin-bottom:22px;">Weekly meal planning</div>')
H1_OPEN = ('<h1 style="font-family:\'Bricolage Grotesque\',sans-serif; font-weight:800; font-size:clamp(52px,7vw,88px); '
           'line-height:0.98; letter-spacing:-2px; margin:0;">')
assert EYEBROW_OLD in template and H1_OPEN in template, "hero markup changed in the bundle"
template = template.replace(EYEBROW_OLD, "")
template = template.replace(
    H1_OPEN,
    H1_OPEN + '<span style="display:block; font-family:\'Plus Jakarta Sans\',sans-serif; font-weight:600; font-size:13px; '
    'line-height:1.4; letter-spacing:2px; text-transform:uppercase; color:#1C7A66; margin-bottom:22px;">'
    'Meal planner app for families and couples</span>',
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
     "hand is free forever, and your first two weeks of AI planning are free. After that, "
     "HappySpoon+ keeps the AI planning going for $5.99 a month or $49.99 a year, and one "
     "subscription covers everyone in your household."),
    ("What comes with the plan besides dinner ideas?",
     "Portions sized for the adults and kids at your table, batch nights that cook once and "
     "cover two meals, optional school lunchboxes and snacks, a grocery list sorted by store "
     "aisle, and a one-page week you can print for the fridge. No ads and no tracking."),
    ("Is HappySpoon the same as Happy Spoons?",
     "No. HappySpoon is a meal planning app made by taplove designs. It is not affiliated "
     "with the Happy Spoons meal program in New York or with any food delivery service."),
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

# Crawl directives. index,follow is the default, but stating it — with the
# preview limits — is what unlocks full-size images and untruncated snippets
# in Google/Bing/AI surfaces instead of their conservative defaults.
ROBOTS = ('<meta name="robots" content="index, follow, max-snippet:-1, '
          'max-image-preview:large, max-video-preview:-1">')
# replaced in §7c with real <link rel=preload> tags once the fonts are hashed
PRELOAD = "<!--FONT-PRELOAD-->"

LD = json.dumps({
    "@context": "https://schema.org",
    "@graph": [
        {"@type": "Organization", "@id": f"{SITE}/#org", "name": "HappySpoon",
         "url": SITE, "logo": f"{SITE}/icon.png", "email": "hello@happyspoonapp.com",
         "sameAs": [APP_STORE_URL, PLAY_STORE_URL]},
        # WebSite node = Google's preferred signal for the site name shown in SERPs
        {"@type": "WebSite", "@id": f"{SITE}/#website", "url": f"{SITE}/",
         "name": "HappySpoon", "alternateName": ["HappySpoon App", "HappySpoon meal planner", "happyspoonapp.com"],
         "inLanguage": "en-US", "publisher": {"@id": f"{SITE}/#org"}},
        # WebPage ties the URL to the site + the entity it's about, so the
        # canonical, the FAQ, and the app aren't three unrelated islands
        {"@type": "WebPage", "@id": f"{SITE}/#webpage", "url": f"{SITE}/",
         "name": TITLE, "description": DESC, "inLanguage": "en-US",
         "isPartOf": {"@id": f"{SITE}/#website"},
         "about": {"@id": f"{SITE}/#app"},
         "primaryImageOfPage": {"@type": "ImageObject", "url": OG_IMAGE,
                                "width": 1200, "height": 630}},
        {"@type": "SoftwareApplication", "@id": f"{SITE}/#app",
         "name": "HappySpoon", "url": f"{SITE}/",
         "operatingSystem": "iOS, Android", "applicationCategory": "LifestyleApplication",
         "applicationSubCategory": "Meal Planning",
         "description": DESC,
         "installUrl": [APP_STORE_URL, PLAY_STORE_URL],
         "sameAs": [APP_STORE_URL, PLAY_STORE_URL],
         "publisher": {"@id": f"{SITE}/#org"},
         "featureList": [
             "Weekly meal plans for breakfast, lunch, and dinner",
             "Household goals and dietary rules applied to every week",
             "One consolidated grocery list, synced across the household",
             "Shared plan across every phone in the family",
         ],
         "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}},

    ],
}, separators=(",", ":"))

head = f"""<title>{TITLE}</title>
<meta name="description" content="{DESC}">
<link rel="canonical" href="{SITE}/">
{ROBOTS}
{PRELOAD}
<meta property="og:type" content="website">
<meta property="og:site_name" content="HappySpoon">
<meta property="og:locale" content="en_US">
<meta property="og:title" content="{OG_TITLE}">
<meta property="og:description" content="{DESC}">
<meta property="og:url" content="{SITE}/">
<meta property="og:image" content="{OG_IMAGE}">
<meta property="og:image:type" content="image/png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="HappySpoon — Every meal, handled.">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{OG_TITLE}">
<meta name="twitter:description" content="{DESC}">
<meta name="twitter:image" content="{OG_IMAGE}">
<meta name="twitter:image:alt" content="HappySpoon — Every meal, handled.">
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" type="image/png" sizes="96x96" href="/favicon-96.png">
<link rel="apple-touch-icon" href="/icon.png">
<link rel="manifest" href="/site.webmanifest">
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
/* skip link: off-canvas until keyboard focus */
.skip {{ position: absolute; left: -9999px; top: 0; z-index: 100; background: #0E3B31;
  color: #F4F0E6; padding: 12px 18px; border-radius: 0 0 12px 0; text-decoration: none;
  font-weight: 700; font-size: 15px; }}
.skip:focus {{ left: 0; }}
@media (prefers-reduced-motion: reduce) {{
  * {{ animation-duration: .01ms !important; transition-duration: .01ms !important;
      scroll-behavior: auto !important; }}
}}
</style>
<script type="application/ld+json">{LD}</script>"""
template = template.replace('<meta name="viewport" content="width=device-width, initial-scale=1">',
                            '<meta name="viewport" content="width=device-width, initial-scale=1">\n' + head)

# ── 7. legal pages share the fonts + a quiet shell ───────────────────────────
font_css = FONT_CSS

def legal_page(slug, title, body):
    ld = json.dumps({
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebPage", "@id": f"{SITE}/{slug}#webpage", "url": f"{SITE}/{slug}",
             "name": f"{title} — HappySpoon", "inLanguage": "en-US",
             "isPartOf": {"@id": f"{SITE}/#website"},
             "publisher": {"@id": f"{SITE}/#org"}},
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "HappySpoon", "item": f"{SITE}/"},
                {"@type": "ListItem", "position": 2, "name": title},
            ]},
        ],
    }, separators=(",", ":"))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — HappySpoon</title>
<meta name="description" content="{title} for HappySpoon, the weekly household meal planning app.">
<link rel="canonical" href="{SITE}/{slug}">
{ROBOTS}
{PRELOAD}
<meta property="og:type" content="website">
<meta property="og:site_name" content="HappySpoon">
<meta property="og:locale" content="en_US">
<meta property="og:title" content="{title} — HappySpoon">
<meta property="og:description" content="{title} for HappySpoon, the weekly household meal planning app.">
<meta property="og:url" content="{SITE}/{slug}">
<meta property="og:image" content="{OG_IMAGE}">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" type="image/png" href="/icon.png">
<link rel="apple-touch-icon" href="/icon.png">
<meta name="theme-color" content="#0E3B31">
<script type="application/ld+json">{ld}</script>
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

# ── 7b. 404 — Vercel serves a top-level 404.html for unmatched routes with the
# 404 status intact. noindex, no canonical; all URLs root-absolute since it
# renders at arbitrary nested paths.
not_found = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page not found — HappySpoon</title>
<meta name="robots" content="noindex, follow">
{PRELOAD}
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
</html>"""

PAGES = {
    "index.html": template,
    "privacy.html": legal_page("privacy", "Privacy Policy", privacy_body),
    "terms.html": legal_page("terms", "Terms of Service", terms_body),
    "404.html": not_found,
}
LEGACY = set(PAGES)  # built by the bundle surgery above; everything else comes from content/

# ── 7a. content pages (sitegen) ──────────────────────────────────────────────
import sitegen

CONTENT_PAGES = sitegen.load()
PAGES.update(sitegen.render(CONTENT_PAGES, {
    "SITE": SITE, "ROBOTS": ROBOTS, "PRELOAD": PRELOAD, "OG_IMAGE": OG_IMAGE,
    "APP_STORE_ID": APP_STORE_ID, "MARK": make_mark(30, "pine"),
    "BADGES": store_badges("#F4F0E6", "#0E3B31", "#7A897F"),
    "FOOTER": [{"url": q["url"], "label": q["footer"]} for q in CONTENT_PAGES if q.get("footer")],
}))
SITE_CSS = sitegen.stylesheet(FONT_CSS)  # font uuids still placeholders

# ── 7c. fonts: subset → content-hash → write → preload ───────────────────────
# Three things happen here, in this order for a reason:
#
# 1. SUBSET. The latin faces are the only files an English page downloads, and
#    they ship the full Google Fonts charset (~265 glyphs) plus every variable
#    delta. This site uses ~110 characters. Newsreader alone was 143 KB of
#    render-blocking italic for six accent phrases.
# 2. HASH. The old filename came from the bundle uuid, so it was stable across
#    builds — while the bytes at that URL are served `immutable, max-age=1y`.
#    Changing a font's contents under a stable name means a year of stale
#    cache for returning visitors. Content hash makes the URL honest.
# 3. PRELOAD. @font-face fonts aren't fetched until layout proves they're
#    needed — a whole round trip after the CSS parses. Preloading the latin
#    files starts them with the HTML.
GLYPH_EXTRAS = "—–‘’“”·©≤≈→✓×…°"  # typographic chars a future copy edit may reach for


def page_text(markup):
    body = markup.split("<body", 1)[1]
    body = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", body, flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", " ", body))


# The corpus is the landing/legal pages' text plus a FIXED set for everything
# written in content/. If content could widen it, one new character in one
# article would re-hash every font and rewrite every page that links them. A
# content page that needs a glyph outside the set fails the build instead; add
# it to CONTENT_CHARSET deliberately.
CONTENT_CHARSET = "éèêëáàâäíîïóôöúûüñçÉ½¼¾$€£%&+=#@*/\\|<>[]{}~^_`"
corpus = set(GLYPH_EXTRAS) | set(CONTENT_CHARSET) | {chr(c) for c in range(0x20, 0x7F)}
for name, markup in PAGES.items():
    if name in LEGACY:
        corpus |= set(page_text(markup))
for name, markup in PAGES.items():
    if name not in LEGACY:
        stray = {c for c in page_text(markup) if c.isprintable() and c not in corpus}
        assert not stray, f"{name}: characters outside the font charset: {sorted(stray)}"
corpus = "".join(sorted(c for c in corpus if c.isprintable()))

try:
    from fontTools import subset as ft_subset
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer
except ImportError:  # subsetting is an optimisation, never a build blocker
    ft_subset = None
    print("! fontTools not installed — shipping full fonts (pip install -r requirements.txt)")


def shrink(raw, wght):
    """Subset to the site's charset and clamp the weight axis to the range the
    CSS actually declares. Layout features are pruned to the ones that change
    how this text renders — kerning above all, on 88px display type."""
    font = TTFont(io.BytesIO(raw), lazy=False)
    if "fvar" in font and any(a.axisTag == "wght" for a in font["fvar"].axes):
        font = instancer.instantiateVariableFont(font, {"wght": wght}, updateFontNames=False)
    opts = ft_subset.Options()
    opts.flavor = "woff2"
    opts.layout_features = ["kern", "mark", "mkmk", "ccmp", "locl", "liga", "clig",
                            "calt", "rlig", "rvrn"]
    sub = ft_subset.Subsetter(options=opts)
    sub.populate(text=corpus)
    sub.subset(font)
    out = io.BytesIO()
    font.flavor = "woff2"
    font.save(out)
    return out.getvalue()


fontdir = os.path.join(OUT, "fonts")
os.makedirs(fontdir, exist_ok=True)
font_urls, font_report, keep = {}, [], set()
for uuid, raw in FONTS.items():
    is_latin = uuid in LATIN_SRCS
    final = raw
    if is_latin and ft_subset:
        try:
            final = shrink(raw, WEIGHT_SPAN[uuid])
        except Exception as exc:
            print(f"! subset failed for {uuid[:8]} ({exc}) — shipping it whole")
    if final is not raw:
        # a subset that dropped a glyph the page renders would silently fall
        # back to a system font mid-word — cheap to check, ugly to miss
        had = set(TTFont(io.BytesIO(raw), lazy=True).getBestCmap())
        has = set(TTFont(io.BytesIO(final), lazy=True).getBestCmap())
        lost = {c for c in corpus if ord(c) in had and ord(c) not in has}
        assert not lost, f"subset of {uuid[:8]} dropped rendered glyphs: {sorted(lost)}"
    name = hashlib.sha256(final).hexdigest()[:12] + ".woff2"
    open(os.path.join(fontdir, name), "wb").write(final)
    font_urls[uuid] = "/fonts/" + name
    keep.add(name)
    if is_latin:
        font_report.append((name, len(raw), len(final)))

for stale in os.listdir(fontdir):
    if stale.endswith(".woff2") and stale not in keep:
        os.remove(os.path.join(fontdir, stale))

LATIN_FACES = {g["src"]: (g["family"], g["style"])
               for g in groups.values() if subset_name(g["urange"]) == "latin"}


def declarations(markup):
    """Every CSS declaration list on the page — inline style attributes and
    rule bodies — with the @font-face wall removed so a face doesn't count as
    'used' just because it was declared."""
    markup = FACE_RE.sub("", markup)
    return ([m.group(1) for m in re.finditer(r'style="([^"]*)"', markup)]
            + [m.group(1) for m in re.finditer(r"\{([^{}]*)\}", markup)])


def uses_face(markup, family, style):
    """Preload only what the page actually renders — a preload for an unused
    face is a wasted round trip and a Lighthouse warning. The bundle imports
    italics for every family; this page only ever sets Newsreader italic."""
    decls = [d.replace(" ", "") for d in declarations(markup) if family in d]
    if style == "normal":
        return bool(decls)
    return any(f"font-style:{style}" in d for d in decls)


for uuid, url in font_urls.items():
    SITE_CSS = SITE_CSS.replace(uuid, url)
CSS_NAME = sitegen.css_name(SITE_CSS)
assetdir = os.path.join(OUT, "assets")
os.makedirs(assetdir, exist_ok=True)
open(os.path.join(assetdir, CSS_NAME), "w").write(SITE_CSS)
for stale in os.listdir(assetdir):
    if stale.startswith("site.") and stale.endswith(".css") and stale != CSS_NAME:
        os.remove(os.path.join(assetdir, stale))

# content pages style by class from the shared sheet, so uses_face (which
# reads inline declarations) can't see what they render: they always set
# Bricolage headings over Plus Jakarta body, never the italic accent
CONTENT_FACES = {("Bricolage Grotesque", "normal"), ("Plus Jakarta Sans", "normal")}
for name, markup in PAGES.items():
    preload = "\n".join(
        f'<link rel="preload" href="{font_urls[src]}" as="font" type="font/woff2" crossorigin>'
        for src, (family, style) in LATIN_FACES.items()
        if (uses_face(markup, family, style) if name in LEGACY else (family, style) in CONTENT_FACES)
    )
    for uuid, url in font_urls.items():
        markup = markup.replace(uuid, url)
    markup = markup.replace(PRELOAD, preload).replace("/assets/site.css", "/assets/" + CSS_NAME)
    PAGES[name] = markup
    os.makedirs(os.path.dirname(os.path.join(OUT, name)), exist_ok=True)
    open(os.path.join(OUT, name), "w").write(markup)

# ── 8. robots + sitemap ──────────────────────────────────────────────────────
# Everything is open, to every crawler — search, AI search, and AI training
# alike (Google-Extended also governs grounding in the Gemini app). The named
# groups are redundant with `*`; they exist so the intent survives a future
# edit and so anyone auditing the file sees the answer for their bot.
AI_AGENTS = ["OAI-SearchBot", "GPTBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User",
             "PerplexityBot", "Perplexity-User", "Google-Extended", "Applebot-Extended",
             "Meta-ExternalAgent", "Amazonbot", "CCBot"]
open(os.path.join(OUT, "robots.txt"), "w").write(
    "User-agent: *\nAllow: /\n\n"
    + "".join(f"User-agent: {a}\n" for a in AI_AGENTS) + "Allow: /\n\n"
    + f"Sitemap: {SITE}/sitemap.xml\n"
)

# ── 8b. favicon + manifest ───────────────────────────────────────────────────
# Google wants a square favicon in a multiple of 48px, PNG or ICO (SVG is not
# on its supported list); browsers and feed readers still ask for /favicon.ico.
try:
    from PIL import Image
    icon = Image.open(os.path.join(OUT, "icon.png")).convert("RGBA")
    icon.resize((96, 96), Image.LANCZOS).save(os.path.join(OUT, "favicon-96.png"), optimize=True)
    icon.resize((192, 192), Image.LANCZOS).save(os.path.join(OUT, "icon-192.png"), optimize=True)
    icon.resize((48, 48), Image.LANCZOS).save(os.path.join(OUT, "favicon.ico"), sizes=[(48, 48), (32, 32), (16, 16)])
except ImportError:
    print("! Pillow not installed — favicons not regenerated (pip install -r requirements.txt)")
open(os.path.join(OUT, "site.webmanifest"), "w").write(json.dumps({
    "name": "HappySpoon meal planner", "short_name": "HappySpoon", "start_url": "/",
    "display": "browser", "background_color": "#F4F0E6", "theme_color": "#0E3B31",
    "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png"},
              {"src": "/icon.png", "sizes": "1024x1024", "type": "image/png"}],
}, indent=1) + "\n")

def lastmod(generated_file):
    """Truthful <lastmod>: if the generated bytes match what is committed (at
    the current path, or the pre-public/ path), the date of that last commit;
    otherwise today, because this build really changed the page. Google ignores
    lastmod site-wide once it catches it lying, so when git can't answer, omit
    the tag rather than guess."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    try:
        current = open(os.path.join(OUT, generated_file)).read()
        for path in ("public/" + generated_file, generated_file):
            shown = git("show", "HEAD:" + path)
            if shown.returncode == 0 and shown.stdout == current:
                return git("log", "-1", "--format=%cs", "HEAD", "--", path).stdout.strip() or None
        return datetime.date.today().isoformat()
    except OSError:
        return None

urls = ""
for p, f in {"/": "index.html", "/privacy": "privacy.html", "/terms": "terms.html"}.items():
    lm = lastmod(f)
    urls += f"<url><loc>{SITE}{p}</loc>" + (f"<lastmod>{lm}</lastmod>" if lm else "") + "</url>"
for q in CONTENT_PAGES:
    if q.get("index", True):
        urls += f'<url><loc>{SITE}{q["url"]}</loc><lastmod>{q["updated"]}</lastmod></url>'
open(os.path.join(OUT, "sitemap.xml"), "w").write(
    f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n'
)

# ── 9. verify ────────────────────────────────────────────────────────────────
out = open(os.path.join(OUT, "index.html")).read()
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

# indexing contract — every one of these has cost somebody a deindexed page
for page, markup in PAGES.items():
    tag = page[:-5]
    if markup.count("<title>") != 1:
        problems.append(f"{tag}: missing/duplicate <title>")
    indexable = page != "404.html" and (page in LEGACY or next(q for q in CONTENT_PAGES if q["file"] == page).get("index", True))
    if indexable and markup.count('rel="canonical"') != 1:
        problems.append(f"{tag}: missing/duplicate canonical")
    if not indexable and "noindex" not in markup:
        problems.append(f"{tag}: not noindexed")
    if indexable and "noindex" in markup:
        problems.append(f"{tag}: noindex on an indexable page")
    if "<!--FONT-PRELOAD-->" in markup:
        problems.append(f"{tag}: font preload placeholder not resolved")
    for blob in re.findall(r'<script type="application/ld\+json">(.*?)</script>', markup, re.S):
        try:
            json.loads(blob)
        except ValueError as exc:
            problems.append(f"{tag}: invalid JSON-LD ({exc})")
    for url in re.findall(r'href="(/fonts/[^"]+)"', markup) + re.findall(r'url\("(/fonts/[^"]+)"', markup):
        if not os.path.exists(os.path.join(OUT, url.lstrip("/"))):
            problems.append(f"{tag}: dangling font {url}")

ALL_URLS = {"/", "/privacy", "/terms"} | {q["url"] for q in CONTENT_PAGES}
problems += sitegen.check(CONTENT_PAGES, PAGES, ALL_URLS)

# every FAQ answer must exist as visible prose, not schema-only (Google calls
# schema without matching on-page content spam)
for q, a in FAQS:
    if q not in body_text or a.split(".")[0] not in body_text:
        problems.append(f"FAQ not visible on page: {q}")

for landmark in ["<main", "</main>", "<nav", "<footer"]:
    if landmark not in out:
        problems.append(f"index: missing landmark {landmark}")

print("index.html:", len(out) // 1024, "KB,", len(body_text.split()), "words | problems:", problems or "none")
before = sum(b for _, b, _ in font_report)
after = sum(a for _, _, a in font_report)
print(f"fonts: {len(os.listdir(fontdir))} files | render-critical latin "
      f"{before / 1024:.0f} KB -> {after / 1024:.0f} KB "
      f"({100 - after * 100 // max(before, 1)}% smaller), {len(corpus)} glyphs")
for name, b, a in sorted(font_report, key=lambda r: -r[2]):
    print(f"  {name}  {b / 1024:6.1f} KB -> {a / 1024:6.1f} KB")
if problems:
    raise SystemExit("BUILD FAILED — see problems above")
