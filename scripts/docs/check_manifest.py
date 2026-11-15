"""Validate docs/MANIFEST.yaml: paths exist, required fields present, routing sources exist.

Usage (from repo root): python scripts/docs/check_manifest.py
Requires PyYAML (use backend venv: backend/.venv/Scripts/python.exe).
Exit code 0 if valid.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MANIFEST = os.path.join(ROOT, "docs", "MANIFEST.yaml")
REQUIRED = ("id", "path", "title", "audience", "status", "owner")

try:
    import yaml
except ImportError:
    print("PyYAML missing. Run with backend/.venv/Scripts/python.exe")
    sys.exit(2)


def main():
    data = yaml.safe_load(open(MANIFEST, encoding="utf-8"))
    issues = []
    ids = set()
    for doc in data.get("docs", []):
        for field in REQUIRED:
            if field not in doc or doc[field] in (None, "", []):
                issues.append(f"{doc.get('path', '?')}: missing field '{field}'")
        p = doc.get("path", "")
        if p and not os.path.exists(os.path.join(ROOT, p)):
            issues.append(f"path missing: {p}")
        if doc.get("id") in ids:
            issues.append(f"duplicate id: {doc.get('id')}")
        ids.add(doc.get("id"))

    for route in data.get("routing", []):
        for src in route.get("sources", []):
            if not os.path.exists(os.path.join(ROOT, src)):
                issues.append(f"routing source missing: {src}")
        for doc_id in route.get("docs", []):
            if doc_id not in ids:
                issues.append(f"routing references unknown doc id: {doc_id}")

    for issue in issues:
        print("ISSUE:", issue)
    print("Manifest issues:", len(issues))
    sys.exit(0 if not issues else 1)


if __name__ == "__main__":
    main()
