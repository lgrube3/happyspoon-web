#!/usr/bin/env python3
"""Snapshot the 12 eating profiles from the product into data/generated/.

The site never retypes rule text. This reads it from the two places the app
itself reads it:
  ../happyspoon-server/config/profiles.js   PROFILE_RULES (rule text, palettes)
  ../happyspoon/app/config/profiles.js      PROFILES (name, tagline, card copy)
and runs each rule through the server's real compiler
(utils/ruleConstraints.compileConstraints) to record whether the planner
enforces it in code or receives it as guidance.

The output is committed. A guide pins the hash of every rule it explains, so
if a rule is reworded in the product the next build fails until the guide is
re-read against the new wording.

Run occasionally:  .venv/bin/python tools/sync_product_data.py
"""
import hashlib, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "..", "happyspoon-server")
APP = os.path.join(ROOT, "..", "happyspoon")
OUT = os.path.join(ROOT, "data", "generated", "profiles")

SERVER_JS = r"""
const { PROFILE_RULES } = require("./config/profiles");
const { compileConstraints } = require("./utils/ruleConstraints");
const out = {};
for (const [key, p] of Object.entries(PROFILE_RULES)) {
  out[key] = {
    palette: p.palette || null,
    maxComplexity: p.maxComplexity || null,
    rules: (p.rules || []).map((text) => {
      let c = [];
      try { c = compileConstraints([text], []); } catch (e) { c = []; }
      return { text, constraints: c.map((x) => ({ kind: x.kind, label: x.label || x.term || null, minutes: x.minutes || null })) };
    }),
  };
}
process.stdout.write(JSON.stringify(out));
"""
# Food bans a household is likely to type, compiled by the same code that
# checks a generated week. The site shows the resulting word lists as they are,
# so a page can never promise a wider check than the product runs.
# "Checked in code" means a plan is tested against the rule after it is
# written: a banned food, or a prep-time limit. Other things a rule compiles
# to (switching off the long-cook warning, a cooking-style setting) change how
# the planner is briefed but check nothing, so they do not earn the label.
CHECK_KINDS = {"exclude", "maxPrep"}


def _checked(constraints):
    return any(c["kind"] in CHECK_KINDS for c in constraints)


# Each ban the allergies page documents, with other phrasings that must switch
# on the very same check. The tool fails if one of them stops matching.
BAN_PHRASES = {
    "no dairy": ["no milk", "dairy-free", "milk allergy", "lactose intolerant"],
    "no eggs": ["egg-free", "egg allergy"],
    "no fish": ["fish allergy"],
    "no shellfish": ["shellfish allergy"],
    "no peanuts": ["peanut-free", "peanut allergy"],
    "no tree nuts": ["tree nut allergy"],
    "no nuts": ["nut-free", "nut allergy"],
    "no soy": ["soy-free", "soy allergy"],
    "no sesame": ["sesame-free", "sesame allergy"],
    "no wheat": ["wheat-free", "wheat allergy"],
    "no gluten": ["gluten-free", "celiac", "gluten intolerance"],
}
BANS_JS = r"""
const { compileConstraints } = require("./utils/ruleConstraints");
const out = JSON.parse(process.argv[1]).map((phrase) => {
  const c = compileConstraints([phrase], []).filter((x) => x.kind === "exclude");
  return { phrase, terms: c.flatMap((x) => x.terms || []) };
});
process.stdout.write(JSON.stringify(out));
"""
APP_JS = r"""
const m = await import(process.argv[1]);
process.stdout.write(JSON.stringify(m.PROFILES.map(({ gradient, ...p }) => p)));
"""


def run(args, cwd):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{' '.join(args[:2])} failed in {cwd}:\n{r.stderr[-2000:]}")
    return r.stdout


def head(repo):
    sha = run(["git", "rev-parse", "--short", "HEAD"], repo).strip()
    dirty = bool(run(["git", "status", "--porcelain", "--", "config", "app/config", "utils"], repo).strip())
    return sha + ("+dirty" if dirty else "")


server = json.loads(run(["node", "-e", SERVER_JS], SERVER))
app = json.loads(run(["node", "--input-type=module", "-e", APP_JS, os.path.join(APP, "app", "config", "profiles.js")], APP))
prov = {"server": head(SERVER), "app": head(APP)}

problems = []
os.makedirs(OUT, exist_ok=True)
for card in app:
    key = card["key"]
    s = server.get(key)
    if not s:
        problems.append(f"{key}: in the app but not on the server")
        continue
    if len(s["rules"]) != card["presets"]:
        problems.append(f'{key}: app card promises {card["presets"]} rules, server has {len(s["rules"])}')
    rules = [{
        "n": i,
        "text": r["text"],
        "sha": hashlib.sha256(r["text"].encode()).hexdigest()[:10],
        "enforced": _checked(r["constraints"]),
        "constraints": r["constraints"],
    } for i, r in enumerate(s["rules"], start=1)]
    doc = {"key": key, "name": card["name"], "tagline": card["tagline"], "presets": card["presets"],
           "info": card.get("info"), "maxComplexity": s["maxComplexity"], "palette": s["palette"],
           "rules": rules, "provenance": prov}
    path = os.path.join(OUT, key + ".json")
    new = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
    # leave the file untouched when only the provenance commit moved, so a
    # guide's "updated" date changes only when its rules did
    if os.path.exists(path):
        old = json.load(open(path, encoding="utf-8"))
        if {k: v for k, v in old.items() if k != "provenance"} == {k: v for k, v in doc.items() if k != "provenance"}:
            continue
    open(path, "w", encoding="utf-8").write(new)
    print("wrote", os.path.relpath(path, ROOT))

_phrases = list(BAN_PHRASES) + [a for also in BAN_PHRASES.values() for a in also]
_terms = {b["phrase"]: b["terms"] for b in json.loads(run(["node", "-e", BANS_JS, json.dumps(_phrases)], SERVER))}
bans = []
for phrase, also in BAN_PHRASES.items():
    for a in also:
        if set(_terms[a]) != set(_terms[phrase]):
            problems.append(f'"{a}" no longer checks the same words as "{phrase}"')
    bans.append({"phrase": phrase, "also": also, "terms": _terms[phrase]})
bans_path = os.path.join(ROOT, "data", "generated", "bans.json")
bans_new = json.dumps({"bans": bans}, indent=1, ensure_ascii=False) + "\n"
if not os.path.exists(bans_path) or open(bans_path, encoding="utf-8").read() != bans_new:
    open(bans_path, "w", encoding="utf-8").write(bans_new)
    print("wrote", os.path.relpath(bans_path, ROOT))
for b in bans:
    if not b["terms"]:
        problems.append(f'"{b["phrase"]}" no longer compiles to a ban')

for key in server:
    if key not in {c["key"] for c in app}:
        problems.append(f"{key}: on the server but not in the app")
if len(app) != 12:
    problems.append(f"expected 12 profiles, found {len(app)}")
if problems:
    sys.exit("PRODUCT DATA PROBLEMS:\n  " + "\n  ".join(problems))
total = sum(len(v["rules"]) for v in server.values())
enforced = sum(1 for v in server.values() for r in v["rules"] if _checked(r["constraints"]))
print(f"12 profiles, {total} rules, {enforced} enforced in code | server {prov['server']} app {prov['app']}")
