"""Check individual PPO/V4 pairs with the archived Rust experiment build."""

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

import torch
from recount import cohorts
from search import Search, boundary
from sim_pimc import MODE_RUN, ModelEvaluator
from sts2env.env import RUST_BIN, Sts2Env
from sts2env.protocol import ActionKind as A
from sts2env.protocol import parse
from sts2rl.catalog import Catalog
from sts2rl.content import content_table
from sts2rl.model import ModelConfig, PolicyValueNet, load_state
from value import RunValue

VERSION = "v0.111.0"


class Agent:
    def __init__(self, ckpt):
        blob = torch.load(ckpt, weights_only=True, map_location="cpu")
        cfg = ModelConfig(**blob["config"]["model"])
        net = PolicyValueNet(cfg)
        # Use the Defect checkpoint's catalog only in this local evaluator.
        names, table = content_table(cfg.vocab_size, VERSION, cfg.content_enchant, cfg.content_upgrade)
        net.content_names = names
        net.content_table = torch.from_numpy(table)
        net.content_proj = torch.nn.Linear(len(names), cfg.d, bias=False)
        load_state(net, blob["state"], blob.get("content_names"))
        self.ev = ModelEvaluator(net.eval(), strip_priv=True, infer={"threads": 1})
        self.vocab = Catalog(VERSION).vocab
        self.cache = {}

    def raw(self, o):
        # Exclude process counters from the inference cache key.
        cache_key = hashlib.blake2b(digest_size=16)
        for a in (o.header[:12], o.header[15:], o.tok_ints, o.tok_feats, o.cand_ints, o.cand_feats):
            cache_key.update(a.tobytes())
        key = cache_key.digest()
        if key not in self.cache:
            if len(self.cache) >= 4096:
                self.cache.clear()
            logits, _ = self.ev.forward([o], [MODE_RUN])
            self.cache[key] = logits[0, : o.num_actions].numpy().copy()
        return self.cache[key]


def decode(frame):
    # The bundled Rust server writes v10 with the v12 binary widths. Preserve
    # its true version and leave unavailable newer features zero padded.
    if struct.unpack_from("<i", frame)[0] != 10:
        raise ValueError("Expected the v10 Rust experiment binary")
    o = parse(struct.pack("<i", 12) + frame[4:])
    o.header[0] = 10
    return o


class UnresolvedRun(RuntimeError):
    """No outcome, so this seed cannot be used as a supervised label."""


class RunEnv(Sts2Env):
    def request(self, req):
        self._proc.send(req)
        return decode(self._proc.recv())

    def start(self, seed, tape=(), sample=None):
        req = {
            "op": "reset",
            "mode": "run",
            "character": "DEFECT",
            "ascension": 10,
            "seed": seed,
            "route_summary": True,
        }
        if sample is not None:
            req.update(replay=list(tape), reseed=sample, sample_rewards=True)
        return self.request(req)

    def step(self, action):
        return self.request({"op": "step", "action": int(action)})


def check(o):
    if o.stuck or (not o.done and not o.num_actions):
        raise UnresolvedRun(f"Unresolved run at floor {o.floor}")


def choose(agent, o):
    return 0 if o.num_actions == 1 else int(agent.raw(o).argmax())


def play(agent, env, seed, search=None):
    o = env.start(seed)
    check(o)
    tape, used, plans = [], [], []
    while not o.done:
        if len(tape) >= 6000:
            raise UnresolvedRun(f"6000 actions at floor {o.floor}, decision {o.decision.name}")
        j = choose(agent, o)
        if search is not None:
            j = search.action(o, seed, tape, j, plans)
        if o.cand_ints[j, 0] == A.USE_POTION:
            tok = o.cand_ints[j, 1]
            used.append([o.floor, len(tape), agent.vocab[o.tok_ints[tok, 1]]])
        tape.append(j)
        after = env.step(j)
        check(after)
        if search is not None and boundary(o, after):
            search.reset()
        o = after
    return {
        "seed": seed,
        "won": o.victory,
        "done": True,
        "floor": o.floor,
        "act": o.act + 1,
        "steps": len(tape),
        "used": used,
        "states": [],
        "plans": plans,
    }


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("records", type=Path, help="pinned fork's experiments directory")
    cli.add_argument("--ckpt", type=Path, required=True)
    cli.add_argument("--seeds", type=int, nargs="+", default=[155, 210])
    cli.add_argument(
        "--local-build", action="store_true", help="allow a rebuilt Rust binary with a different hash"
    )
    args = cli.parse_args()
    hashes = json.loads((args.records / "potion_1024/runs/manifest.json").read_bytes())["hashes"]
    model = args.records / "potion_v4/fit/model.json"
    if digest(args.ckpt) != hashes["ppo"] or digest(model) != hashes["v4"]:
        cli.error("Expected the archived checkpoint and continuation model")
    if digest(RUST_BIN) != hashes["engine"]:
        if not args.local_build:
            cli.error("Different engine. See README for the required sample_rewards build.")
        print("Different engine hash. Checking this build against the archive.", file=sys.stderr)
    expected = {}
    for name, _, rows in cohorts(args.records):
        if name != "early":
            expected.update(rows)
    seeds = [f"V4E{i:06d}" for i in args.seeds]
    if any(s not in expected or any(expected[s][k] is None for k in ("ppo", "v4")) for s in seeds):
        cli.error("Choose a resolved pilot or retest pair")
    torch.set_num_threads(1)
    torch.manual_seed(0)
    agent = Agent(args.ckpt)
    value = RunValue.load(model)
    for seed in seeds:
        agent.cache.clear()
        for key in ("ppo", "v4"):
            with RunEnv(engine="rust") as env, RunEnv(engine="rust") as sim:
                if "\n".join(env.vocab()).rstrip("\n") != "\n".join(agent.vocab).rstrip("\n"):
                    raise ValueError("Catalog vocabulary mismatch")
                search = Search(agent, sim, value, 2) if key == "v4" else None
                actual = play(agent, env, seed, search)
            archived = expected[seed][key]
            if actual != archived:
                fields = [k for k in actual.keys() | archived.keys() if actual.get(k) != archived.get(k)]
                raise ValueError(f"{seed} {key} differs in {fields}")
            print(seed, key, "matched", "clear" if actual["won"] else "loss", flush=True)


if __name__ == "__main__":
    main()
