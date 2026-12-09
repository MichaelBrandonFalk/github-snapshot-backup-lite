"""Inspect final downloadable bytes, including the executable's architecture."""
from __future__ import annotations

import argparse
import configparser
from email.parser import Parser
import hashlib
import json
from pathlib import Path, PurePosixPath
import plistlib
import shlex
import struct
import subprocess
import zipfile

from release_metadata import APP_ID, DEB_PACKAGE, DISPLAY_NAME, MAC_BUNDLE_ID


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_sidecar(data: bytes, version: str) -> None:
    require(json.loads(data) == {"appId": APP_ID, "version": version}, "Incorrect portable version metadata")


def macho_arch(data: bytes) -> str:
    require(data[:4] == b"\xcf\xfa\xed\xfe", "Expected a thin 64-bit Mach-O executable")
    cpu = struct.unpack_from("<I", data, 4)[0]
    require(cpu in {0x100000c, 0x1000007}, "Unsupported Mach-O CPU")
    return "arm64" if cpu == 0x100000c else "x64"


def tar_member(archive: bytes, member: str) -> bytes:
    # GNU tar cannot infer compression from a pipe, unlike macOS bsdtar.
    compression = []
    for magic, flag in [(b"\x28\xb5\x2f\xfd", "--zstd"), (b"\xfd7zXZ", "-J"), (b"\x1f\x8b", "-z"), (b"BZh", "-j")]:
        if archive.startswith(magic):
            compression = [flag]
            break
    result = subprocess.run(["tar", *compression, "-xOf", "-", member], input=archive, capture_output=True)
    require(result.returncode == 0, "Unable to read DEB archive: " + result.stderr.decode(errors="replace"))
    return result.stdout


def inspect_package(path: Path, version: str, os_name: str, arch: str) -> dict:
    identity = {}
    if os_name == "macos":
        with zipfile.ZipFile(path) as archive:
            plists = [n for n in archive.namelist() if n.endswith(".app/Contents/Info.plist") and not n.startswith("__MACOSX/")]
            require(len(plists) == 1, "Expected exactly one macOS app")
            info = plistlib.loads(archive.read(plists[0]))
            require(info.get("CFBundleIdentifier") == MAC_BUNDLE_ID, "Bundle identity changed")
            require(info.get("CFBundleShortVersionString") == version, "Incorrect macOS release version")
            require(info.get("CFBundleVersion") == version, "Incorrect macOS build version")
            base = str(PurePosixPath(plists[0]).parent / "MacOS")
            executable = base + "/" + info["CFBundleExecutable"]
            require(macho_arch(archive.read(executable)) == arch, "macOS architecture mismatch")
            check_sidecar(archive.read(base + "/app-version.json"), version)
            identity = {"bundleId": info["CFBundleIdentifier"], "displayName": info.get("CFBundleDisplayName"), "executable": executable}
    elif os_name == "windows":
        import pefile
        with zipfile.ZipFile(path) as archive:
            executables = [n for n in archive.namelist() if len(PurePosixPath(n).parts) == 2 and n.endswith(".exe")]
            require(len(executables) == 1, "Expected one portable Windows executable")
            executable = executables[0]
            pe = pefile.PE(data=archive.read(executable))
            require(pe.FILE_HEADER.Machine == {"x64": 0x8664, "arm64": 0xaa64}.get(arch), "Windows architecture mismatch")
            fixed = pe.VS_FIXEDFILEINFO[0]
            numeric = (fixed.ProductVersionMS >> 16, fixed.ProductVersionMS & 0xffff, fixed.ProductVersionLS >> 16, fixed.ProductVersionLS & 0xffff)
            require(numeric == (*map(int, version.split(".")), 0), "Incorrect PE ProductVersion")
            strings = {}
            for group in pe.FileInfo:
                for entry in group:
                    for table in getattr(entry, "StringTable", []):
                        strings.update(table.entries)
            require(strings.get(b"ProductVersion") == version.encode(), "Incorrect Windows version string")
            require(strings.get(b"ProductName") == DISPLAY_NAME.encode(), "Incorrect Windows product name")
            require(strings.get(b"InternalName") == APP_ID.encode(), "Incorrect Windows internal identity")
            sidecar = str(PurePosixPath(executable).parent / "app-version.json")
            check_sidecar(archive.read(sidecar), version)
            identity = {"productName": DISPLAY_NAME, "internalName": APP_ID, "executable": executable, "sidecar": sidecar, "installer": False}
            pe.close()
    elif os_name == "linux":
        members = subprocess.check_output(["ar", "-t", str(path)], text=True).splitlines()
        control_name = next(n for n in members if n.startswith("control.tar"))
        control_archive = subprocess.check_output(["ar", "-p", str(path), control_name])
        fields = Parser().parsestr(tar_member(control_archive, "./control").decode())
        require(fields["Package"] == DEB_PACKAGE, "DEB package identity changed")
        require(fields["Version"].split("-", 1)[0] == version, "Incorrect DEB version")
        require(fields["Architecture"] == {"x64": "amd64", "arm64": "arm64"}.get(arch), "DEB architecture mismatch")
        data_name = next(n for n in members if n.startswith("data.tar"))
        data_archive = subprocess.check_output(["ar", "-p", str(path), data_name])
        desktop = configparser.ConfigParser(interpolation=None)
        desktop.read_string(tar_member(data_archive, "./usr/share/applications/github-snapshot-backup.desktop").decode())
        executable = shlex.split(desktop["Desktop Entry"]["Exec"])[0]
        binary = tar_member(data_archive, "." + executable)
        require(binary[:5] == b"\x7fELF\x02", "Expected a 64-bit ELF executable")
        require(binary[5] == 1 and struct.unpack_from("<H", binary, 18)[0] == {"x64": 62, "arm64": 183}.get(arch), "ELF architecture mismatch")
        identity = {"package": fields["Package"], "packageVersion": fields["Version"], "displayName": desktop["Desktop Entry"]["Name"], "executable": executable}
    else:
        raise ValueError("Unsupported OS")
    return {"version": version, "os": os_name, "arch": arch, "sha256": sha256(path), "identity": identity}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--os", choices=["macos", "windows", "linux"], required=True)
    parser.add_argument("--arch", choices=["arm64", "x64"], required=True)
    args = parser.parse_args()
    print(json.dumps(inspect_package(args.artifact, args.version, args.os, args.arch), indent=2))
