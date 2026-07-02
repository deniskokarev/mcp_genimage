# mcp_genimage

An MCP server that generates images on demand through [ComfyUI](https://github.com/comfyanonymous/ComfyUI). When an LLM detects that the user is asking for a picture, it calls a `gen_image` tool; the server renders the prompt through a ComfyUI workflow and returns the finished image inline so it displays directly in the chat.

Designed to be paired with [Open WebUI](https://github.com/open-webui/open-webui) running on the same host, but works with any MCP-compatible client that renders image content blocks.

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
```

Each flavor's `description` becomes that tool's MCP description (what the model reads to pick a flavor); `width`/`height` fix the render size for that flavor. The tool itself takes only `prompt` (R1).

---

## Quick start

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt

# Start the MCP server (auth on; token written to mcp_token.txt on first run)
./run_mcp.sh
```

Point ComfyUI at a running instance via `env.yaml` (`comfy.url`), then connect Open WebUI (see below).

---

## Connecting to Open WebUI

The screenshots below are from Open WebUI **v0.9**:

1. Open **Admin Panel → Settings → Integrations → Manage Tool Servers** and click
   **+** to add a connection.

2. In the connection dialog, set:
   - **Type:** click the value (top-right) and switch it from `OpenAPI` to
     **`MCP (Streamable HTTP)`**. This is the important step.
   - **URL:** `http://127.0.0.1:9092/mcp` (the `/mcp` path matters; port is
     `mcp.port` from `env.yaml`).
   - **Auth:** select **Bearer** and paste the contents of `mcp_token.txt` into
     the Key field.

   ![Add MCP connection](img/owui-1-add-connection.png)

3. *(Optional)* Click **Access** to control which users or groups may use the
   tool — leave it public, or scope it to specific groups.

   ![Access control](img/owui-2-access-control.png)

4. **Save.** The server appears under Manage Tool Servers.

   ![Manage Tool Servers](img/owui-3-tool-servers.png)

5. In a chat, enable the tool for the conversation: click the **tiles** icon
   in the message bar and toggle **GenImage** on. The model can now call it.

   ![Enable tool in chat](img/owui-4-enable-in-chat.png)

Then just describe the image you want in natural language — the model detects the
request and calls the tool on its own. For example:

> Create a digital semi-realistic art photo of a Northern California pebble beach.
> Rocks and redwood trees in the background. Bright sun, medium-sized clear-water
> waves. A white sailing yacht on the horizon.

A correct connection shows `POST /mcp → initialize`, `202` for
`notifications/initialized`, then `ListToolsRequest` in the server log.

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
