"""Check Wago for a newer Nova Instance Tracker than the one this fork is based on.

  python tools/check_update.py                    check, and write a patch if there is an update
  python tools/check_update.py --base 2.36        compare against another base version
  python tools/check_update.py --mark-merged 2.39 record that 2.39 has been merged

The patch holds what changed upstream between the base version and the newest one,
with names already converted to this fork's "_xd" names. Nothing in the addon is changed.
"""
import argparse
import difflib
import html
import io
import json
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = "https://addons.wago.io/addons/nova-instance-tracker/versions?stability=stable&page={}"
HOST = "https://addons.wago.io/"
NAME = "NovaInstanceTracker"
TOOLS = Path(__file__).resolve().parent
BASE_FILE = TOOLS / "upstream_version.txt"
OUT = TOOLS / ".upstream"
TEXT = {".lua", ".toc", ".xml", ".txt"}


def fetch(url):
    if not url.startswith(HOST):
        sys.exit(f"Unexpected download address: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def version_key(v):
    return tuple(int(n) for n in re.findall(r"\d+", v))


def releases_since(base):
    """Newest-first releases, down to and including the base version."""
    found, page, last = [], 1, 1
    while page <= last:
        text = fetch(URL.format(page)).decode("utf-8")
        m = re.search(r'<script data-page="app" type="application/json">(.*?)</script>', text, re.S)
        if not m:
            sys.exit("Could not read the Wago page, its layout may have changed.")
        data = json.loads(m[1])["props"]["releases"]
        last = data["last_page"]
        for r in data["data"]:
            r["version"] = re.sub(r"^.*?v?(?=\d)", "", r["label"])
            found.append(r)
            if version_key(r["version"]) <= version_key(base):
                return found
        page += 1
    return found


def load(release):
    """Files of a release, with names converted to the fork's."""
    files = {}
    with zipfile.ZipFile(io.BytesIO(fetch(release["download_link"]))) as z:
        for n in z.namelist():
            if n.endswith("/") or not n.startswith(NAME + "/"):
                continue
            path, raw = n[len(NAME) + 1:], z.read(n)
            if Path(path).suffix.lower() in TEXT:
                raw = raw.replace(NAME.encode(), (NAME + "_xd").encode())
                raw = raw.replace(b"## Title: Nova Instance Tracker", b"## Title: Nova Instance Tracker_xd")
                if "/" not in path:
                    path = path.replace(NAME, NAME + "_xd")
            files[path] = raw
    return files


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--base")
    ap.add_argument("--mark-merged", metavar="VERSION")
    args = ap.parse_args()
    if args.mark_merged:
        BASE_FILE.write_text(args.mark_merged + "\n")
        print(f"Base version is now {args.mark_merged}")
        return
    base = args.base or BASE_FILE.read_text().strip()
    rel = releases_since(base)
    newest = max(rel, key=lambda r: version_key(r["version"]))
    if version_key(newest["version"]) <= version_key(base):
        print(f"Up to date: newest stable version is {newest['version']}, fork is based on {base}.")
        return
    print(f"UPDATE AVAILABLE: {base} -> {newest['version']}\n")
    for r in rel:
        if version_key(r["version"]) > version_key(base):
            print(f"--- {r['version']} ({r['created_at'][:10]}) ---")
            print(html.unescape(r["changelog"] or "(no changelog)").replace("\r", ""), "\n")
    old_rel = next((r for r in rel if version_key(r["version"]) == version_key(base)), None)
    if not old_rel:
        sys.exit(f"Version {base} is no longer on Wago, so no patch could be made.")

    old, new = load(old_rel), load(newest)
    patch, summary = [], []
    for p in sorted(old.keys() | new.keys()):
        a, b = old.get(p), new.get(p)
        if a == b:
            continue
        kind = "added" if a is None else "removed" if b is None else "changed"
        if Path(p).suffix.lower() not in TEXT:
            summary.append(f"  {kind:8}{p} (binary, not in patch)")
            continue
        # Split on \n only, so the \r of CRLF files is kept and the patch applies.
        diff = list(difflib.unified_diff(split(a), split(b), "/dev/null" if a is None else "a/" + p,
                                         "/dev/null" if b is None else "b/" + p))
        plus = sum(l[0] == "+" for l in diff[2:])
        minus = sum(l[0] == "-" for l in diff[2:])
        summary.append(f"  {kind:8}{p} (+{plus} -{minus})")
        for l in diff:
            patch.append(l if l.endswith("\n") else l + "\n\\ No newline at end of file\n")
    OUT.mkdir(exist_ok=True)
    out = OUT / f"{base}_to_{newest['version']}.patch"
    out.write_bytes("".join(patch).encode("utf-8", "surrogateescape"))
    print("Files changed upstream:")
    print("\n".join(summary) or "  none")
    print(f"\nPatch: {out}")
    print("Review it, then apply with: git apply --reject <patch>")
    print(f"Once merged: python tools/check_update.py --mark-merged {newest['version']}")


def split(raw):
    text = (raw or b"").decode("utf-8", "surrogateescape")
    return re.findall(r"[^\n]*\n|[^\n]+", text)


if __name__ == "__main__":
    main()
