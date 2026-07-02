"""Flavor definitions loaded from startup config.

A flavor pairs a ComfyUI workflow template with a fixed render size and the
tool-level description the model reads to pick it. Each flavor is exposed as its
own MCP tool: the default flavor as ``gen_image``, others as
``gen_image_<name>``.
"""
import json
from dataclasses import dataclass
from pathlib import Path

DEFAULT_WIDTH = 1024
DEFAULT_HEIGHT = 1024


@dataclass(frozen=True)
class Flavor:
    name: str
    workflow: Path
    description: str
    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    default: bool = False

    @property
    def tool_name(self) -> str:
        return "gen_image" if self.default else f"gen_image_{self.name}"

    def load_workflow(self) -> dict:
        """Parse this flavor's workflow template JSON."""
        return json.loads(self.workflow.read_text(encoding="utf-8"))


def load_flavors(items: list[dict], base_dir: Path) -> list[Flavor]:
    """Build Flavor objects from parsed env.yaml ``flavors`` entries.

    Workflow paths are resolved relative to *base_dir* when not absolute.
    Validates that exactly one flavor is marked ``default: true`` and that every
    workflow file exists.
    """
    if not items:
        raise ValueError("no flavors configured")

    flavors: list[Flavor] = []
    seen: set[str] = set()
    for item in items:
        name = item.get("name")
        if not name:
            raise ValueError(f"flavor missing 'name': {item!r}")
        if name in seen:
            raise ValueError(f"duplicate flavor name: {name!r}")
        seen.add(name)

        wf = Path(item["workflow"]).expanduser()
        if not wf.is_absolute():
            wf = (base_dir / wf).resolve()
        if not wf.is_file():
            raise ValueError(f"flavor {name!r}: workflow not found: {wf}")

        flavors.append(Flavor(
            name=name,
            workflow=wf,
            description=item.get("description", f"Generate a {name} image from a text prompt."),
            width=int(item.get("width", DEFAULT_WIDTH)),
            height=int(item.get("height", DEFAULT_HEIGHT)),
            default=bool(item.get("default", False)),
        ))

    defaults = [f for f in flavors if f.default]
    if len(defaults) != 1:
        raise ValueError(
            f"exactly one flavor must have 'default: true' (found {len(defaults)})"
        )
    return flavors
