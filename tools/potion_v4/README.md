# V4 potion search on fresh seeds · V4 药水搜索复测

**The small lead did not hold.** In the pilot, V4 cleared five more runs than greedy PPO.
In the fresh-seed retest it cleared 49 fewer. V4's rate changed little (15.79% to 15.48%).
The baseline moved from 7.02% to 20.47% across independent seed sets. Neither rate alone
explains the reversal. Both evaluations froze the same Defect A10 student and continuation model.

**小批次的领先没有复现。** 九组试验中 V4 多通关 5 局，新种子复测中少通关 49 局。
两批 V4 的通关率接近，原版从 7.02% 变为 20.47%。两批种子不同，不能据此推断原版变强。
两轮都冻结了故障机器人 A10 的策略网络和战后估值模型。

| Cohort / 批次 | Complete / 全组结算 | PPO | V4 | V4 − PPO (pp / 百分点) | V4 only / 仅 V4 | PPO only / 仅原版 | Exact p / 原始值 |
|---|---:|---:|---:|---:|---:|---:|---:|
| [Earlier 3 arms / 早期三组](https://github.com/linma922-ganla/AlphaDefect-Public/tree/304f256675d7154fac69527eaaefb26752658ab8/experiments/potion_batch) | 127/128 | 23 | 24 | +0.79 | 11 | 10 | 1.000 |
| [Pilot, 9 arms / 九组试验](https://github.com/linma922-ganla/AlphaDefect-Public/tree/304f256675d7154fac69527eaaefb26752658ab8/experiments/potion_v42) | 57/64 | 4 | 9 | +8.77 | 8 | 3 | 0.227 |
| [Retest, 3 arms / 三组复测](https://github.com/linma922-ganla/AlphaDefect-Public/tree/304f256675d7154fac69527eaaefb26752658ab8/experiments/potion_1024) | 982/1,024 | 201 | 152 | −4.99 | 88 | 137 | 0.00132 |

Each row uses the seeds where **all** strategies in that experiment finished. Tests are two-sided
exact McNemar tests on the discordant pairs. The earlier comparison used another Rust build.
Keep the rows separate. The [retest plan](https://github.com/linma922-ganla/AlphaDefect-Public/blob/d0acd8126390eade9b1e415c8882406d058849a2/experiments/potion_1024/plan.md)
specified two comparisons against PPO, including a separate ABC variant. The archived analysis
gives a Holm-adjusted p of 0.00264 for V4 and a paired bootstrap 95% interval of −8.04 to −2.04 pp
(20,000 resamples, unadjusted). The pilot interval included zero (−1.75 to +19.30 pp).

- **Same filter across batches.** Requiring only PPO and V4 to finish gives 10 vs 5 clears on 59 pilot
  seeds and 152 vs 202 on 986 retest seeds, V4 first. Even awarding every unresolved V4 run a win
  and every unresolved PPO run a loss leaves a 30-clear deficit over all 1,024 seeds.
- **Scope.** The project's [archived Rust simulator](../../rust-engine/) used observation format 10.
  Its results cannot be compared directly with the paper's headless game win rates. No independent
  PPO training runs were made, so the experiment cannot estimate training noise.

各行仅计入当轮所有策略均结算的种子。早期实验使用不同的 Rust 构建，三批分别报告。
表中为双侧精确 McNemar 检验。九组试验的配对 95% 区间为 −1.75 至 +19.30 个百分点。
复测方案有两项相对原版的主要比较，V4 经 Holm 校正后 p 为 0.00264。
按种子配对重采样 20,000 次得到的未校正 95% 区间为 −8.04 至 −2.04 个百分点。

只要求 V4 与 PPO 都结算时，小批次为 10 对 5（59 个种子），复测为 152 对 202（986 个种子）。
即使把复测中 V4 的未结算局全部判胜、原版的全部判负，V4 仍少赢 30 局。
本实验使用观测格式 10 的旧版 Rust 模拟器，通关率不能与论文的无头游戏引擎结果直接比较。
没有独立重复训练 PPO，无法据此估计训练噪声。

## What V4 changed · V4 的改动

At the first legal potion opportunity in each combat, [search.py](search.py) compares greedy play,
protecting subsets of occupied usable slots, and drinking one potion immediately with the target
preferred by PPO. Options share two resampled combat and reward continuations. A separate simulator
replays the prefix. Terminal outcomes score 0 or 1. Otherwise [value.py](value.py) scores the first
post-combat state. The highest mean wins, with ties favoring PPO. The real game uses its original
random stream. The experiment leaves out-of-combat choices to PPO.

[fit.py](fit.py) fits only the continuation predictor with regularized binary cross-entropy on 1,062
states from 63 completed runs. Four folds keep each seed together. Its held-out Brier score was
0.1855 vs 0.1814 for a constant training-fold mean (lower is better). V4 used 3.38 potions per run
on floors 1–16 vs 1.23 for PPO in the retest. Both findings motivate checking the value estimates
at early potion decisions. The data do not establish that early use caused the losses.

每场战斗首次能喝药时，V4 比较原版动作、保留不同槽位组合、立刻喝一瓶三类方案。
需要目标时沿用 PPO 的偏好。各方案在独立模拟器里共享两组重采样的战斗与奖励随机流。
整局结束按胜负计 1 或 0，否则用战后模型预测通关率。选择均值最高的方案，与原版并列时沿用原版。
真实对局保持原随机流，局外决策仍由 PPO 完成。

单独训练的是战后估值模型。63 局提供 1,062 个状态，按整局分四折。折外 Brier 分数为 0.1855，
略差于训练折常数基线的 0.1814（越低越好）。复测前 16 层 V4 场均用药 3.38 瓶，原版 1.23 瓶。
可以从前期估值偏差入手排查，现有数据无法判定提前用药导致失败。

## Reproduce · 复现

Run from the root of this checkout. The first step only reads data with standard-library Python 3.
It checks seed ranges, missing outcomes and manifest hashes, then reports both inclusion rules and
missing-outcome bounds. Full intervals and Holm corrections are in the linked reports.
在当前仓库根目录运行。第一步只用 Python 标准库读取原始归档，无需模型或游戏。
脚本核对种子、缺失记录和清单中的哈希，输出两种筛选口径及缺失结果的极端范围。区间和校正见上方报告。

```sh
R=out/v4-records
T=tools/potion_v4
git clone --filter=blob:none --no-checkout https://github.com/linma922-ganla/AlphaDefect-Public.git "$R"
git -C "$R" sparse-checkout set experiments/potion_batch experiments/potion_v4 experiments/potion_v42 experiments/potion_1024
git -C "$R" checkout --detach 304f256675d7154fac69527eaaefb26752658ab8
E="$R/experiments"
python3 -I "$T/recount.py" "$E"
```

Optional tests and refit (Python 3.12, NumPy 2.3.5, PyTorch 2.8 CPU). Use fresh output directories.
可选测试和重新拟合使用以上版本及全新输出目录。重放使用归档权重，避免不同平台拟合细节的影响。

```sh
export PYTHONPATH="$PWD/python:$PWD/tools"
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
python3 "$T/test_v4.py"
python3 -m zipfile -e "$E/potion_v4/train.zip" out/v4-train
python3 "$T/fit.py" --data out/v4-train --out out/v4-fit
```

Optional spot check with [student e](../../weights/README.md) at `$POTION_CKPT`.
Build the **pinned fork** for its reward resampling support. The replay script uses this checkout's Python
code and the archived value model. It checks the engine, checkpoint and auxiliary model hashes.
If a local rebuild changes the engine hash, pass `--local-build` after verifying the source revision.
The comparison still checks the full recorded outcomes, potion logs and search scores.
The defaults are the first discordant complete seed in each of the latter two cohorts.

可选实跑需将公开的 `student_e_v165018.pt` 路径设为 `POTION_CKPT`。编译下方固定版本的 Rust
代码以支持奖励重采样，Python 代码来自当前仓库。若本机构建的引擎哈希不同，核对源码版本后可加
`--local-build`，仍会逐项核对记录。默认复跑后两批中各自首个胜负不同的完整种子。

```sh
git -C "$R" sparse-checkout add rust-engine engine/catalog
CARGO_PROFILE_RELEASE_LTO=false cargo +1.99.1 build --locked --release --manifest-path "$R/rust-engine/Cargo.toml" -p sts2-serve
export STS2_RUST_BIN="$PWD/$R/rust-engine/target/release/sts2-serve"
python3 "$T/replay.py" "$E" --ckpt "$POTION_CKPT" --seeds 155 210
```

Expected / 预期结果  `V4E000155` V4 only / 仅 V4 通关 · `V4E000210` PPO only / 仅原版通关。
The [original batch runner](https://github.com/linma922-ganla/AlphaDefect-Public/blob/304f256675d7154fac69527eaaefb26752658ab8/tools/potion_act_batch.py)
and [full run instructions](https://github.com/linma922-ganla/AlphaDefect-Public/blob/304f256675d7154fac69527eaaefb26752658ab8/experiments/potion_1024/plan.md) remain in the fork.
完整批量运行程序及命令见上述链接。
