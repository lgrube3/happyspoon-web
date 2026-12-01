"""Content pages for happyspoonapp.com.

build.py owns the landing page (design-bundle surgery), the fonts, and the
write loop. This package turns `content/**/*.md` into finished page markup and
hands it back, plus the facts build.py needs to file each page in the sitemap
and to check it.

A content file is Markdown with YAML front matter:

    ---
    type: page            # page | article | switch | feature | guide | hub
    title: "..."          # <title>, 60 chars max, unique
    description: "..."    # meta description, 70-155 chars, unique
    h1: "..."
    index: true           # false -> noindex, left out of the sitemap
    ---

The URL is the file's path under content/ without the extension
(content/switch/mealime.md -> /switch/mealime). It is permanent: renaming a
file moves a page.
"""
import datetime
import hashlib
import html
import json
import unicodedata
import os
import re
import subprocess

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markdown_it import MarkdownIt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTENT = os.path.join(ROOT, "content")
TEMPLATES = os.path.join(ROOT, "templates")
CSS_SRC = os.path.join(ROOT, "assets_src", "css", "site.css")

# Minimum visible words in the page body, by type. Thin pages are what the
# 2025-26 Google updates removed; a page that cannot clear its floor is not
# ready to publish.
WORD_FLOOR = {"guide": 1200, "article": 700, "switch": 700, "feature": 600, "page": 250, "hub": 150}
# Types that are dated, authored pieces (Article markup) rather than plain pages.
ARTICLES = ("guide", "switch", "article")

# Words that turn food guidance into a medical promise. A page that needs one
# quotes its source instead and opts out per line with front matter
# `allow_claims: [word]`.
CLAIM_WORDS = ["prevents", "prevent", "cures", "cure", "reverses", "reverse", "treats", "heals"]

# Evidence labels: (chip text, one-line meaning for the legend).
STRENGTH = {
    "trial": ("Randomized trial", "People were assigned a diet at random and followed. The strongest kind of evidence."),
    "guideline": ("Guidance or trial checklist", "Advice from a health body, or the checklist a trial used to score the diet."),
    "data": ("Official data", "Government price, food-safety or food-composition figures, plus our own arithmetic where we say so."),
    "experiment": ("Taste or lab test", "A controlled test of the food itself, such as a tasting panel. It does not measure health."),
    "cohort": ("Observational studies", "Shows that two things go together. It cannot show that one caused the other."),
    "tradition": ("Traditional practice", "How the food is traditionally cooked and eaten. No study behind it."),
    "practice": ("Our own rule", "A practical choice by the HappySpoon team. No study behind it."),
}
PROFILES = os.path.join(ROOT, "data", "generated", "profiles")
SOURCES = os.path.join(ROOT, "data", "sources")
BANS = os.path.join(ROOT, "data", "generated", "bans.json")


def _shown(terms):
    """The check's word list as a reader needs it: no repeats, no plural when
    the singular is listed (the check matches both from the singular), and no
    accented spelling when the plain one is listed."""
    have, out = set(terms), []
    for t in dict.fromkeys(terms):
        plain = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
        if plain != t and plain in have:
            continue
        if (t.endswith("s") and t[:-1] in have) or (t.endswith("es") and t[:-2] in have):
            continue
        out.append(t)
    return out


def _bans(phrases):
    """Table of what the product's after-plan check looks for, per typed rule.
    Read from the product snapshot, never retyped. A list that contains an
    earlier row's whole list says so instead of repeating it, and a long list
    shows its first few words with the rest behind an expander."""
    snap = {b["phrase"]: b for b in json.load(open(BANS, encoding="utf-8"))["bans"]}
    rows, problems, seen = [], [], []
    esc = lambda t: html.escape(t, quote=False)
    for ph in phrases:
        if ph not in snap:
            problems.append(f'ban phrase "{ph}" is not in the product snapshot')
            continue
        terms = _shown(snap[ph]["terms"])
        # largest earlier lists that sit wholly inside this one
        inside, rest = [], list(terms)
        for name, earlier in sorted(seen, key=lambda x: -len(x[1])):
            if len(earlier) > 1 and set(earlier) <= set(rest):
                inside.append(name)
                rest = [t for t in rest if t not in set(earlier)]
        if inside:
            names = " and ".join(f"&ldquo;{esc(n)}&rdquo;" for n in inside)
            cell = f"Everything under {names}" + (f", plus {esc(', '.join(rest))}" if rest else "")
        elif len(terms) > 10:
            cell = (f"<details><summary>{esc(', '.join(terms[:6]))} and {len(terms) - 6} more</summary>"
                    f"<p>{esc(', '.join(terms))}</p></details>")
        else:
            cell = esc(", ".join(terms))
        seen.append((ph, terms))
        also = snap[ph].get("also") or []
        alt = f'<span class="also">Also: {esc(", ".join(also))}</span>' if also else ""
        rows.append(f'<tr><td>{esc(ph)}{alt}</td><td class="terms">{cell}</td></tr>')
    return ('<table class="bans"><thead><tr><th>If you type</th><th>Words the check looks for</th></tr></thead>'
            "<tbody>" + "".join(rows) + "</tbody></table>"), problems


def _guide(meta, path):
    """Build the rules and sources blocks for a profile guide, and collect
    everything that makes it unpublishable. Rule text comes only from the
    product snapshot (tools/sync_product_data.py); the guide supplies the
    evidence, and pins each rule's hash so a reworded rule cannot keep an
    explanation written for the old wording."""
    problems, files = [], []
    prof_path = os.path.join(PROFILES, meta["profile"] + ".json")
    src_path = os.path.join(SOURCES, meta["sources_file"])
    prof = json.load(open(prof_path, encoding="utf-8"))
    sources = yaml.safe_load(open(src_path, encoding="utf-8"))
    files += [prof_path, src_path]
    order = []  # source ids in order of first citation

    def cite(text):
        def one(m):
            sid = m.group(1)
            if sid not in sources:
                problems.append(f"cites unknown source '{sid}'")
                return ""
            if sid not in order:
                order.append(sid)
            n = order.index(sid) + 1
            return f'<sup><a href="#src-{n}" aria-label="Source {n}">{n}</a></sup>'
        return re.sub(r"\s*\[@([a-z0-9-]+)\]", one, html.escape(text, quote=False))

    by_n = {r["n"]: r for r in meta.get("rules") or []}
    items = []
    for rule in prof["rules"]:
        g = by_n.get(rule["n"])
        if not g:
            problems.append(f"rule {rule['n']} has no evidence entry")
            continue
        if g.get("sha") != rule["sha"]:
            problems.append(f"rule {rule['n']} was reworded in the product (guide pins {g.get('sha')}, product is {rule['sha']}): re-read the evidence")
        if g.get("strength") not in STRENGTH:
            problems.append(f"rule {rule['n']}: unknown strength {g.get('strength')!r}")
        cited = re.findall(r"\[@([a-z0-9-]+)\]", g.get("evidence", "") + g.get("unverified", "") + g.get("correction", ""))
        if g.get("strength") in ("trial", "guideline", "cohort", "data", "experiment") and not cited:
            problems.append(f"rule {rule['n']}: {g['strength']} evidence with no source")
        if not g.get("short"):
            problems.append(f"rule {rule['n']} has no short summary line")
        label = STRENGTH.get(g.get("strength"), ("", ""))[0]
        code = '<span class="tag enforced">Checked in code</span>' if rule["enforced"] else ""
        why = cite(g.get("evidence", ""))  # first, so sources number in reading order
        unv = f'<p class="unverified"><strong>Not re-checked:</strong> {cite(g["unverified"])}</p>' if g.get("unverified") else ""
        # a source we opened disagrees with the rule: say so next to the rule
        if g.get("correction"):
            unv = f'<p class="unverified"><strong>Where the rule falls short:</strong> {cite(g["correction"])}</p>' + unv
        # Closed by default: the page scans as a list of one-line rules, and
        # the exact wording and evidence are one tap away (and still in the
        # markup for anything reading the page without opening them).
        items.append(
            f'<li id="rule-{rule["n"]}"><details><summary><span class="num">{rule["n"]}</span>'
            f'<span class="head"><span class="short">{html.escape(g.get("short", ""), quote=False)}</span>'
            f'<span class="chips">{code}<span class="tag basis">{label}</span></span></span></summary>'
            f'<div class="more"><p class="label">Exact wording the planner gets</p>'
            f'<p class="rule">{html.escape(rule["text"], quote=False)}</p>'
            f'<p class="label">Evidence</p><p class="why">{why}</p>{unv}</div></details></li>'
        )
    if len(by_n) != len(prof["rules"]):
        problems.append(f"{len(by_n)} evidence entries for {len(prof['rules'])} rules")
    total = len(prof["rules"])
    in_code = sum(1 for r in prof["rules"] if r["enforced"])
    if in_code:
        note = (f"{in_code} of the {total} rules are checked in code after a plan is made, and are marked below. "
                "The rest are guidance to the planner, so a given week may not hit every number.")
    else:
        note = (f"All {total} rules are guidance to the planner, not hard limits, "
                "so a given week may not hit every number.")
    used = [k for k in STRENGTH if any(r.get("strength") == k for r in by_n.values())]
    legend = "".join(f"<li><strong>{STRENGTH[k][0]}.</strong> {STRENGTH[k][1]}</li>" for k in used)

    def claim(c):
        # "claim" is the line a reader scans; "why" is the reason, with sources
        if isinstance(c, dict):
            return f'<li><strong>{cite(c["claim"])}</strong> {cite(c.get("why", ""))}</li>'
        return f"<li>{cite(c)}</li>"
    claims = "".join(claim(c) for c in meta.get("claims_we_do_not_make") or [])
    src_items = []
    for i, sid in enumerate(order, start=1):
        src = sources[sid]
        for field in ("title", "publisher", "year", "url", "verified"):
            if not src.get(field):
                problems.append(f"source '{sid}' is missing {field}")
        src_items.append(
            f'<li id="src-{i}"><a href="{html.escape(str(src.get("url", "")))}" rel="noopener">{html.escape(str(src.get("title", "")))}</a>. '
            f'{html.escape(str(src.get("publisher", "")))}, {html.escape(str(src.get("year", "")))}.</li>'
        )
    unused = [k for k in sources if k not in order]
    if unused:
        problems.append("sources never cited: " + ", ".join(unused))
    return {
        "[[rules]]": (f'<p class="rules-note">{note}</p>'
                      '<details class="legend"><summary>What the evidence labels mean</summary>'
                      f"<ul>{legend}</ul></details>"
                      '<ol class="rules">' + "".join(items) + "</ol>"),
        "[[claims]]": '<ul class="claims">' + claims + "</ul>",
        "[[sources]]": '<ol class="sources">' + "".join(src_items) + "</ol>",
    }, problems, files, prof


FRONT = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.S)
_md = MarkdownIt("commonmark", {"html": False, "typographer": False}).enable("table")


def _git_date(path):
    """Date of the last commit that touched this source file; today if it has
    uncommitted changes or is new. This is the page's one 'updated' date: the
    visible line, dateModified, and sitemap lastmod all come from here, so they
    can never disagree and never move unless the content did."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    rel = os.path.relpath(path, ROOT)
    try:
        if git("status", "--porcelain", "--", rel):
            return datetime.date.today().isoformat()
        return git("log", "-1", "--format=%cs", "--", rel) or datetime.date.today().isoformat()
    except OSError:
        return datetime.date.today().isoformat()


def _text(markup):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


def load():
    """Every content file as a dict, sorted by URL."""
    pages = []
    for base, _dirs, files in os.walk(CONTENT):
        for name in sorted(files):
            if not name.endswith(".md"):
                continue
            path = os.path.join(base, name)
            m = FRONT.match(open(path, encoding="utf-8").read())
            assert m, f"{path}: missing front matter"
            meta = yaml.safe_load(m.group(1)) or {}
            slug = os.path.relpath(path, CONTENT)[:-3].replace(os.sep, "/")
            if slug.endswith("/index"):
                slug = slug[: -len("/index")]
            body_html = _md.render(m.group(2))
            guide_problems, deps = [], [path]
            if meta.get("profile"):
                blocks, guide_problems, files, prof = _guide(meta, path)
                deps += files
                for marker, block in blocks.items():
                    if f"<p>{marker}</p>" not in body_html:
                        guide_problems.append(f"body is missing the {marker} marker")
                    body_html = body_html.replace(f"<p>{marker}</p>", block)
                if "not medical advice" not in _text(body_html).lower():
                    guide_problems.append("no not-medical-advice note")
            if meta.get("bans"):
                block, guide_problems = _bans(meta["bans"])
                deps.append(BANS)
                if "<p>[[bans]]</p>" not in body_html:
                    guide_problems.append("body is missing the [[bans]] marker")
                body_html = body_html.replace("<p>[[bans]]</p>", block)
            pages.append({
                **meta,
                "slug": slug,
                "url": "/" + slug,
                "file": slug + ".html",
                "source": path,
                "guide_problems": guide_problems,
                # a guide is as new as its newest input: its own text, the
                # product's rules, or its source list
                "updated": max(_git_date(d) for d in deps),
                "body_html": body_html,
                "words": len(_text(body_html).split()),
            })
    return sorted(pages, key=lambda p: p["url"])


def stylesheet(font_css):
    """(filename, bytes) for the one shared stylesheet. Content-hashed so it
    can be cached for a year; font uuids are still placeholders here and
    build.py swaps them for hashed font URLs before writing."""
    css = font_css + "\n" + open(CSS_SRC, encoding="utf-8").read()
    return css


def css_name(final_css):
    return "site." + hashlib.sha256(final_css.encode()).hexdigest()[:12] + ".css"


def render(pages, ctx):
    """{output file: markup}. ctx carries what only build.py knows: SITE, the
    store URLs, the brand mark, the store badges, the robots meta and the
    preload placeholder."""
    env = Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=select_autoescape(["html", "j2"]),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    tpl = env.get_template("page.html.j2")
    nav = [p for p in pages if p.get("nav")]
    out = {}
    for p in pages:
        crumbs = [{"@type": "ListItem", "position": 1, "name": "HappySpoon", "item": ctx["SITE"] + "/"}]
        parts = p["slug"].split("/")
        for i, part in enumerate(parts[:-1], start=2):
            parent = next((q for q in pages if q["slug"] == "/".join(parts[: i - 1])), None)
            if parent:
                crumbs.append({"@type": "ListItem", "position": len(crumbs) + 1,
                               "name": parent.get("crumb", parent["h1"]), "item": ctx["SITE"] + parent["url"]})
        crumbs.append({"@type": "ListItem", "position": len(crumbs) + 1, "name": p.get("crumb", p["h1"])})
        ld = {
            "@context": "https://schema.org",
            "@graph": [
                {"@type": "Article" if p["type"] in ARTICLES else "WebPage",
                 "@id": f'{ctx["SITE"]}{p["url"]}#page', "url": ctx["SITE"] + p["url"],
                 **({"headline": p["h1"]} if p["type"] in ARTICLES else {"name": p["title"]}),
                 "description": p["description"], "inLanguage": "en-US",
                 "dateModified": p["updated"],
                 **({"datePublished": str(p["published"])} if p.get("published") else {}),
                 "isPartOf": {"@id": ctx["SITE"] + "/#website"},
                 "publisher": {"@id": ctx["SITE"] + "/#org"},
                 **({"author": {"@id": ctx["SITE"] + "/#org"}} if p["type"] in ARTICLES else {})},
                {"@type": "BreadcrumbList", "itemListElement": crumbs},
            ],
        }
        out[p["file"]] = tpl.render(
            p=p, nav=nav, ctx=ctx,
            updated_human=datetime.date.fromisoformat(p["updated"]).strftime("%B %-d, %Y"),
            ld=json.dumps(ld, separators=(",", ":")),
        )
    return out


def check(pages, rendered, all_urls):
    """Problems as strings; empty means publishable. all_urls is every clean
    URL the site serves, for the internal-link check."""
    problems = []
    seen = {}
    for field in ("title", "description", "h1"):
        for p in pages:
            key = (field, p[field].strip().lower())
            if key in seen:
                problems.append(f'{p["url"]}: duplicate {field} (also {seen[key]})')
            seen[key] = p["url"]
    inbound = {p["url"]: 0 for p in pages}
    for p in pages:
        tag = p["url"]
        problems += [f"{tag}: {g}" for g in p.get("guide_problems", [])]
        if len(p["title"]) > 60:
            problems.append(f"{tag}: title is {len(p['title'])} chars (max 60)")
        if not 70 <= len(p["description"]) <= 155:
            problems.append(f"{tag}: description is {len(p['description'])} chars (70-155)")
        floor = WORD_FLOOR[p["type"]]
        if p.get("index", True) and p["words"] < floor:
            problems.append(f"{tag}: {p['words']} words, floor for {p['type']} is {floor}")
        text = _text(p["body_html"]).lower()
        allowed = set(p.get("allow_claims") or [])
        for w in CLAIM_WORDS:
            if w not in allowed and re.search(rf"\b{w}\b", text):
                problems.append(f"{tag}: claim word '{w}' in body")
        if "—" in p["body_html"] or "—" in p["h1"]:
            problems.append(f"{tag}: em dash in copy (house style: use a colon, comma or period)")
        markup = rendered[p["file"]]
        if re.search(r"<script(?![^>]*application/ld\+json)(?![^>]*\bsrc=)", markup):
            problems.append(f"{tag}: inline script (CSP forbids it)")
        for href in re.findall(r'href="(/[^"#?]*)', markup):
            if href.endswith(".html") or (href != "/" and href.endswith("/")):
                problems.append(f"{tag}: link {href} is not a clean URL")
            elif href not in all_urls and not href.startswith(("/assets/", "/fonts/")) and "." not in href.rsplit("/", 1)[-1]:
                problems.append(f"{tag}: broken internal link {href}")
        for href in set(re.findall(r'href="(/[^"#?]*)', p["body_html"])):
            if href in inbound and href != p["url"]:
                inbound[href] += 1
    for url, n in inbound.items():
        page = next(p for p in pages if p["url"] == url)
        if page.get("index", True) and n == 0 and not page.get("nav") and not page.get("footer"):
            problems.append(f"{url}: orphan (no other page links to it in its body)")
    return problems
