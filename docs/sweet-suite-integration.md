# Sweet Suite Release Integration

- App ID: `github-snapshot-backup-lite`
- Name: `GitHub Snapshot Backup Lite`
- Manifest: https://michaelbrandonfalk.github.io/github-snapshot-backup-lite/sweet-suite-release.json
- One edition; no `variant` field is needed.

## Installed Identity

### macOS

The stable bundle identifier is `GithubSnapshot_V1.5.2`. This is the exact identifier in the latest pre-integration public bundle, retained deliberately rather than creating a new identity. Its embedded version-looking suffix is part of the identity and must not change with future versions.

New bundles use `GithubSnapshot` for `CFBundleName` and `CFBundleDisplayName`. Both `CFBundleShortVersionString` and `CFBundleVersion` contain the real canonical three-part release version. Versioned `.app` filenames remain supported.

Public legacy bundle identifiers/display names, verified from their ZIP contents:

- `GitHub Snapshot Backup`: releases 1.0.0 and 1.0.1.
- `GithubSnapshot_V1.1`: release 1.1.0.
- `GithubSnapshot_V1.2`: release 1.2.0.
- `GithubSnapshot_V1.3`: release 1.3.0.
- `GithubSnapshot_V1.4`: release 1.4.0.
- `GithubSnapshot_V1.5.2`: release 1.5.2 and the preserved identifier going forward.

These old bundles report `CFBundleShortVersionString=0.0.0` and have no `CFBundleVersion`; Sweet Suite should treat that installed version as unknown, not as an actual release. The application filename can provide a legacy version hint. Unpublished draft builds also used `GithubSnapshot_V1.5` and `GithubSnapshot_V1.5.1`; these are compatibility aliases only, not public releases.

`com.githubsnapshotbackup.weekly` is a LaunchAgent label, not the app's bundle identifier. The settings directory remains `~/Library/Application Support/GitHub Snapshot Backup`.

### Windows

The existing distribution is a portable ZIP, not an installer. It has no MSI product code, upgrade code, uninstall registry key, `DisplayName`, or `DisplayVersion` registration to preserve. No new registry-based installer or updater is introduced.

New executable resources contain:

- `ProductName` and `FileDescription`: `GitHub Snapshot Backup Lite`.
- `InternalName`: `github-snapshot-backup-lite`.
- `ProductVersion` and `FileVersion`: the canonical three-part version, with numeric PE version fields using a trailing zero.

Actual portable layout: `GithubSnapshot_V<version>/GithubSnapshot_V<version>.exe`, alongside `app-version.json`, `START_HERE.txt`, and `_internal/`. The sidecar contains exactly `appId` and `version`. The verified public legacy executable/directory alias is `GithubSnapshot_V1.5.2`; its window branding is `GithubSnapshot V1.5.2`. That Windows 1.5.2 executable has no PE version resource and its ZIP has no sidecar, so its installed version cannot be read from OS version metadata.

### Linux Mint

- DEB `Package`: `github-snapshot-backup` (retained).
- DEB `Architecture`: `amd64`, represented as `x64` in the manifest.
- Desktop entry: `github-snapshot-backup.desktop`.
- Existing desktop display name: `GithubSnapshot V1.5.2`.
- Existing executable: `/opt/GithubSnapshot_V1.5.2/GithubSnapshot_V1.5.2`.
- Package `Version`: `1.5.2`, detectable with `dpkg-query`.

The existing Linux 1.5.2 DEB already has correct OS package metadata and is reused without rebuilding. Future DEBs derive `Version` from the same source and include `app-version.json` alongside the executable. A missing sidecar on Linux 1.5.2 is expected; use dpkg metadata.

## Release Process

`src/github_snapshot_backup/__init__.py::__version__` is the canonical MAJOR.MINOR.PATCH source. Setuptools, PyInstaller executable resources, bundle plist fields, sidecars, and new DEB control metadata derive from it. Branded filenames may omit a zero patch (`1.6.0` becomes `V1.6`); version metadata never omits it.

1. Set the next version and create a draft GitHub release targeting the source commit.
2. Build macOS with `scripts/build_app.sh`. It fills and verifies the plist, writes the sidecar, re-signs the bundle ad hoc, verifies its signature, and inspects the final ZIP.
3. Run Desktop Distributions for the desired native runners. `source_ref` allows a pinned source commit before the draft tag exists. To update only Windows, use `runners=["windows-2022"]`. `reuse_linux_tag=v1.5.2` installs and tests the existing DEB without rebuilding it.
4. Native checks inspect Windows ProductVersion/FileVersion and the sidecar; new Linux builds verify installed dpkg metadata. Existing public artifacts are never overwritten. Upload only to a draft release, without `--clobber`.
5. Publish the release after all selected artifacts pass. Sweet Suite Release Manifest runs on `release.published` and can also run manually.
6. The manifest job selects the latest public non-prerelease artifact per platform/architecture/format, downloads without authentication, checks binary architecture and installed metadata, computes exact-file SHA-256, checks GitHub's digest when present, validates schema/URLs, and atomically writes `docs/sweet-suite-release.json` only after every record succeeds.
7. It commits only the manifest and requests the existing GitHub Pages build. Platforms may have different versions, and unchanged installers retain their existing release URLs and bytes.

The Windows portable app is not discoverable through uninstall registry metadata. macOS before this integration cannot supply a trustworthy installed version from its plist. No Sweet Suite installation, catalog-reader code, background updater, or backup behavior change is included here.

## Verified Builds (2026-12-09)

- macOS 1.5.3 arm64 ZIP: final archived plist, stable bundle ID, both version fields, sidecar, Mach-O architecture, SHA-256, ad-hoc signature verification, and packaged GUI startup smoke check on the local Apple Silicon Mac.
- Windows 1.5.3 x64 portable ZIP: native Windows Server 2022 runner; 39 tests passed, including Windows command quoting and task registration. Native FileVersionInfo ProductVersion/FileVersion/ProductName, packaged GUI startup, PE machine type, numeric version resources, sidecar, and final ZIP checksum passed. The downloaded ZIP was also inspected locally with pefile.
- Linux 1.5.2 amd64 DEB: unchanged public artifact installed on Ubuntu 22.04, the Mint 21 base. Package ID/version from dpkg-query, ELF architecture, desktop entry, checksum, and installed GUI startup passed. No new Linux artifact was built. A Mint desktop VM was not used.
- Local packaging/manifest regression suite after the GNU tar compatibility fix: 38 passed, two Windows-only tests skipped locally.
- The release-triggered Sweet Suite manifest workflow successfully downloaded all three installers publicly without authentication, inspected metadata, verified GitHub asset digests against computed SHA-256, validated the JSON, committed it, and requested the existing Pages build.

The pre-integration 1.5.2 Mac and Windows ZIPs remain published unchanged; their original GitHub SHA-256 digests were rechecked after the 1.5.3 release. Their missing/placeholder metadata is reported above rather than rewritten in place.
