"""Recount the archived Defect A10 potion search comparisons with the standard library."""

import argparse
import json
import math
from pathlib import Path
from zipfile import ZipFile

PAIR = ("ppo", "v4")


def read_rows(files, arms, offset, size):
    rows = {}
    for path in files:
        with ZipFile(path) as archive:
            for info in archive.infolist():
                if info.filename == "manifest.json":
                    continue
                row = json.loads(archive.read(info))
                seed = row["seed"]
                if seed in rows or info.filename != f"{seed}.json" or row["worlds"] != 2:
                    raise ValueError(f"Invalid or duplicate record {seed}")
                if set(row["errors"]) != {k for k in arms if row[k] is None}:
                    raise ValueError(f"Inconsistent missing outcomes for {seed}")
                for k in arms:
                    run = row[k]
                    if run is not None and (
                        run["seed"] != seed
                        or run["done"] is not True
                        or not isinstance(run["won"], bool)
                    ):
                        raise ValueError(f"Invalid outcome for {seed} {k}")
                rows[seed] = row
    if rows.keys() != {f"V4E{i:06d}" for i in range(offset, offset + size)}:
        raise ValueError(f"Unexpected seed range starting at {offset}")
    return rows


def cohorts(records):
    base = records / "potion_1024/runs"
    reference = json.loads((base / "manifest.json").read_bytes())
    for name, folder, offset, size, arms in [
        ("early", "potion_batch", 16, 128, (*PAIR, "paired")),
        ("pilot", "potion_v42", 144, 64, (*PAIR, "A", "B", "C", "AB", "AC", "BC", "ABC")),
        ("retest", "potion_1024", 208, 1024, (*PAIR, "ABC")),
    ]:
        if name == "retest":
            manifest = reference
            files = sorted(base.glob("*.zip"))
        else:
            files = [records / folder / "runs.zip"]
            with ZipFile(files[0]) as archive:
                manifest = json.loads(archive.read("manifest.json"))
        if (manifest["offset"], manifest["runs"], manifest["worlds"]) != (offset, size, 2):
            raise ValueError(f"Unexpected configuration for {name}")
        if tuple(manifest.get("arms", arms)) != arms:
            raise ValueError(f"Unexpected arms for {name}")
        # The early comparison used a different Rust build.
        for key in PAIR if name == "early" else (*PAIR, "engine"):
            if manifest["hashes"][key] != reference["hashes"][key]:
                raise ValueError(f"{key} changed in {name}")
        yield name, arms, read_rows(files, arms, offset, size)


def exact_p(gained, lost):
    n = gained + lost
    tail = sum(math.comb(n, i) for i in range(min(gained, lost) + 1))
    return min(1.0, 2 * tail / 2**n)


def compare(rows, required):
    pairs = [(r["ppo"]["won"], r["v4"]["won"]) for r in rows if all(r[k] is not None for k in required)]
    if not pairs:
        raise ValueError("No completed pairs")
    gained, lost = pairs.count((False, True)), pairs.count((True, False))
    both = pairs.count((True, True))
    return len(pairs), both + lost, both + gained, gained, lost


def bounds(rows):
    # Assign each unknown outcome both ways while retaining every known result.
    def wins(k, missing):
        return sum(missing if r[k] is None else r[k]["won"] for r in rows)

    return wins("v4", 0) - wins("ppo", 1), wins("v4", 1) - wins("ppo", 0)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("records", type=Path, help="pinned fork's experiments directory")
    args = cli.parse_args()
    for name, arms, data in cohorts(args.records):
        rows = data.values()
        for label, required in [("all arms", arms), ("PPO/V4", PAIR)]:
            n, ppo, v4, gained, lost = compare(rows, required)
            print(
                f"{name} ({label}) n={n}/{len(rows)} PPO={ppo} V4={v4} "
                f"delta={100 * (v4 - ppo) / n:+.2f} pp V4-only={gained} PPO-only={lost} "
                f"exact p={exact_p(gained, lost):.6g}"
            )
        lo, hi = bounds(rows)
        print(
            f"  All seeds, missing-outcome bounds [{100 * lo / len(rows):+.2f}, {100 * hi / len(rows):+.2f}] pp"
        )


if __name__ == "__main__":
    main()
