# Project Context for Claude

## Project Overview

`mcp_genimage` is an MCP server that generates images through ComfyUI. An LLM
calls a `gen_image` tool when it detects an image-generation request; the server
renders the prompt through a ComfyUI workflow and returns the image inline so it
displays in the chat. Built to pair with Open WebUI on localhost.

See **README.md** for the full requirements (R1–R6). This file is the working
context for implementation.

## Lineage

This project is a deliberate combination of two existing repos — read them when
a detail here is thin:

- **`~/work/mcp_load_media`** — the MCP server skeleton to reuse: FastMCP over
  Streamable HTTP (`json_response=True`), the `_StaticVerifier` bearer-token
  auth, the `mcp_token.txt` load-or-create flow, the `src/dkv/mcp` package
  layout, `config.py` argparse, and returning images as FastMCP `Image`
  content blocks. **Do NOT** copy its file-serving tools (`browser_find`,
  `browser_read`, `fs.py`, `content.py`, `mime_detect.py`) — this project serves
  no local files.
- **`~/work/imgcapt/imgrender.py`** — the ComfyUI rendering pipeline to reuse:
  `_apply_template` (recursive `_PROMPT_`/`_WIDTH_`/`_HEIGHT_`/`_SEED_`
  substitution), `_comfy_queue` (`POST /prompt`), `_comfy_wait` (poll
  `GET /history/{id}`), `_comfy_download` (`GET /view`), and `_find_images`.
  `~/work/imgcapt/workflow.json` is a real FLUX template showing the placeholder
  conventions.

## Architecture (intended)

```
Open WebUI  ──Bearer──▶  mcp_genimage (:9092, Streamable HTTP)
                              │
                              │  gen_image / gen_image_<flavor>
                              ▼
                         ComfyUI REST (:8188)
                    POST /prompt → poll /history/{id} → GET /view
                              │
                              ▼
                      inline image content block
```

## Package layout (intended)

```
src/dkv/genimage/
  __init__.py       # exports build_mcp
  __main__.py       # CLI entry + build_mcp factory + per-flavor tool registration
  config.py         # argparse, constants, env.yaml loading
  flavors.py        # Flavor dataclass + load_flavors(env.yaml)
  comfy.py          # ComfyUI client: apply_template, queue, wait, download, find_images
workflows/
  photo.json        # default flavor template (_PROMPT_/_WIDTH_/_HEIGHT_/_SEED_)
  anima.json        # cartoonish flavor template
env.yaml            # host/port, comfy.url, flavors list
tests/
  __init__.py
  test_comfy.py     # template substitution + client against a mock ComfyUI
  test_server.py    # tool listing, auth, gen_image end-to-end vs mock ComfyUI
pyproject.toml
requirements.txt
```

## Key design decisions

1. **One tool per flavor.** The default flavor (`photo`) is exposed as
   `gen_image`; each additional flavor is `gen_image_<name>` (e.g.
   `gen_image_anima`). There is no `flavor` parameter — the model picks a flavor
   by choosing a tool. This is what R2's "flavors implicitly given in the tool
   list" means. Register tools in a loop over the loaded flavors inside
   `build_mcp`.
2. **Flavors are startup config**, loaded from `env.yaml` into `Flavor` objects
   (`name`, `workflow` path, `description`, `width`, `height`, `default: bool`).
   Exactly one flavor has `default: true` → it becomes plain `gen_image`.
   - The flavor's `description` is set as the **tool-level** MCP description at
     registration time (the model reads it to pick a flavor).
   - **The tool has exactly one parameter: `prompt`.** Width/height come from the
     flavor config (not the model); the seed is always a fresh random value per
     call. Per request: pull the flavor's width/height, generate a random seed,
     substitute `_PROMPT_`/`_WIDTH_`/`_HEIGHT_`/`_SEED_` into the template,
     submit.
   - Different sizes are new flavors (e.g. `photo_2m` with larger `width`/
     `height`), not tool parameters. Keeps the tool schema trivial for the model.
3. **Workflow = template.** Each flavor points at a ComfyUI API-format JSON with
   `_PROMPT_`/`_WIDTH_`/`_HEIGHT_`/`_SEED_` placeholders, substituted per request
   by a recursive walk (from `imgrender._apply_template`).
4. **`gen_image` returns `[Image, summary_text]`** — a base64 image content block
   (renders inline in Open WebUI, as `mcp_load_media`'s `browser_read` did) plus a
   short text block. The text is mandatory: a bare image leaves the tool result's
   text empty, and Open WebUI's text-driven tool loop then reports "empty results"
   and hallucinates a scene description. Failures return a text error string,
   never an exception.
5. **Auth on by default**, reusing `_StaticVerifier` + `_load_or_create_token`
   from `mcp_load_media`. `--DANGER-disable-auth` for local runs.
6. **Synchronous render, then return.** Unlike `imgrender.py`'s
   submit-all-then-download batch mode, the tool submits one job and waits for it
   (bounded by `comfy.timeout`), because the tool call must return the image.

## Testing strategy (R6)

- **Local unit tests only — no live LLM, no real ComfyUI, no GPU.**
- Mock ComfyUI with an in-process stub (a small threaded HTTP handler, or a
  monkeypatched `comfy` client) that answers `/prompt`, `/history/{id}`, and
  `/view` with a tiny generated PNG.
- Mirror `mcp_load_media/tests/integration.py` for the server harness: build the
  MCP app with a fixed token, run it under `uvicorn` in a daemon thread, drive it
  with raw JSON-RPC `tools/list` / `tools/call` over httpx.
- Required assertions: tool list contains `gen_image` + `gen_image_anima`; 401 on
  missing/wrong token; template substitution yields a valid workflow;
  `gen_image` returns an image content block against the mock; each flavor maps
  to its configured workflow.
- Run: `PYTHONPATH=src .venv/bin/python -m unittest discover` (or a single module,
  e.g. `... -m unittest tests.test_server`). Note: `discover -s tests` without
  `-t .` breaks the tests' relative imports — run from the repo root as shown.

## Conventions

- Python ≥ 3.12, `src/` layout, run as `python -m dkv.genimage`.
- Match the house style in `mcp_load_media`: module docstrings with a usage
  block, `# ---` section banners, `logging.getLogger("mcp.genimage")`.
- Reuse dependencies already proven there: `mcp`, `pyyaml`, `Pillow`, `httpx`,
  `uvicorn` (drop `pypdf`/`fpdf2` — no PDF work here).

## User Context

- Familiar with AI/ML workflows; runs ComfyUI (often on RunPod) and local
  llama.cpp. Uses Open WebUI on localhost as the primary MCP client.
- To find a RunPod ComfyUI endpoint: `runpodctl get pod`, take the pod ID whose
  image name contains "comfy", URL is `https://<POD_ID>-8188.proxy.runpod.net/`.

## Status

Implemented and passing 11 local unit tests (`tests/test_comfy.py`,
`tests/test_server.py`, ComfyUI mocked via `tests/mock_comfy.py`). Verified end
to end against a real ComfyUI (`http://192.168.1.5:8188`): `gen_image` produced a
valid PNG in ~19 s.

- `src/dkv/genimage/`: `config.py` (CLI + env.yaml), `flavors.py` (Flavor +
  loader), `comfy.py` (template + REST render), `server.py` (`build_mcp` + per-
  flavor tool registration), `__main__.py` (CLI).
- `workflows/photo.json` — templatized **Flux2 Klein 9B** multi-GPU graph
  (SamplerCustomAdvanced; prompt on `75:74`, width/height PrimitiveInts
  `75:68`/`75:69`, seed on `75:73` RandomNoise). Photorealistic.
- `workflows/anima.json` — templatized Qwen/anima graph (KSampler seed `60:19`,
  prompt `60:11`, EmptyLatentImage `60:28`; 2× RealESRGAN upscale on output).
- Placeholder node IDs differ per workflow — the render test in
  `tests/test_comfy.py` asserts on the Flux2 (`75:*`) IDs since photo is default.
- `env.yaml` points `comfy.url` at `http://192.168.1.5:8188`.

Both flavors verified end to end against real ComfyUI (photo ~47 s Flux2,
anima ~19 s). Next: add size-variant flavors (e.g. `photo_2m`) as needed.
