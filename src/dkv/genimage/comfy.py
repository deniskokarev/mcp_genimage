"""ComfyUI REST client and workflow templating.

Render cycle against a ComfyUI server:
    apply_template  → substitute _PROMPT_/_WIDTH_/_HEIGHT_/_SEED_
    queue_prompt    → POST /prompt              (returns prompt_id)
    wait_for_history→ poll GET /history/{id}    (until the job appears)
    find_images     → locate output image refs in the history
    download_image  → GET /view                 (returns PNG bytes)

``render`` runs the whole cycle and returns (png_bytes, seed_used).
"""
import random
import time
import uuid
from typing import Any

import httpx

_MAX_SEED = 2**32 - 1
_HEADERS = {"User-Agent": "mcp_genimage/0.1"}


def apply_template(template: dict, prompt: str, width: int, height: int, seed: int) -> dict:
    """Recursively replace _PROMPT_/_WIDTH_/_HEIGHT_/_SEED_ placeholders.

    Any string value equal to a placeholder is swapped for its typed value, so
    placeholders may appear in any node input at any depth.
    """
    replacements: dict[str, Any] = {
        "_PROMPT_": prompt,
        "_WIDTH_": width,
        "_HEIGHT_": height,
        "_SEED_": seed,
    }

    def walk(obj: Any) -> Any:
        if isinstance(obj, dict):
            return {k: walk(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [walk(v) for v in obj]
        if isinstance(obj, str) and obj in replacements:
            return replacements[obj]
        return obj

    return walk(template)


def queue_prompt(client: httpx.Client, base_url: str, workflow: dict) -> str:
    """Submit a workflow; return its prompt_id."""
    r = client.post(
        f"{base_url}/prompt",
        json={"prompt": workflow, "client_id": str(uuid.uuid4())},
        headers=_HEADERS,
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["prompt_id"]


def wait_for_history(
    client: httpx.Client,
    base_url: str,
    prompt_id: str,
    timeout: float,
    poll_interval: float = 1.0,
) -> dict:
    """Poll /history/{prompt_id} until the job is recorded or *timeout* elapses."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"{base_url}/history/{prompt_id}", headers=_HEADERS, timeout=10)
        r.raise_for_status()
        history = r.json()
        if prompt_id in history:
            return history[prompt_id]
        time.sleep(poll_interval)
    raise TimeoutError(f"ComfyUI render timed out after {timeout}s (prompt {prompt_id})")


def find_images(history: dict) -> list[dict]:
    """Return the first non-empty images list from the workflow outputs."""
    for node_out in history.get("outputs", {}).values():
        imgs = node_out.get("images")
        if imgs:
            return imgs
    return []


def download_image(client: httpx.Client, base_url: str, info: dict) -> bytes:
    """Fetch an output image described by a history image ref."""
    params = {
        "filename": info["filename"],
        "subfolder": info.get("subfolder", ""),
        "type": info.get("type", "output"),
    }
    r = client.get(f"{base_url}/view", params=params, headers=_HEADERS, timeout=60)
    r.raise_for_status()
    return r.content


def render(
    base_url: str,
    template: dict,
    prompt: str,
    width: int,
    height: int,
    timeout: float,
) -> tuple[bytes, int]:
    """Run one full render; return (png_bytes, seed_used).

    The seed is always freshly random per call.
    """
    base_url = base_url.rstrip("/")
    seed = random.randint(0, _MAX_SEED)
    workflow = apply_template(template, prompt, width, height, seed)

    with httpx.Client() as client:
        prompt_id = queue_prompt(client, base_url, workflow)
        history = wait_for_history(client, base_url, prompt_id, timeout)
        images = find_images(history)
        if not images:
            raise RuntimeError(f"ComfyUI returned no output images (prompt {prompt_id})")
        data = download_image(client, base_url, images[0])

    return data, seed
