"""Search, paired sampling, and real-run boundary checks."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import numpy as np
import torch
from fit import load_runs, train
from recount import PAIR, bounds, compare, exact_p, read_rows
from search import Search, alternatives, boundary, restricted, same_root, select
from sts2env.protocol import ActionKind as A
from sts2env.protocol import DecisionKind as D
from sts2env.protocol import Obs, Zone
from sts2env.protocol import TokenKind as T
from value import NAMES, RunValue, features


def root():
    h = np.zeros(34, dtype=np.int32)
    h[[1, 3, 7, 11]] = [D.COMBAT, 4, 7, 1]
    tok = np.zeros((3, 5), dtype=int)
    tok[1:, 1] = 24
    feats = np.zeros((3, 30))
    feats[:, 0] = [0, 1, 3]
    feats[0, 11] = 4
    actions = np.array([[A.END_TURN, 0], [A.USE_POTION, 1], [A.USE_POTION, 2], [A.USE_POTION, 2]])
    return Obs(h, tok, feats, np.zeros((3, 2)), actions, np.zeros((4, 20)))


class SearchTests(unittest.TestCase):
    def test_slot_identity_targets_and_native_ties(self):
        o, raw = root(), np.array([1.0, 4.0, 2.0, 3.0])
        arms = alternatives(o, raw)
        self.assertEqual(set(arms), {"ppo", "0000", "0001", "0100", "now:3"})
        self.assertEqual(arms["now:3"][1], 3)
        self.assertEqual(restricted(o, raw, arms["0001"][0]), 3)
        self.assertEqual(restricted(o, raw, arms["0000"][0]), 0)
        self.assertEqual(select([{"ppo": 0.4, "hold": 0.4}])["choice"], "ppo")

    def test_paired_regret(self):
        decision = select([{"ppo": 0.0, "hold": 0.4}, {"ppo": 0.6, "hold": 0.4}])
        self.assertEqual(decision["choice"], "hold")
        self.assertAlmostEqual(decision["regret"]["ppo"], 0.1)
        self.assertAlmostEqual(decision["paired_se"], 0.3)

    def test_resampling_is_paired_and_stops_before_rewards(self):
        o = root()
        sim = Mock()
        sim.start.return_value = o
        sim.step.return_value = SimpleNamespace(done=False, in_combat=False, num_actions=2, stuck=False)
        value = Mock()
        value.score.return_value = 0.4
        search = Search(None, sim, value, 2)
        result = search.probe(o, "a", [1], {"ppo": ({}, 1), "now:3": ({}, 3)})
        samples = [x.args[-1] for x in sim.start.call_args_list]
        self.assertEqual(samples[::2], samples[1::2])
        self.assertNotEqual(samples[0], samples[2])
        self.assertEqual(result["choice"], "ppo")
        self.assertEqual(value.score.call_count, 4)
        self.assertEqual(sim.step.call_count, 4)

    def test_replay_mismatch_aborts_pair(self):
        a, b = root(), root()
        b.header[12:15] = 92
        self.assertTrue(same_root(a, b))
        b.tok_feats[0, 4] = 1
        sim = Mock()
        sim.start.return_value = b
        result = Search(None, sim, None, 2).probe(a, "s", [], {"ppo": ({}, 1)})
        self.assertEqual(result["fallback"], "root_mismatch")
        sim.step.assert_not_called()

    def test_boundary_next_boss(self):
        a, b = root(), root()
        self.assertFalse(boundary(a, b))
        b.header[7] += 1
        self.assertTrue(boundary(a, b))

    def test_draw_pile_permutation_keeps_all_visible_attributes(self):
        a, b = root(), root()
        for o in (a, b):
            o.cand_ints[:, 1] = 0
            o.tok_ints[1:, 0] = T.CARD
            o.tok_ints[1:, 2] = Zone.DRAW
            o.tok_ints[1, 4] = 647
        b.tok_ints[1:] = b.tok_ints[[2, 1]]
        b.tok_feats[1:] = b.tok_feats[[2, 1]]
        self.assertTrue(same_root(a, b))
        b.tok_ints[2, 4] = 0
        self.assertFalse(same_root(a, b))
        b.tok_ints[2, 4] = 647
        a.cand_ints[1, 1] = b.cand_ints[1, 1] = 1
        self.assertFalse(same_root(a, b))


def observation():
    vocab = (
        (Path(__file__).resolve().parents[2] / "engine/catalog/vocab.txt")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    fire = vocab.index("POTION.FIRE_POTION")
    h = np.zeros(34, dtype=np.int32)
    h[6:11] = [1, 24, 20, 75, 100]
    tokens = np.array(
        [
            [T.GLOBAL, 0, Zone.NONE, -1, 0],
            [T.POTION, fire, Zone.ALLY, -1, 0],
            [T.POTION, fire, Zone.ALLY, -1, 0],
            [T.POTION, fire, Zone.OFFER, -1, 0],
        ]
    )
    tf = np.zeros((4, 30), dtype=np.float32)
    tf[0, 11] = 4
    tf[1:3, 0] = [1, 3]
    return Obs(h, tokens, tf, np.zeros((4, 2)), np.zeros((0, 5)), np.zeros((0, 20)))


class RunValueTests(unittest.TestCase):
    def test_public_features_and_inventory(self):
        o = observation()
        x = dict(zip(NAMES, features(o), strict=True))
        self.assertEqual(x["stock"], 2)
        self.assertEqual(x["POTION.FIRE_POTION"], 2)
        o.tok_priv[:] = 9
        o.tok_feats[0, 19] = 0.8
        o.tok_ints[3, :3] = T.RELIC, 0, Zone.OFFER
        self.assertEqual(features(o), list(x.values()))
        o.header[11] = 1
        self.assertEqual(features(o)[NAMES.index("in_combat")], 1)

    def test_train_and_terminal_score(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for i in range(8):
                o = observation()
                o.header[8] = 65 if i % 2 else 10
                row = {"seed": f"g{i}", "won": bool(i % 2), "states": [features(o)] * 2}
                (root / f"g{i}.json").write_text(json.dumps(row), encoding="utf-8")
            report = train(root, root / "fit")
            self.assertEqual((report["runs"], report["states"], report["folds"]), (8, 16, 4))
            self.assertLess(report["oof"]["brier"], report["oof_constant"]["brier"])
            model = RunValue.load(root / "fit/model.json")
            p = model.score(o)
            o.header[8] = 10
            self.assertLess(model.score(o), p)
            o.header[4] = 1
            self.assertEqual(model.score(o), 0)
            o.header[5] = 1
            self.assertEqual(model.score(o), 1)
            o.header[15] = 1
            with self.assertRaises(ValueError):
                model.score(o)

    def test_duplicate_seed(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("a", "b"):
                (root / f"{name}.json").write_text(
                    json.dumps({"seed": "same", "states": [features(observation())], "won": False}),
                    encoding="utf-8",
                )
            with self.assertRaisesRegex(ValueError, "Duplicate seed"):
                load_runs(root)


class RecountTests(unittest.TestCase):
    def test_discordant_pairs(self):
        self.assertEqual(exact_p(0, 0), 1)
        self.assertEqual(exact_p(3, 8), 0.2265625)
        self.assertEqual(exact_p(3, 8), exact_p(8, 3))
        self.assertAlmostEqual(exact_p(88, 137), 0.0013221270635353569)

    def test_same_denominator_for_both_policies(self):
        win, loss = {"won": True}, {"won": False}
        rows = [
            {"ppo": win, "v4": loss, "ABC": win},
            {"ppo": loss, "v4": win, "ABC": None},
            {"ppo": win, "v4": win, "ABC": loss},
            {"ppo": None, "v4": win, "ABC": win},
        ]
        self.assertEqual(compare(rows, (*PAIR, "ABC")), (2, 2, 1, 0, 1))
        self.assertEqual(compare(rows, PAIR), (3, 2, 2, 1, 1))
        self.assertEqual(bounds(rows), (0, 1))

    def test_unknown_wins_are_not_losses(self):
        rows = [{"ppo": {"won": True}, "v4": None}, {"ppo": None, "v4": None}]
        self.assertEqual(bounds(rows), (-2, 1))
        with self.assertRaisesRegex(ValueError, "No completed pairs"):
            compare(rows, PAIR)

    def test_missing_or_repeated_seed(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "runs.zip"
            row = {
                "seed": "V4E000144",
                "worlds": 2,
                "errors": {"ppo": "limit", "v4": "limit"},
                "ppo": None,
                "v4": None,
            }
            with ZipFile(path, "w") as archive:
                archive.writestr("V4E000144.json", json.dumps(row))
            with self.assertRaisesRegex(ValueError, "range"):
                read_rows([path], PAIR, 144, 2)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                read_rows([path, path], PAIR, 144, 1)

    def test_malformed_result(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "runs.zip"
            run = {"seed": "V4E000144", "won": "0", "done": True}
            with ZipFile(path, "w") as archive:
                archive.writestr(
                    "V4E000144.json",
                    json.dumps({"seed": run["seed"], "worlds": 2, "errors": {}, "ppo": run, "v4": run}),
                )
            with self.assertRaisesRegex(ValueError, "Invalid outcome"):
                read_rows([path], PAIR, 144, 1)


if __name__ == "__main__":
    torch.set_num_threads(1)
    unittest.main()
