"""Generate the public catalog from verified, already-published release assets."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from release_metadata import APP_ID, DISPLAY_NAME
from verify_release import inspect_package, require

REPO = "MichaelBrandonFalk/github-snapshot-backup-lite"
API = f"https://api.github.com/repos/{REPO}/releases"
DOWNLOAD_ROOT = f"https://github.com/{REPO}/releases/download/"
VERSION_PATTERN = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
FORMATS = {
    "_macOS.zip": ("macos", "arm64", "zip"),
    "_Windows_x64.zip": ("windows", "x64", "zip"),
    "_LinuxMint_amd64.deb": ("linux", "x64", "deb"),
}


def release_page(page: int) -> list:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": APP_ID}
    if os.environ.get("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    with urlopen(Request(f"{API}?per_page=100&page={page}", headers=headers), timeout=60) as response:
        return json.load(response)


def latest_assets(releases: list) -> list[dict]:
    latest = {}
    for release in releases:
        version = release["tag_name"].removeprefix("v")
        if release["draft"] or release["prerelease"] or not re.fullmatch(VERSION_PATTERN, version) or version == "0.0.0":
            continue
        for asset in release["assets"]:
            for suffix, key in FORMATS.items():
                expected = "GithubSnapshot_V" + version.removesuffix(".0") + suffix
                if asset["name"] != expected or asset["state"] != "uploaded":
                    continue
                if key not in latest or tuple(map(int, version.split("."))) > tuple(map(int, latest[key]["version"].split("."))):
                    latest[key] = {"version": version, "os": key[0], "arch": key[1], "format": key[2], "url": asset["browser_download_url"], "name": asset["name"], "digest": asset.get("digest")}
    require(set(latest) == set(FORMATS.values()), "Expected public macOS, Windows, and Linux assets; refusing a partial catalog")
    return [latest[key] for key in sorted(latest)]


def validate_manifest(manifest: dict) -> None:
    require(manifest.get("schemaVersion") == 1 and manifest.get("appId") == APP_ID and manifest.get("name") == DISPLAY_NAME, "Incorrect catalog identity")
    require(bool(manifest.get("downloads")), "Empty manifest")
    seen = set()
    for record in manifest["downloads"]:
        require(bool(re.fullmatch(VERSION_PATTERN, record["version"])) and record["version"] != "0.0.0", "Invalid release version")
        key = (record["os"], record["arch"], record["format"])
        require(key in FORMATS.values() and key not in seen, "Unsupported or duplicate download")
        seen.add(key)
        require(bool(re.fullmatch(r"[0-9a-f]{64}", record["sha256"])), "Invalid SHA-256")
        parsed = urlparse(record["url"])
        require(parsed.scheme == "https" and record["url"].startswith(DOWNLOAD_ROOT) and not parsed.query and not parsed.fragment, "Expected a direct public HTTPS release asset")
        version = record["version"]
        suffix = next(s for s, k in FORMATS.items() if k == key)
        expected = f"{DOWNLOAD_ROOT}v{version}/GithubSnapshot_V{version.removesuffix('.0')}{suffix}"
        require(record["url"] == expected, "Asset URL does not match version/platform")


def generate(output: Path) -> None:
    releases = []
    for page in range(1, 101):
        batch = release_page(page)
        releases.extend(batch)
        if len(batch) < 100:
            break
    else:
        raise ValueError("Release pagination limit exceeded")
    records = []
    with tempfile.TemporaryDirectory(prefix="sweet-suite-release-") as temp:
        for asset in latest_assets(releases):
            require(asset["url"].startswith(DOWNLOAD_ROOT), "Unexpected release host")
            path = Path(temp) / asset["name"]
            # No authentication headers: this must work as a public download.
            with urlopen(Request(asset["url"], headers={"User-Agent": APP_ID}), timeout=120) as response, path.open("wb") as handle:
                require(urlparse(response.geturl()).scheme == "https", "Insecure asset redirect")
                while chunk := response.read(1024 * 1024):
                    handle.write(chunk)
            evidence = inspect_package(path, asset["version"], asset["os"], asset["arch"])
            if asset["digest"]:
                require(asset["digest"] == "sha256:" + evidence["sha256"], "Published asset digest mismatch")
            print(json.dumps({"asset": asset["name"], **evidence}), flush=True)
            records.append({k: asset[k] for k in ["version", "os", "arch", "format", "url"]} | {"sha256": evidence["sha256"]})
    manifest = {"schemaVersion": 1, "appId": APP_ID, "name": DISPLAY_NAME, "downloads": records}
    validate_manifest(manifest)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("docs/sweet-suite-release.json"))
    args = parser.parse_args()
    generate(args.output)
