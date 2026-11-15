"""Check relative links and images in docs/*.md.

Usage (from repo root): python scripts/docs/check_links.py
Exit code 0 if no broken links.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOCS = os.path.join(ROOT, "docs")
LINK = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
SKIP = ("http://", "https://", "mailto:", "#", "tel:")


def walk():
    for root, _, files in os.walk(DOCS):
        for f in files:
            if f.endswith(".md"):
                yield os.path.join(root, f)


def broken_in(path):
    text = open(path, encoding="utf-8", errors="ignore").read()
    # strip fenced code blocks and inline code (examples must not be treated as links)
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"`[^`]*`", "", text)
    base = os.path.dirname(path)
    bad = []
    for m in LINK.finditer(text):
        target = m.group(1).strip()
        if target.startswith(SKIP):
            continue
        target = target.split("#", 1)[0].strip()
        if not target:
            continue
        resolved = os.path.normpath(os.path.join(base, target))
        if not os.path.exists(resolved):
            bad.append(target)
    return bad


def main():
    total = 0
    for path in walk():
        bad = broken_in(path)
        if bad:
            total += len(bad)
            rel = os.path.relpath(path, ROOT)
            for b in bad:
                print(f"{rel}: broken -> {b}")
    print("Broken links:", total)
    sys.exit(0 if total == 0 else 1)


if __name__ == "__main__":
    main()
