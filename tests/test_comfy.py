"""Unit tests for workflow templating and the ComfyUI render cycle.

    PYTHONPATH=src .venv/bin/python -m unittest tests.test_comfy
"""
import io
import json
import unittest
from pathlib import Path

from PIL import Image as PilImage

from dkv.genimage import comfy
from dkv.genimage.flavors import load_flavors

from .mock_comfy import MockComfy

ROOT = Path(__file__).parent.parent


class TemplateTests(unittest.TestCase):
    def test_apply_template_substitutes_all_placeholders(self):
        template = {
            "1": {"inputs": {"text": "_PROMPT_"}},
            "2": {"inputs": {"width": "_WIDTH_", "height": "_HEIGHT_", "batch": 1}},
            "3": {"inputs": {"seed": "_SEED_", "steps": 30}},
            "nested": [{"deep": "_PROMPT_"}],
        }
        out = comfy.apply_template(template, "a cat", 1024, 768, 42)

        self.assertEqual(out["1"]["inputs"]["text"], "a cat")
        self.assertEqual(out["2"]["inputs"]["width"], 1024)
        self.assertEqual(out["2"]["inputs"]["height"], 768)
        self.assertEqual(out["2"]["inputs"]["batch"], 1)
        self.assertEqual(out["3"]["inputs"]["seed"], 42)
        self.assertEqual(out["3"]["inputs"]["steps"], 30)
        self.assertEqual(out["nested"][0]["deep"], "a cat")
        # width/height/seed must be ints, not strings
        self.assertIsInstance(out["2"]["inputs"]["width"], int)
        self.assertIsInstance(out["3"]["inputs"]["seed"], int)

    def test_apply_template_does_not_mutate_input(self):
        template = {"1": {"inputs": {"text": "_PROMPT_"}}}
        comfy.apply_template(template, "x", 1, 1, 1)
        self.assertEqual(template["1"]["inputs"]["text"], "_PROMPT_")

    def test_shipped_workflows_are_valid_templates(self):
        """Both shipped workflows parse and carry every placeholder."""
        for name in ("photo.json", "anima.json"):
            raw = (ROOT / "workflows" / name).read_text()
            self.assertIn("_PROMPT_", raw, f"{name} missing _PROMPT_")
            self.assertIn("_WIDTH_", raw, f"{name} missing _WIDTH_")
            self.assertIn("_HEIGHT_", raw, f"{name} missing _HEIGHT_")
            self.assertIn("_SEED_", raw, f"{name} missing _SEED_")
            json.loads(raw)  # must be valid JSON


class RenderTests(unittest.TestCase):
    def test_render_returns_png_and_random_seed(self):
        flavors = load_flavors(
            [{"name": "photo", "default": True, "workflow": "workflows/photo.json",
              "description": "d", "width": 1024, "height": 768}],
            base_dir=ROOT,
        )
        template = flavors[0].load_workflow()

        with MockComfy() as mock:
            data, seed = comfy.render(
                mock.base_url, template, "a red apple", 1024, 768, timeout=10,
            )

        # valid PNG returned
        img = PilImage.open(io.BytesIO(data))
        self.assertEqual(img.format, "PNG")
        self.assertIsInstance(seed, int)

        # the submitted workflow (Flux2 photo graph) had placeholders substituted
        self.assertEqual(len(mock.submitted), 1)
        submitted = mock.submitted[0]
        self.assertEqual(submitted["75:74"]["inputs"]["text"], "a red apple")
        self.assertEqual(submitted["75:68"]["inputs"]["value"], 1024)
        self.assertEqual(submitted["75:69"]["inputs"]["value"], 768)
        self.assertEqual(submitted["75:73"]["inputs"]["noise_seed"], seed)

    def test_render_seed_varies_between_calls(self):
        flavors = load_flavors(
            [{"name": "photo", "default": True, "workflow": "workflows/photo.json",
              "description": "d"}],
            base_dir=ROOT,
        )
        template = flavors[0].load_workflow()
        with MockComfy() as mock:
            _, s1 = comfy.render(mock.base_url, template, "x", 512, 512, timeout=10)
            _, s2 = comfy.render(mock.base_url, template, "x", 512, 512, timeout=10)
        self.assertNotEqual(s1, s2)


if __name__ == "__main__":
    unittest.main()
