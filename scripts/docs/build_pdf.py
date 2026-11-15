"""Build docs/pdf/<out>.pdf from a markdown file under docs/ (inline SVG).

Usage (from repo root):
    python scripts/docs/build_pdf.py business-model
    python scripts/docs/build_pdf.py design/presets-and-team presets-and-team

Env:
    EDGE  path to a Chromium/Edge binary (optional)
"""
import html
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOCS = os.path.join(ROOT, "docs")
EDGE = os.environ.get(
    "EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
)


def make_img(md_dir):
    def _img(m):
        alt, src = m.group(1), m.group(2)
        if src.startswith("http"):
            return f'<img alt="{alt}" src="{src}">'
        path = os.path.normpath(os.path.join(md_dir, src))
        if src.endswith(".svg") and os.path.exists(path):
            svg = open(path, "r", encoding="utf-8").read()
            svg = re.sub(r"<\?xml[^>]*\?>", "", svg).strip()
            return f'<figure class="diagram">{svg}</figure>'
        return f'<img alt="{alt}" src="{src}">'
    return _img


def inline(text, img):
    text = html.escape(text, quote=False)
    text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", img, text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    return text.replace("&lt;sub&gt;", "<sub>").replace("&lt;/sub&gt;", "</sub>")


def join_list_continuations(md):
    out, prev_item = [], False
    for raw in md.split("\n"):
        is_item = re.match(r"^\s*(?:[-*]|\d+\.)\s+\S", raw) is not None
        if is_item:
            out.append(raw.rstrip()); prev_item = True; continue
        if prev_item and raw.strip() and raw[:1] in (" ", "\t"):
            out[-1] += " " + raw.strip(); continue
        if not raw.strip() or not raw[:1].isspace():
            prev_item = False
        out.append(raw.rstrip())
    return "\n".join(out)


def convert(md, img):
    md = join_list_continuations(md)
    lines = md.split("\n")
    out, para = [], []
    i, n = 0, len(lines)
    in_ul = in_ol = in_bq = in_table = False

    def flush_para():
        nonlocal para
        if para:
            out.append("<p>" + inline(" ".join(para).strip(), img) + "</p>")
            para = []

    def close_inline():
        nonlocal in_ul, in_ol, in_bq, in_table
        if in_ul: out.append("</ul>"); in_ul = False
        if in_ol: out.append("</ol>"); in_ol = False
        if in_bq: out.append("</blockquote>"); in_bq = False
        if in_table: out.append("</table>"); in_table = False

    while i < n:
        s = lines[i].strip()
        nxt = lines[i + 1] if i + 1 < n else ""
        if s.startswith(">"):
            flush_para(); close_inline()
            if not in_bq: out.append("<blockquote>"); in_bq = True
            c = s[1:].lstrip()
            if c: out.append("<p>" + inline(c, img) + "</p>")
            i += 1; continue
        else:
            if in_bq: out.append("</blockquote>"); in_bq = False
        if re.fullmatch(r"-{3,}", s):
            flush_para(); close_inline(); out.append("<hr>"); i += 1; continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            flush_para(); close_inline()
            lv = len(m.group(1))
            out.append(f"<h{lv}>" + inline(m.group(2), img) + f"</h{lv}>")
            i += 1; continue
        if "|" in s and "|" in nxt and re.fullmatch(r"\s*\|?[\s:|-]+\|?\s*", nxt):
            flush_para(); close_inline()
            if not in_table: out.append("<table>"); in_table = True
            cells = [c.strip() for c in s.strip("|").split("|")]
            out.append("<tr>" + "".join("<th>" + inline(c, img) + "</th>" for c in cells) + "</tr>")
            i += 2
            while i < n and "|" in lines[i] and lines[i].strip():
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                out.append("<tr>" + "".join("<td>" + inline(c, img) + "</td>" for c in cells) + "</tr>")
                i += 1
            out.append("</table>"); in_table = False; continue
        else:
            if in_table: out.append("</table>"); in_table = False
        m = re.match(r"^[-*]\s+(.*)$", s)
        if m:
            flush_para()
            if in_ol: out.append("</ol>"); in_ol = False
            if not in_ul: out.append("<ul>"); in_ul = True
            out.append("<li>" + inline(m.group(1), img) + "</li>"); i += 1; continue
        else:
            if in_ul: out.append("</ul>"); in_ul = False
        m = re.match(r"^\d+\.\s+(.*)$", s)
        if m:
            flush_para()
            if not in_ol: out.append("<ol>"); in_ol = True
            out.append("<li>" + inline(m.group(1), img) + "</li>"); i += 1; continue
        else:
            if in_ol: out.append("</ol>"); in_ol = False
        if not s:
            flush_para(); close_inline(); i += 1; continue
        para.append(s); i += 1
    flush_para(); close_inline()
    return "\n".join(out)


CSS = """
@page { size: A4; margin: 15mm 14mm; }
body { font-family: 'Segoe UI','Inter',Arial,sans-serif; color:#1f2937; font-size:11pt; line-height:1.5; }
h1 { font-size:21pt; color:#0f172a; margin:0 0 6px; }
h2 { font-size:15pt; color:#0f4c81; margin:22px 0 8px; padding-bottom:4px; border-bottom:2px solid #e2e8f0; page-break-after:avoid; }
h3 { font-size:12pt; color:#1e3a5f; margin:14px 0 4px; page-break-after:avoid; }
p { margin:7px 0; } ul,ol { margin:5px 0 9px; padding-left:22px; }
blockquote { margin:10px 0; padding:9px 13px; background:#f1f6fd; border-left:4px solid #93c5fd; border-radius:6px; color:#1e3a5f; font-size:10pt; }
code { background:#eef2f7; padding:1px 5px; border-radius:4px; font-family:Consolas,monospace; font-size:9pt; color:#b91c1c; }
a { color:#1d4ed8; text-decoration:none; }
table { border-collapse:collapse; width:100%; margin:10px 0; font-size:9pt; page-break-inside:avoid; }
th,td { border:1px solid #dbe2ea; padding:5px 8px; text-align:left; vertical-align:top; }
th { background:#eef4fb; font-weight:600; } tr:nth-child(even) td { background:#f8fafc; }
figure.diagram { margin:12px 0 16px; padding:8px; border:1px solid #e5eaf0; border-radius:10px; page-break-inside:avoid; text-align:center; }
figure.diagram svg { max-width:100%; height:auto; }
"""


def main():
    if len(sys.argv) < 2:
        print("usage: python scripts/docs/build_pdf.py <md-relative-to-docs> [out-name]")
        sys.exit(1)
    md_rel = sys.argv[1]
    out_name = sys.argv[2] if len(sys.argv) > 2 else os.path.splitext(os.path.basename(md_rel))[0]
    md_path = os.path.join(DOCS, md_rel)
    if not md_path.endswith(".md"):
        md_path += ".md"
    if not os.path.exists(md_path):
        print("not found:", md_path); sys.exit(2)
    md_dir = os.path.dirname(md_path)
    pdf_path = os.path.join(DOCS, "pdf", out_name + ".pdf")
    html_path = os.path.join(DOCS, "_" + out_name + ".build.html")

    body = convert(open(md_path, encoding="utf-8").read(), make_img(md_dir))
    doc = ('<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8">'
           f'<title>Synchro — {out_name}</title><style>{CSS}</style></head><body>{body}</body></html>')
    open(html_path, "w", encoding="utf-8").write(doc)

    if not os.path.exists(EDGE):
        print("EDGE not found:", EDGE); sys.exit(1)
    os.makedirs(os.path.dirname(pdf_path), exist_ok=True)
    try:
        os.remove(pdf_path)
    except OSError:
        pass
    url = "file:///" + html_path.replace("\\", "/").replace(" ", "%20")
    cmd = [EDGE, "--headless=new", "--disable-gpu", "--no-sandbox",
           "--user-data-dir=" + os.path.join(DOCS, "_edge_profile"),
           "--print-to-pdf=" + pdf_path, "--no-pdf-header-footer", url]
    r = subprocess.run(cmd, capture_output=True, text=True)
    ok = os.path.exists(pdf_path)
    size = os.path.getsize(pdf_path) if ok else 0
    print("edge rc:", r.returncode, "| pdf:", ok, "size:", size)
    sys.exit(0 if ok and size > 20000 else 2)


if __name__ == "__main__":
    main()
