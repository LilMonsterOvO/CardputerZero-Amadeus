"""Unit tests for BrainStore, MemoryBudget, BrainContinuity, ThinkingPolicy, and BilingualStreamParser."""
from __future__ import annotations

import math
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cp0_amadeus.memory.budget import BucketBook, MemoryBudget
from cp0_amadeus.memory.continuity import BrainContinuity
from cp0_amadeus.memory.prompt import BilingualStreamParser, BrainPrompt, ThinkingPolicy
from cp0_amadeus.memory.store import BrainStore


class TestMemoryAndPrompt(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "brain.db"
        self.store = BrainStore(self.db_path)

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_four_bucket_non_borrowing_budget(self) -> None:
        b_facts = BucketBook(MemoryBudget.FACTS, MemoryBudget.FACTS_CHARS)
        b_active = BucketBook(MemoryBudget.ACTIVE, MemoryBudget.ACTIVE_CHARS)
        long_facts = ("这是一条确认的长期事实。" * 200).strip()
        out_facts = b_facts.take(long_facts)
        self.assertTrue(b_facts.clipped)
        self.assertLessEqual(len(out_facts), MemoryBudget.FACTS_CHARS + 20)
        out_active = b_active.take("今天天气不错。")
        self.assertFalse(b_active.clipped)
        self.assertEqual(out_active, "今天天气不错。")

    def test_continuity_half_life_and_caps(self) -> None:
        t0 = 1_730_000_000_000
        for _ in range(10):
            BrainContinuity.observe(self.store, "谢谢你，今天好开心喜欢你", "嗯。", mood_tag="happy", now_ms=t0)
        st_day = BrainContinuity.load(self.store, now_ms=t0)
        self.assertLessEqual(abs(st_day["tone"] - 0.5), BrainContinuity.DAY_CAP + 1e-6)
        self.assertGreater(st_day["tone"], 0.5)

        # 12 hours later -> halfway back toward neutral
        st_12h = BrainContinuity.load(self.store, now_ms=t0 + 12 * 3600 * 1000)
        expected_tone = 0.5 + (st_day["tone"] - 0.5) * 0.5
        self.assertAlmostEqual(st_12h["tone"], expected_tone, places=4)
        self.assertAlmostEqual(st_12h["mood"], st_day["mood"] * 0.5, places=4)

        # Initiative daily limit (2/day + refused stops immediately)
        self.assertTrue(BrainContinuity.initiative_ok(self.store, t0))
        BrainContinuity.initiative_used(self.store, t0)
        BrainContinuity.initiative_used(self.store, t0)
        self.assertFalse(BrainContinuity.initiative_ok(self.store, t0))
        BrainContinuity.initiative_refused(self.store, t0 + 86400 * 1000)
        self.assertFalse(BrainContinuity.initiative_ok(self.store, t0 + 86400 * 1000))

    def test_store_fts_tombstone_and_identity_rollback(self) -> None:
        doc = self.store.ensure_identity("zh")
        h1 = doc.sha256()
        doc.notes.append({"text": "喜欢用 CardputerZero 做实验"})
        self.store.save_identity(doc, reason="add_note")
        vers = self.store.list_identity_versions()
        self.assertGreaterEqual(len(vers), 1)
        self.assertTrue(self.store.rollback_identity(vers[0]["rev"]))
        self.assertEqual(self.store.get_identity().sha256(), h1)

        # Fact tombstone prevents re-insertion of forgotten key/content
        self.assertTrue(self.store.put_fact("drink", "Dr Pepper"))
        self.assertTrue(self.store.forget_fact("drink"))
        self.assertFalse(self.store.put_fact("drink", "Dr Pepper"))

        # Bigram FTS5 search over Chinese transcript
        for i in range(10):
            txt = f"第{i}次五电平逆变器仿真成功了" if i == 1 else f"日常闲聊第{i}句"
            self.store.append_turn("user", txt, zh_text=txt, at_ms=1_730_000_000_000 + i * 1000)
        hits = self.store.search_events_fts("五电平逆变器", limit=4)
        self.assertTrue(any("五电平逆变器" in h["text"] for h in hits))

        prompt = BrainPrompt.assemble(self.store, "还记得上次五电平逆变器吗？")
        self.assertGreaterEqual(len(prompt["messages"]), 3)
        self.assertEqual(len(prompt["budget"]["books"]), 4)

    def test_thinking_policy_parity(self) -> None:
        self.assertFalse(ThinkingPolicy.decide("你好呀", "auto").thinking)
        self.assertEqual(ThinkingPolicy.decide("你好呀", "auto").reason, "simple")
        self.assertTrue(ThinkingPolicy.decide("为什么电容电压会自均压？", "auto").thinking)
        self.assertEqual(ThinkingPolicy.decide("为什么电容电压会自均压？", "auto").reason, "causal")
        self.assertTrue(ThinkingPolicy.decide("帮我算一下 12 * 34", "auto").thinking)
        self.assertTrue(ThinkingPolicy.decide("如果有一天我真的变成人了，我还是我吗", "auto").thinking)
        self.assertEqual(ThinkingPolicy.decide("如果有一天我真的变成人了，我还是我吗", "auto").reason, "self_reflection")
        self.assertFalse(ThinkingPolicy.decide("为什么？", "never").thinking)

    def test_bilingual_stream_parser_partial_tags(self) -> None:
        p = BilingualStreamParser(bilingual_lock=True)
        chunks = [
            "[EMO tsu",
            "ndere]別に気にしてないわよ。\n[Z",
            "H]我才没有",
            "在意呢。[/Z",
            "H]\n[EMO shy]…ふん。\n[ZH]……哼。[/ZH]",
        ]
        spoken: list[tuple[str, str]] = []
        for ch in chunks:
            p.feed(ch)
            shown = p.display_text(final=False)
            self.assertNotIn("[EMO", shown)
            self.assertNotIn("[ZH]", shown)
            self.assertNotIn("[/ZH", shown)
            spoken.extend(p.pop_speakable_sentences(final=False))

        fin = p.finish()
        spoken.extend(fin["speak_segments"])
        self.assertEqual(fin["emotion"], "shy")
        self.assertIn("我才没有在意呢。", fin["zh"])
        self.assertIn("……哼。", fin["zh"])
        self.assertEqual(spoken[0], ("別に気にしてないわよ。", "tsundere"))
        self.assertEqual(spoken[1], ("…ふん。", "shy"))


if __name__ == "__main__":
    unittest.main()
