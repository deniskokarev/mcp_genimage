"""CLI entry point for mcp_genimage.

Usage (from repo root):
    PYTHONPATH=src .venv/bin/python -m dkv.genimage [options]
"""
import logging
import os
from pathlib import Path

from .config import (
    DEFAULT_COMFY_TIMEOUT,
    DEFAULT_COMFY_URL,
    DEFAULT_HOST,
    DEFAULT_PORT,
    build_parser,
    load_config,
)
from .flavors import load_flavors
from .server import build_mcp


def _setup_logging(log_file: str) -> logging.Logger:
    logger = logging.getLogger("mcp.genimage")
    logger.setLevel(logging.DEBUG)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    if log_file:
        d = os.path.dirname(log_file)
        if d:
            os.makedirs(d, exist_ok=True)
        fh = logging.FileHandler(log_file, mode="a")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    return logger


def main() -> None:
    args = build_parser().parse_args()
    logger = _setup_logging(args.log)

    cfg = load_config(args.env)
    env_dir = Path(args.env).resolve().parent

    mcp_cfg = cfg.get("mcp", {})
    comfy_cfg = cfg.get("comfy", {})

    host = args.host or mcp_cfg.get("host", DEFAULT_HOST)
    port = args.port or int(mcp_cfg.get("port", DEFAULT_PORT))
    comfy_url = args.comfy_url or comfy_cfg.get("url", DEFAULT_COMFY_URL)
    comfy_timeout = float(comfy_cfg.get("timeout", DEFAULT_COMFY_TIMEOUT))

    flavors = load_flavors(cfg.get("flavors", []), base_dir=env_dir)

    mcp = build_mcp(
        flavors=flavors,
        host=host,
        port=port,
        comfy_url=comfy_url,
        comfy_timeout=comfy_timeout,
        token_file=args.token_file,
        auth_disabled=args.DANGER_disable_auth,
    )

    logger.info("mcp_genimage starting on %s:%d", host, port)
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
