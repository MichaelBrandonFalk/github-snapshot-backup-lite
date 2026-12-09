#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
PYTHON="${PYTHON:-$ROOT_DIR/.venv/bin/python}"

if [[ ! -x "$PYTHON" ]]; then
  python3 -m venv .venv
  PYTHON="$ROOT_DIR/.venv/bin/python"
fi

VERSION="$("$PYTHON" - <<'PY'
from pathlib import Path
text = Path("src/github_snapshot_backup/__init__.py").read_text()
for line in text.splitlines():
    if line.startswith("__version__"):
        print(line.split("=")[1].strip().strip('"'))
        break
PY
)"
APP_VERSION="V${VERSION%.0}"
APP_NAME="GithubSnapshot_${APP_VERSION}"

"$PYTHON" -m pip install --no-build-isolation -e ".[build]"
"$PYTHON" -m PyInstaller \
  --name "$APP_NAME" \
  --windowed \
  --osx-bundle-identifier GithubSnapshot_V1.5.2 \
  --clean \
  --noconfirm \
  --paths src \
  --hidden-import github_snapshot_backup.gui \
  scripts/pyinstaller_entry.py

"$PYTHON" scripts/release_metadata.py finalize-macos

mkdir -p downloads
ZIP_NAME="${APP_NAME}_macOS.zip"
ditto -c -k --sequesterRsrc --keepParent "dist/${APP_NAME}.app" "downloads/${ZIP_NAME}"
"$PYTHON" scripts/verify_release.py "downloads/${ZIP_NAME}" --version "$VERSION" --os macos --arch arm64
echo "Created downloads/${ZIP_NAME}"
