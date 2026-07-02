"""FastMCP server factory — registers one gen_image tool per flavor.

Programmatic use:
    from dkv.genimage import build_mcp
    mcp = build_mcp(comfy_url="http://localhost:8188", flavors=[...])
    app = mcp.streamable_http_app()   # ASGI app for uvicorn
"""
import logging
import uuid
from pathlib import Path
from typing import Any

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP, Image
from pydantic import AnyHttpUrl

from . import comfy
from .config import DEFAULT_COMFY_TIMEOUT, DEFAULT_COMFY_URL, DEFAULT_HOST, DEFAULT_PORT
from .flavors import Flavor

logger = logging.getLogger("mcp.genimage")


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

class _StaticVerifier:
    def __init__(self, token: str) -> None:
        self._token = token

    async def verify_token(self, token: str) -> AccessToken | None:
        if token != self._token:
            return None
        return AccessToken(token=token, client_id="local", scopes=[], expires_at=None)


def _load_or_create_token(path: str) -> str:
    p = Path(path)
    if not p.exists():
        p.write_text(str(uuid.uuid4()) + "\n")
        logger.info("generated bearer token → %s", path)
    return p.read_text().strip()


# ---------------------------------------------------------------------------
# Tool registration
# ---------------------------------------------------------------------------

def _register_flavor(
    mcp: FastMCP,
    flavor: Flavor,
    comfy_url: str,
    comfy_timeout: float,
) -> None:
    """Register a single flavor as its own gen_image[_name] tool."""

    def gen_image(prompt: str) -> Any:
        """Generate an image from a text prompt and return it inline.

        Args:
            prompt: Description of the image to generate.
        """
        logger.info("%s prompt=%r size=%dx%d", flavor.tool_name, prompt,
                    flavor.width, flavor.height)
        try:
            template = flavor.load_workflow()
            data, seed = comfy.render(
                comfy_url, template, prompt, flavor.width, flavor.height, comfy_timeout,
            )
        except Exception as e:  # surface as text, never raise out of the tool
            logger.exception("%s render failed", flavor.tool_name)
            return f"Error: image generation failed: {e}"

        logger.info("%s done seed=%d bytes=%d", flavor.tool_name, seed, len(data))
        # Return a text confirmation alongside the image. Without it the tool
        # result's text is empty, and text-driven clients (e.g. Open WebUI's
        # tool loop) report "empty results" and hallucinate a description
        # instead of just presenting the rendered image.
        summary = (
            f"Generated a {flavor.name} image for prompt: {prompt!r} "
            f"({flavor.width}x{flavor.height}, seed {seed}). "
            f"The image is included in this tool result — present it to the user."
        )
        return [Image(data=data, format="png"), summary]

    mcp.tool(name=flavor.tool_name, description=flavor.description)(gen_image)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def build_mcp(
    flavors: list[Flavor],
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    comfy_url: str = DEFAULT_COMFY_URL,
    comfy_timeout: float = DEFAULT_COMFY_TIMEOUT,
    token: str | None = None,
    token_file: str = "mcp_token.txt",
    auth_disabled: bool = False,
) -> FastMCP:
    """Create a configured FastMCP instance with one tool per flavor.

    Pass ``token`` to use a specific bearer token without touching the
    filesystem; when None, it is read from (or created in) ``token_file``.
    """
    if auth_disabled:
        logger.warning("*** DANGER: auth DISABLED ***")
        verifier: TokenVerifier | None = None
        auth_settings: AuthSettings | None = None
    else:
        if token is None:
            token = _load_or_create_token(token_file)
            logger.info("auth enabled — token loaded from %s", token_file)
        else:
            logger.info("auth enabled — token provided by caller")
        verifier = _StaticVerifier(token)
        _url = f"http://127.0.0.1:{port}"
        auth_settings = AuthSettings(
            issuer_url=AnyHttpUrl(_url),
            resource_server_url=AnyHttpUrl(_url),
        )

    if host == "0.0.0.0":
        logger.warning("*** binding to 0.0.0.0 — reachable from remote hosts ***")

    mcp = FastMCP(
        "mcp_genimage",
        host=host,
        port=port,
        auth=auth_settings,
        token_verifier=verifier,
        transport_security=None,
        # json_response=True avoids FastMCP's SSE memory leak (see mcp_load_media).
        json_response=True,
    )

    comfy_url = comfy_url.rstrip("/")
    for flavor in flavors:
        _register_flavor(mcp, flavor, comfy_url, comfy_timeout)
        logger.info("registered tool %s → %s (%dx%d)",
                    flavor.tool_name, flavor.workflow.name, flavor.width, flavor.height)

    logger.info("comfy_url=%s  timeout=%.0fs  flavors=%d",
                comfy_url, comfy_timeout, len(flavors))
    return mcp
