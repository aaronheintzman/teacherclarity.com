#!/usr/bin/env python3
"""IndexNow notifier. Submits canonical URLs of public HTML pages that were added,
changed or deleted between two git commits. Standard library only.

  python scripts/indexnow.py --before SHA --after SHA   # changed pages
  python scripts/indexnow.py --previous-deployment      # GitHub Actions: find SHA of prior production deploy
  python scripts/indexnow.py --all                      # every URL in sitemap.xml (initial seeding)
  add --dry-run to print without sending.

The key file (<key>.txt in the site root, content = key) is public by IndexNow design.
Submitting is a notification only; it does not guarantee crawling or indexing.
"""
import argparse, glob, json, os, re, subprocess, sys, urllib.request, urllib.error
ENDPOINT = "https://api.indexnow.org/indexnow"
EXCLUDE = {"404.html"}

def git(*a):
    return subprocess.run(["git", *a], capture_output=True, text=True, encoding="utf-8").stdout

def find_key():
    for f in glob.glob("*.txt"):
        n = os.path.basename(f)[:-4]
        if re.fullmatch(r"[0-9a-f]{32}", n) and open(f).read().strip() == n:
            return n
    sys.exit("No IndexNow key file (<32-hex>.txt) found in site root")

def canon(html):
    if re.search(r'<meta[^>]+name=["\']robots["\'][^>]*noindex', html, re.I):
        return None
    m = re.search(r'<link[^>]+rel=["\']canonical["\'][^>]*href=["\']([^"\']+)', html, re.I)
    return m.group(1) if m else None

def changed(before, after):
    out = {}
    for line in git("diff", "--name-status", "--no-renames", f"{before}..{after}").splitlines():
        st, path = line.split("\t", 1)
        if not path.endswith(".html") or os.path.basename(path) in EXCLUDE:
            continue
        if st == "D":
            html = git("show", f"{before}:{path}")
        else:
            html = git("show", f"{after}:{path}")
        u = canon(html)
        if u:
            out[u] = {"A": "added", "M": "updated", "D": "deleted"}.get(st[0], st)
    return out

def previous_deployment():
    tok, repo, cur = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_SHA", "")
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/deployments?environment=Production&per_page=10",
              headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"})
        for d in json.load(urllib.request.urlopen(req, timeout=30)):
            if d["sha"] != cur:
                return d["sha"]
    except Exception as e:
        print("previous deployment lookup failed:", e)
    return None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--before"); ap.add_argument("--after", default="HEAD")
    ap.add_argument("--previous-deployment", action="store_true")
    ap.add_argument("--all", action="store_true"); ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    key = find_key()
    if a.all:
        urls = {u: "sitemap" for u in re.findall(r"<loc>([^<]+)</loc>", open("sitemap.xml", encoding="utf-8").read())}
    else:
        before = a.before or (previous_deployment() if a.previous_deployment else None) or git("rev-parse", f"{a.after}~1").strip()
        print(f"diff {before[:8]}..{a.after[:8]}")
        urls = changed(before, a.after)
    if not urls:
        print("No meaningful public page changes; nothing to submit."); return 0
    host = re.match(r"https?://([^/]+)", next(iter(urls))).group(1)
    payload = {"host": host, "key": key, "keyLocation": f"https://{host}/{key}.txt", "urlList": list(urls)}
    lines = [f"- {u} ({k})" for u, k in urls.items()]
    print("Submitting:\n" + "\n".join(lines))
    status = "dry-run"
    rc = 0
    if not a.dry_run:
        req = urllib.request.Request(ENDPOINT, data=json.dumps(payload).encode(), method="POST",
              headers={"Content-Type": "application/json; charset=utf-8"})
        try:
            status = str(urllib.request.urlopen(req, timeout=30).status)
        except urllib.error.HTTPError as e:
            status, rc = f"HTTP {e.code} {e.read()[:200]!r}", 1
        except Exception as e:
            status, rc = f"error {e}", 1
        print("IndexNow response:", status)
    s = os.environ.get("GITHUB_STEP_SUMMARY")
    if s:
        with open(s, "a", encoding="utf-8") as f:
            f.write(f"### IndexNow {host}\nResult: **{status}**\n" + "\n".join(lines) + "\n")
    return rc

sys.exit(main())
