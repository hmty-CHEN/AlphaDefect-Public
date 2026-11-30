"""Tests for the training-side default of the reset flag "canonical_draw" (config.resolve_canonical_draw, TrainConfig.cut_flags).

A fresh run sends the flag; a run that continues from a checkpoint keeps what its config.json recorded, and stays off when it
recorded nothing, so a network trained on true pile order keeps seeing the frames it was trained on. An explicit true / false
wins either way. No engine, no GPU.

    .venv/bin/python -I tools/test_canonical_draw_config.py
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))
from sts2rl.config import TrainConfig, resolve_canonical_draw


class CanonicalDrawConfigTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.run = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _continued(self, config):
        (self.run / "latest.pt").write_bytes(b"")
        if config is not None:
            (self.run / "config.json").write_text(json.dumps(config), encoding="utf-8")

    def test_fresh_run_is_on(self):
        self.assertEqual(resolve_canonical_draw(None, self.run)[0], True)
        (self.run / "config.json").write_text("{}", encoding="utf-8")       # a config.json alone is not a checkpoint
        self.assertEqual(resolve_canonical_draw(None, self.run)[0], True)

    def test_old_checkpoint_stays_off(self):
        for config in (None, {}, {"loop_cut": True}, {"canonical_draw": None}, {"canonical_draw": False}):
            with self.subTest(config=config):
                self._continued(config)
                self.assertEqual(resolve_canonical_draw(None, self.run)[0], False)
        (self.run / "config.json").write_text("not json", encoding="utf-8")
        self.assertEqual(resolve_canonical_draw(None, self.run)[0], False)

    def test_continued_run_keeps_its_record(self):
        self._continued({"canonical_draw": True})
        self.assertEqual(resolve_canonical_draw(None, self.run)[0], True)

    def test_explicit_value_wins(self):
        self.assertEqual(resolve_canonical_draw(False, self.run)[0], False)     # fresh run, forced off
        self._continued({})
        self.assertEqual(resolve_canonical_draw(True, self.run)[0], True)       # old checkpoint, forced on
        self._continued({"canonical_draw": True})
        self.assertEqual(resolve_canonical_draw(False, self.run)[0], False)

    def test_reset_flags(self):
        cfg = TrainConfig()
        self.assertIsNone(cfg.canonical_draw)
        self.assertEqual(cfg.cut_flags(), {})                                   # unresolved counts as off: requests unchanged
        cfg.canonical_draw = False
        self.assertEqual(cfg.cut_flags(), {})
        cfg.canonical_draw = True
        self.assertEqual(cfg.cut_flags(), {"canonical_draw": True})
        self.assertEqual(cfg.cut_flags(evaluating=True), {"canonical_draw": True})
        cfg.loop_cut, cfg.stall_turns = True, 8
        self.assertEqual(cfg.cut_flags(), {"loop_cut": True, "stall_turns": 8, "canonical_draw": True})
        self.assertIs(json.loads(json.dumps(cfg.to_dict()))["canonical_draw"], True)   # what the next launch reads back


if __name__ == "__main__":
    unittest.main(verbosity=2)
