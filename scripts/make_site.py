"""Builds the public website (https://omnipointer.mlife.ai) from website/ and the latest GitHub release.

The download buttons and the install scripts fetch the files from the release itself, so GitHub counts every
download; the page shows those counts (site.js asks the GitHub API). The install scripts are baked from
installers/ for this site, and downloads/manifest.json lists every file with its size and SHA-256.
scripts/deploy-cloudflare.ps1 runs it and uploads the result.

    python scripts/make_site.py --repo OWNER/NAME --site-url https://omnipointer.mlife.ai --release-json rel.json --out _site

The release JSON is GitHub's answer to GET /repos/OWNER/NAME/releases/latest ("{}" when there's no release yet).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ("install-windows.ps1", "setup-android.ps1", "install-macos.sh", "install-macos-app.sh", "install-linux.sh")
NEEDS = {"install-macos.sh": ".whl", "install-linux.sh": ".whl", "install-macos-app.sh": "OmniPointer-macOS.dmg"}


def bake(template: str, site_url: str, files_url: str, wheel: str) -> str:
    return (template.replace("__BASE_URL__", site_url).replace("__FILES_URL__", files_url)
            .replace("__WHEEL__", wheel))


def remove_tree(path: Path) -> None:
    """Deletes an earlier build. Folders copied from OneDrive keep its read-only flag, which stops rmtree on Windows."""
    def writable_then_retry(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=writable_then_retry)
    else:
        shutil.rmtree(path, onerror=writable_then_retry)


def build(repo: str, site_url: str, release: dict, out: Path) -> dict:
    site_url = site_url.rstrip("/")
    if out.exists():
        remove_tree(out)
    shutil.copytree(ROOT / "website", out, ignore=shutil.ignore_patterns("downloads"))
    downloads = out / "downloads"
    downloads.mkdir()

    stamp = hashlib.sha256((out / "style.css").read_bytes() + (out / "site.js").read_bytes()).hexdigest()[:12]
    for name in ("index.html", "404.html", "privacy.html", "help.html"):
        page = out / name
        if page.exists():
            page.write_text(page.read_text(encoding="utf-8").replace("__ASSET_VERSION__", stamp), encoding="utf-8")

    files = []
    tag = release.get("tag_name") or ""
    assets = [a for a in release.get("assets") or []
              if a.get("state", "uploaded") == "uploaded" and a["name"] not in (*SCRIPTS, "manifest.json")]
    for a in assets:
        entry = {"name": a["name"], "size": a["size"], "url": a["browser_download_url"]}
        digest = a.get("digest") or ""
        if digest.startswith("sha256:"):
            entry["sha256"] = digest.split(":", 1)[1]
        files.append(entry)

    wheel = next((a["name"] for a in assets if a["name"].endswith(".whl")), "")
    if tag:
        files_url = f"https://github.com/{repo}/releases/download/{tag}"
        for name in SCRIPTS:
            if name in NEEDS and not any(a["name"].endswith(NEEDS[name]) for a in assets):
                continue   # it installs a file this release doesn't have
            text = bake((ROOT / "installers" / name).read_text(encoding="utf-8"), site_url, files_url, wheel)
            if name.endswith(".sh"):
                text = text.replace("\r\n", "\n")
            data = text.encode("utf-8")
            (downloads / name).write_bytes(data)
            files.append({"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})

    manifest = {
        "version": tag[1:] if tag.startswith("v") else tag,
        "built": release.get("published_at") or datetime.now(timezone.utc).isoformat(),
        "repo": repo,
        "files": sorted(files, key=lambda f: f["name"].lower()),
    }
    (downloads / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    # Keep the old direct links working on Pages. NAS builds still host their own files.
    redirects = "".join(f"/downloads/{f['name']} {f['url']} 302\n" for f in files if f.get("url"))
    (out / "_redirects").write_text(redirects, encoding="utf-8")
    headers = (ROOT / "scripts" / "pages-headers.txt").read_text(encoding="utf-8")
    for name in SCRIPTS:
        headers += f"\n/downloads/{name}\n  Content-Type: text/plain; charset=utf-8\n"
    (out / "_headers").write_text(headers, encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="OWNER/NAME of the public repository")
    ap.add_argument("--site-url", required=True, help="where the site is served, e.g. https://omnipointer.mlife.ai")
    ap.add_argument("--release-json", required=True, help="file with the latest release, as the GitHub API returns it")
    ap.add_argument("--out", default="_site")
    args = ap.parse_args(argv)
    text = Path(args.release_json).read_text(encoding="utf-8-sig").strip() or "{}"
    release = json.loads(text)
    if "tag_name" not in release:
        release = {}   # no release yet (the API answered "Not Found")
    manifest = build(args.repo, args.site_url, release, Path(args.out))
    print(f"Built {args.out} for {manifest['version'] or '(no release yet)'}: {len(manifest['files'])} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
