#!/bin/sh
# Build on each target OS/architecture. Never copy a developer's home, settings or credentials into the bundle.
set -eu
cd "$(dirname "$0")/../.."
uv run --with pyinstaller pyinstaller --noconfirm --clean --onedir --name dwicode \
  --distpath desktop/runtime --workpath desktop/.pyinstaller --specpath desktop/.pyinstaller \
  --collect-all dwicode --collect-all anthropic --collect-all prompt_toolkit --collect-all rich \
  --hidden-import dwicode.terminal_child --hidden-import dwicode.__main__ desktop/bundle_entry.py
DWICODE_HOME="$(mktemp -d)" desktop/runtime/dwicode/dwicode --version
