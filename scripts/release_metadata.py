"""Shared package identity and version metadata. No runtime updater is included."""
from __future__ import annotations

import json
from pathlib import Path
import plistlib
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from github_snapshot_backup import __version__ as VERSION

APP_ID = "github-snapshot-backup-lite"
DISPLAY_NAME = "GitHub Snapshot Backup Lite"
# Preserve the latest public bundle's identity, even though it contains a version.
MAC_BUNDLE_ID = "GithubSnapshot_V1.5.2"
DEB_PACKAGE = "github-snapshot-backup"
APP_NAME = "GithubSnapshot_V" + VERSION.removesuffix(".0")

if not re.fullmatch(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)", VERSION) or VERSION == "0.0.0":
    raise ValueError("Release version must be a non-placeholder MAJOR.MINOR.PATCH")


def write_sidecar(directory: Path) -> None:
    (directory / "app-version.json").write_text(
        json.dumps({"appId": APP_ID, "version": VERSION}, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )


def windows_version_file() -> Path:
    path = ROOT / "build" / "windows-version.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    version_tuple = tuple(map(int, VERSION.split("."))) + (0,)
    path.write_text(
        "VSVersionInfo(ffi=FixedFileInfo("
        f"filevers={version_tuple!r}, prodvers={version_tuple!r}, "
        "mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)), "
        "kids=[StringFileInfo([StringTable('040904B0', ["
        f"StringStruct('FileDescription', {DISPLAY_NAME!r}), "
        f"StringStruct('FileVersion', {VERSION!r}), "
        f"StringStruct('ProductName', {DISPLAY_NAME!r}), "
        f"StringStruct('ProductVersion', {VERSION!r}), "
        f"StringStruct('OriginalFilename', {f'{APP_NAME}.exe'!r}), "
        f"StringStruct('InternalName', {APP_ID!r})"
        "])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n",
        encoding="utf-8",
    )
    return path


def finalize_macos() -> None:
    bundle = ROOT / "dist" / f"{APP_NAME}.app"
    path = bundle / "Contents" / "Info.plist"
    info = plistlib.loads(path.read_bytes())
    info.update(
        CFBundleIdentifier=MAC_BUNDLE_ID,
        CFBundleName="GithubSnapshot",
        CFBundleDisplayName="GithubSnapshot",
        CFBundleShortVersionString=VERSION,
        CFBundleVersion=VERSION,
    )
    path.write_bytes(plistlib.dumps(info))
    write_sidecar(bundle / "Contents" / "MacOS")
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(bundle)], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["finalize-macos"]:
        raise SystemExit("Usage: release_metadata.py finalize-macos")
    finalize_macos()
