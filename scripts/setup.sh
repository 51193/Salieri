#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

echo "=== Salieri Setup ==="
echo ""

if [ ! -f .env ]; then
    if [ -f .env.example ]; then
        cp .env.example .env
        echo "Created .env from .env.example — edit it with your API keys before starting."
    else
        echo "Warning: .env.example not found. Create .env manually."
    fi
else
    echo ".env already exists, skipping."
fi

echo ""
echo "Initializing database..."
uv run salieri --init

echo ""
echo "=== Setup Complete ==="
echo ""
echo "Next steps:"
echo "  1. Edit .env with your API keys and configuration"
echo "  2. Start the service: uv run salieri"
