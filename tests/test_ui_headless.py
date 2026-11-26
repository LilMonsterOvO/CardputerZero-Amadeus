"""Headless 320x170 UI rendering, cp0-keys mapping, fbdev RGB565 & RSS memory tests."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cp0_amadeus.memory.prompt import BrainPrompt
from cp0_amadeus.ui.app import AmadeusApp
from cp0_amadeus.ui.fb_backend import FbdevBackend, decode_evdev_key


class TestUiHeadless(unittest.TestCase):
    def test_all_views_navigation_screenshots_and_rss(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            app = AmadeusApp(
                app_root=ROOT,
                config_dir=tmp_path / "cfg",
                screenshots_dir=tmp_path / "shots",
                headless=True,
            )
            try:
                app.store.put_fact("lab_id", "LabMem 004 牧瀬紅莉栖", always=True)
                app.store.append_turn("user", "测试一下掌机界面", zh_text="测试一下掌机界面")
                app.store.append_turn(
                    "assistant",
                    "[EMO smug]もちろん順調よ。[ZH]那当然一切顺利。[/ZH]",
                    zh_text="那当然一切顺利。",
                    emotion="smug",
                )
                self.assertIsNotNone(app.portrait._base_portrait, "Kurisu portrait must load in headless/fbdev mode")
                app.portrait.set_emotion("smug")
                app.portrait.update(0.65, dt=0.05)

                for key, expected_mode in (
                    (pygame.K_5, "CHAT"),
                    (pygame.K_6, "MEM"),
                    (pygame.K_7, "SLEEP"),
                    (pygame.K_8, "SYS"),
                    (pygame.K_4, "CALL"),
                ):
                    app.handle_key("down", key, "")
                    self.assertEqual(app.mode, expected_mode)
                    shot = app.save_screenshot(f"{expected_mode.lower()}.png")
                    self.assertTrue(shot.exists())
                    loaded = pygame.image.load(str(shot))
                    self.assertEqual(loaded.get_size(), (320, 170))

                # Regression: sanitize newlines so SLEEP view renders multi-line replies cleanly without tofu boxes,
                # and verify animated mouth + Qwen header rendering
                app.cfg.set("llm", "provider", value="qwen")
                app.current_subtitle = "……哼。\n不过没关系。"
                app.mode = "SLEEP"
                sleep_shot = app.save_screenshot("sleep_newline_check.png")
                self.assertTrue(sleep_shot.exists())
                self.assertEqual(app.fonts._sanitize_single_line("第一句。\n不过没关系"), "第一句。 不过没关系")
                en_wrapped = app.fonts.wrap_text(app.fonts.ui_sm, "Same as always at the lab. Why ask out?", 180)
                self.assertFalse(any(ln.endswith("Wh") or ln.startswith("y ") for ln in en_wrapped))

                app.mode = "CALL"
                app.portrait._smooth_mouth = 0.78
                speak_shot = app.save_screenshot("call_mouth_check.png")
                self.assertTrue(speak_shot.exists())

                # Bilingual zh <-> en UI toggle via L key & persona prompt switch
                self.assertEqual(app.lang, "zh")
                app.handle_key("down", pygame.K_l, "l")
                self.assertEqual(app.lang, "en")
                self.assertIn("English", app.status_msg)
                en_shot = app.save_screenshot("call_en_check.png")
                self.assertTrue(en_shot.exists())
                app.store.sync_identity_language("en")
                en_prompt = BrainPrompt.assemble(app.store, "hello", bilingual_lock=False)
                self.assertIn("Reply directly in natural", en_prompt["messages"][0]["content"])
                app.handle_key("down", pygame.K_l, "l")
                self.assertEqual(app.lang, "zh")

                # Help overlay & IME open/cancel
                app.handle_key("down", pygame.K_h, "h")
                self.assertTrue(app.show_help)
                app.render()
                app.handle_key("down", pygame.K_ESCAPE, "")
                self.assertFalse(app.show_help)

                app.handle_key("down", pygame.K_RETURN, "\r")
                self.assertTrue(app.ime.active)
                app.render()
                app.handle_key("down", pygame.K_ESCAPE, "")
                self.assertFalse(app.ime.active)

                # RGB565 frame packing check (320 * 170 * 2 = 108800 bytes)
                rgb565 = FbdevBackend.surface_to_rgb565_bytes(app.canvas)
                self.assertEqual(len(rgb565), 320 * 170 * 2)

                # Evdev key decoding check
                self.assertEqual(decode_evdev_key(33, shift=False), (pygame.K_f, "f"))
                self.assertEqual(decode_evdev_key(57, shift=False), (pygame.K_SPACE, " "))

                # 512MB RAM guardrail check
                rss = app._read_rss_mb()
                self.assertLess(rss, 95.0)
            finally:
                app.shutdown()


if __name__ == "__main__":
    unittest.main()
