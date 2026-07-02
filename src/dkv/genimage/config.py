"""CLI parsing and env.yaml loading for mcp_genimage.

Resolution order (highest priority first): CLI flag → env.local.yaml →
env.yaml → built-in default.
"""
import argparse
import os
from pathlib import Path
from typing import Any

import yaml

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

DEFAULT_HOST: str = "127.0.0.1"
DEFAULT_PORT: int = 9092
DEFAULT_COMFY_URL: str = "http://localhost:8188"
DEFAULT_COMFY_TIMEOUT: float = 600.0


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="MCP ComfyUI image-generation server")
    p.add_argument(
        "--env", default="env.yaml", metavar="FILE",
        help="Config file (default: env.yaml; env.local.yaml overrides it if present)",
    )
    p.add_argument("--host", default=None, help=f"Bind address (default: {DEFAULT_HOST})")
    p.add_argument(
        "--port", type=int, default=None,
        help=f"Listen port (default: {DEFAULT_PORT})",
    )
    p.add_argument(
        "--comfy-url", default=None, metavar="URL",
        help=f"ComfyUI base URL (default: {DEFAULT_COMFY_URL})",
    )
    p.add_argument(
        "--log", default=os.environ.get("MCP_LOG_FILE", ""), metavar="FILE",
        help="Append structured logs to FILE (default: stderr only)",
    )
    p.add_argument(
        "--token-file", default="mcp_token.txt", metavar="FILE",
        help="File containing the bearer token (default: mcp_token.txt)",
    )
    p.add_argument(
        "--DANGER-disable-auth", action="store_true",
        help="DANGER: start without authentication",
    )
    return p


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------

def load_config(env_path: str | Path) -> dict[str, Any]:
    """Load env.yaml, merged shallowly with a sibling env.local.yaml if present."""
    env_path = Path(env_path)
    cfg: dict[str, Any] = {}
    if env_path.is_file():
        cfg = yaml.safe_load(env_path.read_text()) or {}

    local = env_path.with_name("env.local.yaml")
    if local.is_file():
        override = yaml.safe_load(local.read_text()) or {}
        for key, val in override.items():
            if isinstance(val, dict) and isinstance(cfg.get(key), dict):
                cfg[key] = {**cfg[key], **val}
            else:
                cfg[key] = val
    return cfg
