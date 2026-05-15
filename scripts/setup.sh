#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

RED='\033[0;31m'
GREEN='\033[0;32m'
NC='\033[0m'

ok()  { echo -e "${GREEN}\xE2\x9C\x93${NC} $*"; }
note(){ echo -e "${NC}  \xE2\x86\xB3 $*"; }

# ── Detect runner: prefer .pyz if built; fall back to uv run
RUN_CMD="uv run salieri"
if [ -f dist/salieri.pyz ]; then
    RUN_CMD="python3 dist/salieri.pyz"
fi

echo "=== Salieri Setup ==="
echo "Using: $RUN_CMD"
echo ""

# ── .env ──────────────────────────────────────────────────────────────

if [ ! -f .env ]; then
    if [ -f .env.example ]; then
        cp .env.example .env
        ok "Created .env from .env.example"
    else
        echo "Warning: .env.example not found. Create .env manually."
    fi
else
    echo ".env already exists, skipping."
fi

# ── Prompts ────────────────────────────────────────────────────────────

for template in prompts/personality.example.md prompts/instruction.example.md; do
    target="${template%.example.md}.md"
    if [ -f "$target" ]; then
        echo "$target already exists, skipping."
    elif [ -f "$template" ]; then
        cp "$template" "$target"
        ok "Created $target from $template"
    else
        echo "Warning: $template not found. Create $target manually."
    fi
done

# ── Database ───────────────────────────────────────────────────────────

echo ""
echo "Initializing database..."
$RUN_CMD --init

# ── Done ───────────────────────────────────────────────────────────────

echo ""
echo "=== Setup Complete ==="

if [ "$RUN_CMD" = "uv run salieri" ]; then
    BUILD_HINT="bash scripts/build.sh --build   # build standalone .pyz"
else
    BUILD_HINT="# Already using .pyz — skip build"
fi

echo ""
echo "Next steps:"
echo "  1. Edit .env with your API keys and configuration"
echo "  2. Start the service: $RUN_CMD"
echo ""
echo "Development:"
echo "  uv run salieri          # run from source"
echo "  $BUILD_HINT"
