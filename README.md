# mcp_genimage

An MCP server that generates images on demand through [ComfyUI](https://github.com/comfyanonymous/ComfyUI). When an LLM detects that the user is asking for a picture, it calls a `gen_image` tool; the server renders the prompt through a ComfyUI workflow and returns the finished image inline so it displays directly in the chat.

Designed to be paired with [Open WebUI](https://github.com/open-webui/open-webui) running on the same host, but works with any MCP-compatible client that renders image content blocks.

---

## Requirements

### R1 — `gen_image` tool

- The server MUST expose a **`gen_image`** tool that an LLM calls when it detects a request to create/draw/render/generate an image.
- The tool takes a **single parameter, `prompt`** (required text description). There are no other parameters — the model only ever supplies the prompt.
- **Width and height are per-flavor `env.yaml` settings**, not tool parameters. Picking a size is a matter of choosing a flavor (e.g. add a `photo_2m` flavor for larger renders); the model never sets dimensions explicitly.
- **The seed is always random**, freshly generated per call, so repeated calls give varied images. It is neither a tool parameter nor a config value.
- The tool substitutes the prompt, the flavor's width/height, and a random seed into the workflow template (R3), then submits to ComfyUI.
- The tool renders the prompt through a ComfyUI workflow and returns the generated image as an MCP **image content block** (base64) so it renders inline in the client, **plus a short text block** (flavor, dimensions, seed used, echoed prompt). The text block is required: without it, text-driven clients (e.g. Open WebUI's tool loop) treat the result as empty and hallucinate a description instead of presenting the image.
- On failure (ComfyUI unreachable, workflow error, timeout) the tool returns a clear text error rather than raising.

### R2 — Flavors

- The server supports **more than one flavor**, each backed by its **own ComfyUI API workflow JSON**.
- Flavors are **defined at server-startup config** (see [Configuration](#configuration)), not hardcoded.
- Exactly one flavor is the **default: `photo`** (photorealistic output).
- A second flavor **`anima`** produces cartoonish / anime-style output.
- **Flavors are conveyed implicitly through the tool list.** Each flavor is exposed as its own tool:
  - the default flavor is the plain **`gen_image`** tool;
  - every additional flavor is exposed as **`gen_image_<name>`** (e.g. `gen_image_anima`).
- Each flavor tool carries a description that tells the model what kind of image it produces, so the model selects a flavor purely by choosing which tool to call — there is no explicit `flavor` enum parameter.

### R3 — ComfyUI backend

- Rendering targets a ComfyUI server over its REST API (`POST /prompt`, poll `GET /history/{id}`, fetch `GET /view`).
- ComfyUI base URL is a startup config value (default `http://localhost:8188`).
- Each flavor's workflow JSON is a **template** with string placeholders substituted per request:
  - `_PROMPT_` → the user prompt
  - `_WIDTH_` → render width (int)
  - `_HEIGHT_` → render height (int)
  - `_SEED_` → a fresh random seed (int) per call
- Substitution is a recursive walk over the parsed JSON (matching `imgrender.py`), so placeholders may appear in any node input.

### R4 — Authentication

- **Bearer-token auth is ON by default.** Every request to `/mcp` must present `Authorization: Bearer <token>`.
- On first start the server generates a token and writes it to `mcp_token.txt` (gitignored); subsequent starts read it back.
- A `--DANGER-disable-auth` flag turns auth off for local experimentation.
- Auth stays on even though the expected deployment is Open WebUI on localhost — localhost is not treated as implicitly trusted.

### R5 — Transport & deployment

- Served over **Streamable HTTP** via FastMCP (`json_response=True`), default port `9092`.
- Binds to `127.0.0.1` by default; binding to `0.0.0.0` logs a reachable-from-remote warning.

### R6 — Testing

- **Local unit tests only.** No pairing with a live LLM, and no dependency on a real ComfyUI server or GPU.
- ComfyUI is **mocked** (an in-process stub HTTP server, or the client seam is stubbed) so the queue → poll → download cycle can be exercised deterministically.
- Coverage MUST include:
  - tool listing exposes `gen_image` and `gen_image_anima`;
  - bearer auth rejects missing/wrong tokens (401);
  - placeholder substitution (`_PROMPT_`/`_WIDTH_`/`_HEIGHT_`/`_SEED_`) produces a valid workflow;
  - `gen_image` returns an image content block end-to-end against the mock ComfyUI;
  - each flavor maps to its configured workflow.

---

## Configuration

Machine-specific settings live in `env.yaml` (copy to `env.local.yaml` to override without touching committed defaults):

```yaml
mcp:
  host: 127.0.0.1
  port: 9092

comfy:
  url: http://localhost:8188
  timeout: 600            # seconds to wait for a render

flavors:
  - name: photo           # default flavor → exposed as `gen_image`
    default: true
    workflow: workflows/photo.json
    description: Generate a photorealistic image from a text prompt.
    width: 1024
    height: 1024

  - name: anima           # → exposed as `gen_image_anima`
    workflow: workflows/anima.json
    description: Generate a cartoonish / anime-style image from a text prompt.
    width: 1024
    height: 1024

  # Sizes are chosen by adding flavors, e.g.:
  # - name: photo_2m      # → exposed as `gen_image_photo_2m`
  #   workflow: workflows/photo.json
  #   description: Generate a larger (~2 MP) photorealistic image from a text prompt.
  #   width: 1536
  #   height: 1536
```

Each flavor's `description` becomes that tool's MCP description (what the model reads to pick a flavor); `width`/`height` fix the render size for that flavor. The tool itself takes only `prompt` (R1).

---

## Quick start

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt

# Start the MCP server (auth on; token written to mcp_token.txt on first run)
./run_mcp.sh
# equivalently: PYTHONPATH=src .venv/bin/python -m dkv.genimage
# any flag is passed through, e.g. ./run_mcp.sh --port 9099 --DANGER-disable-auth
```

Point ComfyUI at a running instance via `env.yaml` (`comfy.url`), then connect Open WebUI (see below).

---

## Connecting to Open WebUI

Requires **Open WebUI ≥ 0.6.31** (native MCP support).

1. **⚙️ Admin Settings → External Tools → + (Add Connection)**.
2. At the top-right of the dialog, click the **Type** value and switch it from
   `OpenAPI` to **`MCP (Streamable HTTP)`**. This is the critical step — left on
   `OpenAPI`, WebUI probes `.../mcp/openapi.json` and gets a 404, since this
   server speaks JSON-RPC at `POST /mcp`, not OpenAPI.
3. **URL:** `http://127.0.0.1:9092/mcp` (the `/mcp` path matters; port is
   `mcp.port` from `env.yaml`).
4. **Auth:** select **Bearer** and paste the contents of `mcp_token.txt` into the
   Key field. Don't pick Bearer with an empty key — WebUI then sends an empty
   `Authorization` header and the server replies 401.
5. **Save.** `gen_image` and `gen_image_anima` appear as callable tools.

A correct connection shows `POST /mcp → initialize`, `202` for
`notifications/initialized`, then `ListToolsRequest` in the server log.

If your Open WebUI predates 0.6.31, the `MCP (Streamable HTTP)` type won't exist;
bridge the server through [`mcpo`](https://github.com/open-webui/mcpo) and
register that as an OpenAPI tool server instead.

---

## Non-goals

- No local file serving or browsing.
- No LLM-in-the-loop integration tests.
- No image-to-image, upscaling, or captioning.
