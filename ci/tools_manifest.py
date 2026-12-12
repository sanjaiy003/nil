"""Release step: list the helper tools every Nil should have, with exact download addresses and checksums.

Android's adb comes straight from Google, smartmontools and the iPhone tools for Windows from their
official GitHub releases (version-pinned addresses that never change), and the Mac helpers that Nil's
build compiled from source from this release. latest.json is signed afterwards, so each installed Nil
only accepts these exact files.

    python ci/tools_manifest.py <version> <dir-with-built-mac-tool-zips> > tools.json
"""
import hashlib
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
import zipfile

REPO = os.environ.get("GITHUB_REPOSITORY", "sanjaiy003/nil")


def get(url):
    headers = {"User-Agent": "Nil-release"}
    if "api.github.com" in url and os.environ.get("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]      # GitHub limits anonymous API use
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=300) as r:
        return r.read()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def latest_asset(repo, pattern):
    rel = json.loads(get(f"https://api.github.com/repos/{repo}/releases/latest"))
    a = next(a for a in rel["assets"] if re.search(pattern, a["name"]))
    return a["browser_download_url"], rel["tag_name"]


def main():
    version, built = sys.argv[1], sys.argv[2]
    out = {}
    for plat in ("windows", "darwin", "linux"):
        latest = get(f"https://dl.google.com/android/repository/platform-tools-latest-{plat}.zip")
        props = zipfile.ZipFile(io.BytesIO(latest)).read("platform-tools/source.properties").decode()
        rev = re.search(r"Pkg\.Revision=([\d.]+)", props).group(1)
        url, data = None, None
        names = [plat] + (["win"] if plat == "windows" else ["mac"] if plat == "darwin" else [])
        for name in names:                       # Google names the Windows file "-win" on newer releases
            try_url = f"https://dl.google.com/android/repository/platform-tools_r{rev}-{name}.zip"
            try:
                data = get(try_url)
            except urllib.error.HTTPError as e:
                print(f"{try_url}: {e.code}", file=sys.stderr)
                continue
            url = try_url
            break
        if url is None or sha(data) != sha(latest):
            # No fixed-version address matched today's file: fall back to the "latest" address with its
            # checksum. If Google later swaps the file, installed copies reject it and keep the bundled adb.
            print(f"android-{plat}: using the latest address for r{rev}", file=sys.stderr)
            url, data = f"https://dl.google.com/android/repository/platform-tools-latest-{plat}.zip", latest
        out[f"android-{plat}"] = {"url": url, "sha256": sha(data), "version": rev, "kind": "zip",
                                  **({"signer": "Google"} if plat == "windows" else {})}
    for key, repo, pattern, extra in (
            ("health-windows", "smartmontools/smartmontools", r"win32-setup\.exe$", {"kind": "installer", "signer": "*"}),
            ("iphone-windows", "libimobiledevice-win32/imobiledevice-net", r"win-x64\.zip$", {"kind": "zip"})):
        try:
            url, tag = latest_asset(repo, pattern)
            out[key] = {"url": url, "sha256": sha(get(url)), "version": tag, **extra}
        except Exception as e:                   # installed copies keep the tool they were built with
            print(f"{key}: skipped ({e})", file=sys.stderr)
    for key in ("health", "iphone"):
        p = os.path.join(built, f"tools-{key}-darwin.zip")
        if os.path.exists(p):
            out[f"{key}-darwin"] = {"url": f"https://github.com/{REPO}/releases/download/v{version}/tools-{key}-darwin.zip",
                                    "sha256": sha(open(p, "rb").read()), "version": version, "kind": "zip"}
    json.dump(out, sys.stdout, indent=2)


if __name__ == "__main__":
    main()
