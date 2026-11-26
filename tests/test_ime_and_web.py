"""Unit tests for offline Pinyin IME and LAN Web Input Server."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest
import urllib.request

import pygame

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cp0_amadeus.net.companion import WebInputServer
from cp0_amadeus.ui.ime import MiniPinyinIME


class TestImeAndWeb(unittest.TestCase):
    def test_offline_pinyin_typing_and_commit(self) -> None:
        ime = MiniPinyinIME()
        self.assertIn("ni", ime.lexicon)
        ime.open("", pinyin=True)
        for ch in "nihao":
            ime.handle_key(ord(ch), ch)
        cands = ime.candidates_page()
        self.assertEqual(cands[0], "你")
        ime.handle_key(pygame.K_1, "1")
        self.assertEqual(ime.pinyin_buf, "hao")
        ime.handle_key(pygame.K_SPACE, " ")
        self.assertEqual(ime.text, "你好")

        # Toggle to English mode via TAB and append ASCII
        ime.handle_key(pygame.K_TAB, "\t")
        ime.handle_key(pygame.K_a, "A")
        committed = ime.handle_key(pygame.K_RETURN, "\r")
        self.assertEqual(committed, "你好A")
        self.assertFalse(ime.active)

    def test_lan_web_input_server(self) -> None:
        srv = WebInputServer(port=0, host="127.0.0.1", status_fn=lambda: {"ok": True, "recent": [{"who": "你", "text": "测试"}]})
        port = srv.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=3.0) as r:
                st = json.loads(r.read().decode("utf-8"))
                self.assertTrue(st["ok"])

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/send",
                data=json.dumps({"text": "红莉栖晚上好"}).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=3.0) as r:
                ack = json.loads(r.read().decode("utf-8"))
                self.assertTrue(ack["ok"])
            self.assertEqual(srv.poll_texts(), ["红莉栖晚上好"])
        finally:
            srv.stop()


if __name__ == "__main__":
    unittest.main()
