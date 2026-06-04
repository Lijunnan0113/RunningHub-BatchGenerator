#!/bin/bash
# RunningHub 批量自动化生图工具 — Linux/macOS 启动脚本

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

if [ -d ".venv" ]; then
    source .venv/bin/activate
fi

python RunningHub_BatchGenerator.py "$@"
