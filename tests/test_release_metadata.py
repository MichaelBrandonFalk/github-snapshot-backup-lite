import copy
import json
import io
from pathlib import Path
import plistlib
import struct
import tarfile
import sys
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from release_metadata import APP_ID, DISPLAY_NAME, MAC_BUNDLE_ID
from sweet_suite_manifest import DOWNLOAD_ROOT, FORMATS, latest_assets, validate_manifest
from verify_release import inspect_package, tar_member


def asset(version, suffix):
    name = "GithubSnapshot_V" + version.removesuffix(".0") + suffix
    return {"name": name, "state": "uploaded", "browser_download_url": f"{DOWNLOAD_ROOT}v{version}/{name}"}


def release(version, suffixes):
    return {"tag_name": "v" + version, "draft": False, "prerelease": False, "assets": [asset(version, suffix) for suffix in suffixes]}


def test_manifest_selects_independent_platform_versions():
    releases = [release("1.5.2", FORMATS), release("1.5.3", ["_macOS.zip", "_Windows_x64.zip"])]
    draft = release("1.5.4", FORMATS)
    draft["draft"] = True
    selected = latest_assets([draft, *releases])
    assert {a["os"]: a["version"] for a in selected} == {"linux": "1.5.2", "macos": "1.5.3", "windows": "1.5.3"}


def valid_manifest():
    return {"schemaVersion": 1, "appId": APP_ID, "name": DISPLAY_NAME, "downloads": [
        {"version": "1.5.3", "os": "windows", "arch": "x64", "format": "zip", "url": asset("1.5.3", "_Windows_x64.zip")["browser_download_url"], "sha256": "a" * 64}
    ]}


@pytest.mark.parametrize("field,value", [
    ("version", "0.0.0"), ("version", "1.5"), ("arch", "amd64"),
    ("sha256", "placeholder"), ("url", "https://example.com/app.zip"),
    ("url", asset("1.5.2", "_Windows_x64.zip")["browser_download_url"]),
    ("url", asset("1.5.3", "_Windows_x64.zip")["browser_download_url"] + "?token=x"),
])
def test_manifest_rejects_incorrect_records(field, value):
    manifest = valid_manifest()
    manifest["downloads"][0][field] = value
    with pytest.raises(ValueError):
        validate_manifest(manifest)


def test_manifest_rejects_duplicate_records():
    manifest = valid_manifest()
    manifest["downloads"].append(copy.deepcopy(manifest["downloads"][0]))
    with pytest.raises(ValueError):
        validate_manifest(manifest)


def test_missing_platform_stops_catalog_generation():
    with pytest.raises(ValueError, match="partial catalog"):
        latest_assets([release("1.5.3", ["_macOS.zip"])])


def test_compressed_deb_control_stream():
    stream = io.BytesIO()
    content = b"Package: github-snapshot-backup\nVersion: 1.5.2\n"
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        member = tarfile.TarInfo("./control")
        member.size = len(content)
        archive.addfile(member, io.BytesIO(content))
    assert tar_member(stream.getvalue(), "./control") == content


@pytest.mark.parametrize("reported_version,arch,valid", [("1.5.3", "arm64", True), ("0.0.0", "arm64", False), ("1.5.3", "x64", False)])
def test_final_macos_archive_metadata(tmp_path, reported_version, arch, valid):
    path = tmp_path / "mac.zip"
    base = "GithubSnapshot_V1.5.3.app/Contents/"
    info = {"CFBundleIdentifier": MAC_BUNDLE_ID, "CFBundleShortVersionString": reported_version, "CFBundleVersion": reported_version, "CFBundleExecutable": "GithubSnapshot_V1.5.3"}
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(base + "Info.plist", plistlib.dumps(info))
        archive.writestr(base + "MacOS/GithubSnapshot_V1.5.3", struct.pack("<III", 0xfeedfacf, 0x100000c, 0))
        archive.writestr(base + "MacOS/app-version.json", json.dumps({"appId": APP_ID, "version": "1.5.3"}))
    if valid:
        assert inspect_package(path, "1.5.3", "macos", arch)["identity"]["bundleId"] == MAC_BUNDLE_ID
    else:
        with pytest.raises(ValueError):
            inspect_package(path, "1.5.3", "macos", arch)
