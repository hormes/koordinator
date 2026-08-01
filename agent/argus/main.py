"""AI Infra Digest 入口壳。子命令与编排逻辑见 src/cli.py 与 src/pipeline.py。

本地测试（不调 LLM、不发邮件、不写去重历史）：
    python main.py --no-llm --no-email --no-commit --limit 5
"""
from __future__ import annotations

import sys

from src.cli import main

if __name__ == "__main__":
    sys.exit(main())
