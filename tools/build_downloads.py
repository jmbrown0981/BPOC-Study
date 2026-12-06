#!/usr/bin/env python3
"""
build_downloads.py

Builds downloads/index.json, the file list the Downloads page (downloads.html) reads.
GitHub Pages can't list a folder's contents, so run this after adding, moving, or
removing anything under downloads/:

    python tools/build_downloads.py

Folder structure is up to you. Each subfolder of downloads/ becomes a section on the page,
and nested subfolders become subsections, so you can start flat and add folders later.
Folder names are shown as typed, with dashes and underscores turned into spaces
(e.g. "Crash-Reports" -> "Crash Reports"). Files and folders starting with "." or "_" are skipped.

Optional details go in downloads/_about.json, keyed by path relative to downloads/:

    {
      "cr100-v29.pdf": {
        "title": "CR-100 Instructions to Police for Reporting Crashes (v29)",
        "description": "TxDOT's full instructions for completing the crash report.",
        "source": "https://www.txdot.gov/..."
      },
      "Crash-Reports": {"description": "Shown under the folder's heading."}
    }

Without an entry, a file's title comes from its filename. The script prints any _about.json
entries that no longer match a file, so renamed files don't silently lose their details.
"""
from pathlib import Path
from datetime import datetime, timezone
import json, re, sys

ROOT = Path(__file__).resolve().parent.parent
DL = ROOT / "downloads"
OUT = DL / "index.json"
ABOUT = DL / "_about.json"
SKIP = {"index.json"}


def pretty(name):
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", name)
    return re.sub(r"[-_]+", " ", stem).strip()


def walk(folder, about, used):
    rel = folder.relative_to(DL).as_posix()
    node = {"name": pretty(folder.name) if rel != "." else "", "path": "" if rel == "." else rel, "files": [], "folders": []}
    info = about.get(node["path"], {})
    if info.get("description"):
        node["description"] = info["description"]
        used.add(node["path"])
    for p in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if p.name.startswith((".", "_")) or p.name in SKIP:
            continue
        if p.is_dir():
            child = walk(p, about, used)
            if child["files"] or child["folders"]:
                node["folders"].append(child)
            continue
        r = p.relative_to(DL).as_posix()
        meta = about.get(r, {})
        if meta:
            used.add(r)
        st = p.stat()
        f = {"path": r, "file": p.name, "title": meta.get("title") or pretty(p.name),
             "ext": p.suffix.lstrip(".").lower(), "size": st.st_size,
             "updated": datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%d")}
        for k in ("description", "source"):
            if meta.get(k):
                f[k] = meta[k]
        node["files"].append(f)
    return node


def count(node):
    return len(node["files"]) + sum(count(c) for c in node["folders"])


def main():
    if not DL.is_dir():
        sys.exit("No downloads/ folder at the site root.")
    about = json.loads(ABOUT.read_text(encoding="utf-8")) if ABOUT.exists() else {}
    used = set()
    tree = walk(DL, about, used)
    big = []
    def scan(n):
        for f in n["files"]:
            if f["size"] > 50 * 1024 * 1024:
                big.append(f["path"])
        for c in n["folders"]:
            scan(c)
    scan(tree)
    data = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "root": tree}
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {OUT.relative_to(ROOT)}: {count(tree)} file(s) in {len(tree['folders'])} top-level folder(s).")
    for k in sorted(set(about) - used):
        print(f"  note: _about.json entry '{k}' doesn't match any file or folder")
    for p in big:
        print(f"  WARNING: {p} is over 50 MB; GitHub blocks files over 100 MB. Consider a GitHub Release asset.")


if __name__ == "__main__":
    main()
