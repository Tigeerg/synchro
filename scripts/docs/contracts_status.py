"""Regenerate the contract status table in docs/06-contracts/README.md.

Usage (from repo root): python scripts/docs/contracts_status.py
"""
import glob
import io
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DIR = os.path.join(ROOT, "docs", "06-contracts")
README = os.path.join(DIR, "README.md")
START = "<!-- AUTO-GENERATED:contracts START -->"
END = "<!-- AUTO-GENERATED:contracts END -->"


def classify(path):
    text = io.open(path, encoding="utf-8").read()
    head = "\n".join(text.splitlines()[:20])
    m = re.search(r"Статус[^\n]*", head)
    line = m.group(0) if m else ""
    low = line.lower()
    if "черновик" in low:
        status = "черновик"
    elif "реализован" in low or "принят" in low or "выполнен" in low:
        status = "реализовано"
    elif "заморож" in low:
        status = "заморожен"
    else:
        status = "—"
    return status


def main():
    rows = []
    for path in sorted(glob.glob(os.path.join(DIR, "*.md"))):
        name = os.path.basename(path)
        if name == "README.md":
            continue
        rows.append((name, classify(path)))
    table = ["| Контракт | Статус |", "|---|---|"]
    for name, status in rows:
        table.append(f"| `{name}` | {status} |")
    block = "\n".join(table)

    text = io.open(README, encoding="utf-8").read()
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
    new = START + "\n" + block + "\n" + END
    if not pattern.search(text):
        print("markers not found in README")
        return
    text = pattern.sub(new, text)
    io.open(README, "w", encoding="utf-8", newline="").write(text)
    print("contracts:", len(rows))


if __name__ == "__main__":
    main()
