#!/usr/bin/env python3
"""Turn an outreach batch (outreach/batch-N.md) into a one-page send sheet.

The sheet is a local file for the founder, never deployed. Each note becomes a
card with the right first button (open the contact form, or open an email
draft), copy buttons for the subject and the message, and a "sent" tick that
is remembered in the browser.

Batch format, one note per section, sections split by a line of three dashes:

    ## 3. Who it is for
    **To:** an email address, or "contact form at https://..."
    **Subject:** the subject line
    **Hold:** optional, shown as a warning and the card is greyed until ticked
    **Note:** optional, shown above the message

    The message body, up to the next "---".

A section without both **To:** and **Subject:** is treated as notes and skipped.

Run:  .venv/bin/python tools/outreach_sheet.py outreach/batch-2.md
"""
import html, os, re, sys
from urllib.parse import quote

if len(sys.argv) != 2:
    sys.exit(__doc__)
src = sys.argv[1]
name = os.path.splitext(os.path.basename(src))[0]            # batch-2
out = os.path.join(os.path.dirname(src), f"send-{name}.html")
text = open(src, encoding="utf-8").read()

FIELD = re.compile(r"^\*\*(To|Subject|Hold|Note):\*\*\s*(.*)$")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL = re.compile(r"https?://[^\s)]+")


def unwrap(lines):
    """Join hard-wrapped lines into paragraphs; keep the signature's line breaks."""
    paras, cur = [], []
    for ln in lines + [""]:
        if ln.strip():
            cur.append(ln.strip())
            continue
        if cur:
            short = all(len(x) < 48 for x in cur)       # signature block
            if short:
                paras.append("\n".join(cur))
            else:                                       # bullets and bare links keep their own line
                out = cur[0]
                for x in cur[1:]:
                    out += ("\n" if x.startswith(("- ", "http")) else " ") + x
                paras.append(out)
            cur = []
    return "\n\n".join(paras)


cards, intro = [], ""
for sec in re.split(r"\n---+\n", text):
    lines = sec.strip().split("\n")
    head = next((l for l in lines if l.startswith("## ")), None)
    fields, body, seen_field = {}, [], False
    for l in lines:
        m = FIELD.match(l)
        if m:
            fields[m.group(1)] = m.group(2).strip()
            seen_field = True
        elif l.startswith("#"):
            continue
        elif seen_field or not head:
            body.append(l)
    if not head or "To" not in fields or "Subject" not in fields:
        if lines and lines[0].startswith("# ") and not intro:
            intro = lines[0][2:].strip()
        continue
    cards.append({"title": head[3:].strip(), "msg": unwrap(body), **fields})

if not cards:
    sys.exit(f"{src}: no notes found (each needs **To:** and **Subject:**)")

e = html.escape
parts = []
for i, c in enumerate(cards, start=1):
    cid = "c%d" % i
    mail, url = EMAIL.search(c["To"]), URL.search(c["To"])
    if mail and "form" not in c["To"].lower():
        href = "mailto:%s?subject=%s&body=%s" % (mail.group(0), quote(c["Subject"]), quote(c["msg"]))
        first = f'<a class="b" href="{e(href)}">Open email draft</a>'
    elif url:
        first = f'<a class="b" target="_blank" rel="noopener" href="{e(url.group(0))}">Open the page</a>'
    else:
        first = ""
    hold = f'<p class="hold">Hold: {e(c["Hold"])}</p>' if c.get("Hold") else ""
    note = f'<p class="note">{e(c["Note"])}</p>' if c.get("Note") else ""
    parts.append(
        f'<div class="c{" held" if c.get("Hold") else ""}" id="{cid}"><h2>{e(c["title"])}</h2>'
        f'<div class="to">{e(c["To"])}<br><b>Subject:</b> {e(c["Subject"])}</div>{hold}{note}'
        f'{first}<button class="s" data-t="{e(c["Subject"])}">Copy subject</button>'
        f'<button class="s" data-t="{e(c["msg"])}">Copy message</button>'
        f'<label><input type="checkbox" data-k="{cid}"> sent</label><pre>{e(c["msg"])}</pre></div>')

held = sum(1 for c in cards if c.get("Hold"))
page = f"""<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex"><title>HappySpoon outreach: {e(name)}</title>
<style>body{{font:16px/1.5 -apple-system,sans-serif;background:#F4F0E6;color:#16352C;max-width:820px;margin:32px auto;padding:0 20px}}
h1{{font-size:26px}}.c{{background:#fff;border-radius:16px;padding:20px 22px;margin:18px 0}}.c.done{{opacity:.45}}
h2{{font-size:19px;margin:0 0 6px}}.to{{color:#5B6B62;font-size:14px;margin-bottom:10px;overflow-wrap:anywhere}}
.hold{{background:#FCE9C8;border-radius:10px;padding:8px 12px;font-size:14px;margin:8px 0}}.note{{font-size:14px;color:#5B6B62;margin:8px 0}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.55 -apple-system,sans-serif;background:#F4F0E6;border-radius:10px;padding:14px;max-height:220px;overflow:auto}}
button,a.b{{font:600 14px -apple-system,sans-serif;background:#0E3B31;color:#F4F0E6;border:0;border-radius:10px;padding:9px 14px;margin:4px 6px 4px 0;cursor:pointer;text-decoration:none;display:inline-block}}
button.s{{background:#B9EA6E;color:#0E3B31}}label{{font-size:14px;margin-left:6px}}#n{{color:#5B6B62}}</style>
<h1>{e(intro or name)}</h1>
<p>For each one: open the page or the email draft, paste, send, then tick it off. <span id="n"></span></p>
{chr(10).join(parts)}
<script>
"""
SCRIPT = """(function () {
  var ns = 'hs-' + location.pathname.split('/').pop() + '-';
  var boxes = document.querySelectorAll('input[data-k]');
  function count() {
    var done = 0;
    boxes.forEach(function (i) { if (i.checked) done++; });
    var n = document.getElementById('n');
    if (n) n.textContent = done + ' of ' + boxes.length + ' sent.';
  }
  document.querySelectorAll('button[data-t]').forEach(function (b) {
    b.onclick = function () {
      navigator.clipboard.writeText(b.dataset.t);
      var o = b.textContent;
      b.textContent = 'Copied';
      setTimeout(function () { b.textContent = o; }, 1200);
    };
  });
  boxes.forEach(function (i) {
    var k = ns + i.dataset.k;
    try { i.checked = localStorage.getItem(k) === '1'; } catch (e) {}
    function paint() { document.getElementById(i.dataset.k).classList.toggle('done', i.checked); count(); }
    paint();
    i.onchange = function () { try { localStorage.setItem(k, i.checked ? '1' : '0'); } catch (e) {} paint(); };
  });
})();
"""
open(out, "w", encoding="utf-8").write(page + SCRIPT + "</script>\n")
print(f"wrote {out}: {len(cards)} notes" + (f", {held} on hold" if held else ""))
