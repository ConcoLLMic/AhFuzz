# AhFuzz: Agentic Hybrid Fuzzer

**Paper**: [NDSS 2027](assets/ahfuzz.pdf)

---

AhFuzz (Pronounced *Ahh-Fuzz*) is an agentic hybrid fuzzer for C/C++ programs.
It is built on top of [ConcoLLMic](https://github.com/ConcoLLMic/ConcoLLMic), the LLM-agent-based concolic executor, and [AFL++](https://aflplus.plus).
It runs both on the same target and shares their coverage and test inputs, so each covers for the other's weaknesses:

* **AFL++** is fast and cheap. It mutates inputs by the thousands, but it is blind to the structure of the program and stalls on complex conditions.
* **ConcoLLMic** reasons about a path, summarizes its constraints in natural language, and solves them to produce a new input that goes down another path. This is precise, but every round costs LLM calls and minutes of wall-clock time.

Beyond running the two side by side, AhFuzz adds:

* **An orchestrator agent** that sheperds the testing campaign.
Instead of "fuzz until stuck, then call the symbolic executor", an LLM agent looks at the source, the coverage and the history of the campaign, and decides what to do next: set a goal, pick the seeds to start from, and choose AFL++ or ConcoLLMic for the job.
* **No instrumentation pass.**
Instead of using an LLM instrumentation pass as in [ConcoLLMic](https://github.com/ConcoLLMic/ConcoLLMic#phase-1-instrumentation), AhFuzz uses a `gcov`-based integrated coverage metric so you only need standard fuzzing/`gcov` builds of your program.
* **Synced coverage and state.**
Coverage is tracked per source line, and inputs from either tool land in one seed pool, mapped to the lines they cover, so a fuzzer-found input can seed symbolic reasoning, and the other way around.

---

## Design and Results

Most hybrid fuzzers are *fuzzer-centric*: the fuzzer drives the campaign, and calls symbolic execution as a fallback. This biases exploration and wastes time waiting for the stall.
AhFuzz instead treats the two testers as equals, and employs one orchestrator to coordinate them.

On 16 real-world subjects, AhFuzz reached 84%–166% more branch coverage than state-of-the-art hybrid fuzzers and AFL++ configurations, and halves the cost of ConcoLLMic while achieving higher coverage.
See [paper](assets/ahfuzz.pdf) for more details.

### How It Works

<img src="./assets/system.png" width="720">

A test campaign is a loop run by the orchestrator:

1. **Look.** The orchestrator reads the current state: the source, the line coverage so far, and the list of earlier goals and what each achieved.
2. **Decide.** It writes a goal in natural language and chooses seeds from the seed pool that fit the goal, using the coverage browser and seed search.
3. **Dispatch.** It starts either an AFL++ session (many seeds, a time budget) or a ConcoLLMic run (one seed, solved towards the goal).
4. **Update.** New inputs are replayed on the gcov build. Coverage and the seed pool are updated, and the tester's summary goes back to the orchestrator.
5. **Reflect.** The orchestrator records what the round achieved, for example "diminishing returns: fuzzing has exhausted this module", and the loop continues.

---

## Getting Started

### Prerequisites

- Linux (recommended), macOS (ligtly tested on arm64)
- Python 3.10+
- [AFL++](https://github.com/AFLplusplus/AFLplusplus) (`afl-fuzz` and `afl-cc`/`afl-c++` on your `PATH`)
- GCC/G++ with `gcov`
- `lcov` (used by `afl-cov`) and `gcovr`
- An [Anthropic API key](https://console.anthropic.com/). By default AhFuzz uses Claude Sonnet 5 for both the orchestrator and ConcoLLMic. You can change the model in `setup_model()` in [`ACE.py`](ACE.py).

### Installation

```bash
git clone --recurse-submodules https://github.com/ConcoLLMic/AhFuzz.git
cd AhFuzz
# if you cloned without --recurse-submodules:
#   git submodule update --init

# 1. Python environment
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt   # optional: tests and linters

# 2. afl-cov (git submodule of AFLplusplus/afl-cov), which maps AFL++ seeds to
#    source-line coverage. Apply our patch first, then install.
git -C afl-cov apply ../afl-cov.patch
sudo make -C afl-cov install

# 3. API key
export ANTHROPIC_API_KEY="your_api_key_here"
```

---

## Using AhFuzz on Your Own Target

AhFuzz needs **two builds of the same source**, an initial seed, and a small AFL++ config.

**1. Build with AFL++.** This is the binary the fuzzer runs. Compile with `afl-cc`/`afl-c++`, ideally with sanitizers:

```bash
AFL_USE_ASAN=1 AFL_USE_UBSAN=1 make CC=afl-cc CXX=afl-c++
```

**2. Build with gcov.** AhFuzz replays every generated input on this build to get source-line coverage:

```bash
make CFLAGS='--coverage' CXXFLAGS='--coverage' LDFLAGS='--coverage'
```

**3. Provide an initial seed.** Pass either a seed file (`--seed_file`) or a small Python generator (`--seed_generator`) that writes a file named `seed` in the working directory:

```python
def generate_seed_file():
    with open("seed", "w") as f:
        f.write("{}")
```

The execution command (`--exec_cmd`) is the command line that runs the target, with `seed` standing for the input file. It may contain environment variables and `< seed` redirection.

**4. Write an AFL++ config.**

```json
{
  "afl_fuzz_command": "afl-fuzz",
  "afl_cov_command": "afl-cov",
  "afl_root": "./build_afl",
  "afl_flags": { "-t": 50 },
  "afl_env_vars": {
    "AFL_SKIP_CPUFREQ": "1",
    "AFL_I_DONT_CARE_ABOUT_MISSING_CRASHES": "1",
    "AFL_AUTORESUME": "1"
  }
}
```

`afl_root` is the directory of the AFL++ build. Paths in `--exec_cmd` are resolved relative to it when fuzzing and relative to `--project_dir` for the gcov build, so the two trees must have the same layout. `afl_flags` and `afl_env_vars` are passed to `afl-fuzz`.

**5. Run.**

```bash
python3 ACE.py run \
    --project_dir <gcov build dir> \
    --exec_cmd "<path/to/binary> seed" \
    --seed_file <initial seed> \
    --out ./out/ \
    --ext_cov \
    --selection llm \
    --afl_config <afl_config.json> \
    --plateau_slot 30
```

`--plateau_slot 30` stops the campaign after 30 minutes without coverage improvement. You can also stop it any time with `Ctrl-C`, or bound it with `--rounds N`.

**Output** (in `./out/`):

| Path | Content |
|---|---|
| `ConcoLLMic_*.log` | Full execution log, including the orchestrator's goals and achievements |
| `coverage_summary.csv` | Line and branch coverage over time |
| `queue/` | Test cases generated by symbolic reasoning, with metadata |
| `afl_dir/` | AFL++ session directories (`<id>/default/queue`, crashes, ...) |

To view LLM token and cost statistics for a finished campaign:

```bash
python3 ACE.py run_data --out_dir ./out/
```

> **Cost note**: every orchestrator step and every symbolic-reasoning round calls the LLM. Use `--rounds` or `--plateau_slot` to bound spend.

---

## Command Reference

```
python3 ACE.py <subcommand> [options]
```

| Subcommand | Purpose |
|---|---|
| `run` | Run a testing campaign (options below) |
| `replay` | Replay generated test cases on a coverage-instrumented build and record coverage over time |
| `run_data` | Summarize LLM token usage and cost of a finished campaign |
| `instrument` | Source-level instrumentation for ConcoLLMic's standalone mode (not needed with `--ext_cov`) |
| `instrument_data` | Summarize instrumentation cost |

Main `run` options:

| Option | Description |
|---|---|
| `--project_dir` | Directory of the (gcov-built) project |
| `--exec_cmd` | Command to execute the target; `seed` stands for the input file |
| `--seed_file` / `--seed_generator` | Initial seed, as a file or as a Python generator (exactly one) |
| `--out` | Output directory (must be empty or new) |
| `--resume_in` | Resume from the output directory of a previous run (replaces `--exec_cmd`) |
| `--selection` | `llm` is the orchestrated hybrid mode described here. `random` and `dfs` are plain ConcoLLMic seed selection, without AFL++ |
| `--afl_config` | AFL++ config file (required for hybrid fuzzing) |
| `--ext_cov` | Use external coverage (gcov) instead of ConcoLLMic's own instrumentation. Use this with AhFuzz |
| `--rounds` | Stop after N orchestration rounds |
| `--plateau_slot` | Stop after N minutes without coverage improvement (only if `--rounds` is not given) |
| `--timeout` | Per-execution timeout of the target, in seconds (default 3) |
| `--parallel_num` | Number of test cases ConcoLLMic generates in parallel (default 5) |
| `--cov_interval` | Coverage collection interval in minutes (default 2) |

See [`app/README.md`](app/README.md) for all options.

---

## Reproducing the Evaluation

See [`experiments/README.md`](experiments/README.md) for details.

---

## Citation

```bibtex
@inproceedings{ahfuzz,
  title     = {Agentic Orchestration for Hybrid Fuzzing},
  author    = {Luo, Zhengxiong and Zhao, Huan and Zafar, Mehtab and Cadar, Cristian and Roychoudhury, Abhik},
  booktitle = {Network and Distributed System Security (NDSS) Symposium},
  year      = {2027}
}
```
