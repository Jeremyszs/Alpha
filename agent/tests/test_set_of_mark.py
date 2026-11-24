import base64
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from deskai.config import settings
from deskai.tools import uia, vision


class SetOfMarkTests(unittest.TestCase):
    def test_coordinate_mapping_and_box_rendering_under_dpi_and_downscale(self):
        # Simulate a 2560x1440 monitor (e.g. 150% DPI physical px) offset at left=1920, top=0
        # downscaled to MAX_W=1280 (scale=0.5).
        geo = {"left": 1920, "top": 0, "scale": 0.5, "w": 1280, "h": 720}
        ix, iy = vision.screen_to_image(2120, 200, geo)
        self.assertAlmostEqual(ix, 100.0)
        self.assertAlmostEqual(iy, 100.0)

        with patch.dict(vision._last, geo, clear=False):
            sx, sy = vision.to_screen(ix, iy)
        self.assertEqual((sx, sy), (2120, 200))

        base_img = Image.new("RGB", (1280, 720), color=(255, 255, 255))
        controls = [
            {"id": 1, "type": "Button", "name": "Save", "rect": (2120, 200, 2320, 280)},
            {"id": 2, "type": "Edit", "name": "Search", "rect": (2400, 100, 2800, 160)},
            # Completely off-screen control should be skipped
            {"id": 3, "type": "Button", "name": "Offscreen", "rect": (0, 0, 100, 50)},
        ]
        annotated, legend = vision.annotate_image(base_img, controls, geo)

        self.assertEqual(annotated.size, (1280, 720))
        self.assertIn('[1] Button "Save"', legend)
        self.assertIn('[2] Edit "Search"', legend)
        self.assertNotIn("Offscreen", legend)
        # Pixel on the top edge of box [1] at image (100, 100) should be drawn in accent blue.
        self.assertEqual(annotated.getpixel((100, 100)), (37, 99, 235))
        # Unrelated background pixel remains white.
        self.assertEqual(annotated.getpixel((10, 700)), (255, 255, 255))

    def test_collect_foreground_controls_dedupes_overlapping_and_populates_cache(self):
        class FakeEl:
            def __init__(self, ctype, name, rect, visible=True):
                self.element_info = SimpleNamespace(control_type=ctype, name=name)
                self._rect = SimpleNamespace(left=rect[0], top=rect[1], right=rect[2], bottom=rect[3])
                self._visible = visible

            def is_visible(self):
                return self._visible

            def rectangle(self):
                return self._rect

        el_save = FakeEl("Button", "Save", (100, 100, 200, 140))
        el_dup = FakeEl("Button", "Save inner", (101, 101, 199, 139))
        el_hidden = FakeEl("Button", "Hidden", (300, 100, 400, 140), visible=False)
        el_text = FakeEl("Text", "Label", (300, 200, 400, 220))
        el_edit = FakeEl("Edit", "Name", (100, 200, 350, 230))
        fake_win = SimpleNamespace(descendants=lambda: [el_save, el_dup, el_hidden, el_text, el_edit])
        fake_desktop = SimpleNamespace(window=lambda handle: fake_win)

        with (
            patch.object(uia.win32gui, "GetForegroundWindow", return_value=42),
            patch.object(uia, "_desktop", return_value=fake_desktop),
        ):
            controls = uia._collect_foreground_controls(max_items=60)

        self.assertEqual(len(controls), 2)
        self.assertEqual(controls[0]["id"], 1)
        self.assertEqual(controls[0]["name"], "Save")
        self.assertEqual(controls[1]["id"], 2)
        self.assertEqual(controls[1]["name"], "Name")
        self.assertIs(uia._cache[1], el_save)
        self.assertIs(uia._cache[2], el_edit)

    def test_screenshot_tool_returns_legend_and_untrusted_result(self):
        img = Image.new("RGB", (640, 360), color=(240, 240, 240))
        geo = {"left": 0, "top": 0, "scale": 1.0, "w": 640, "h": 360}
        controls = [{"id": 1, "type": "Button", "name": "OK", "rect": (20, 20, 100, 60)}]

        with (
            patch.object(settings, "vision", True),
            patch.object(vision, "_grab_image", return_value=(img, geo)),
            patch.object(uia, "foreground_controls", return_value=controls),
        ):
            res = vision.screenshot(annotate=True)

        self.assertTrue(res.untrusted)
        self.assertIsNotNone(res.image_b64)
        self.assertIn('[1] Button "OK"', res.text)
        self.assertIn("ui_act(id=...)", res.text)
        decoded = Image.open(io.BytesIO(base64.b64decode(res.image_b64)))
        self.assertEqual(decoded.size, (640, 360))


if __name__ == "__main__":
    unittest.main()
