# Reproducing Experiments

## Getting Started

**Prerequisites:** Docker with Compose, and an Anthropic API key for the LLM-based tools.

First, initialize the `afl-cov` submodule:

```bash
# Auto-navigate to root and initialize
cd $(git rev-parse --show-toplevel) && git submodule update --init
```

Then build the base images once:

```bash
cd experiments/benchmark

# AFL++ base image
docker build -f aflplusplus-common.Dockerfile -t aflplusplus:latest .

# AhFuzz base image
docker-compose build ahfuzz-base

# Base images of the comparison tools (optional)
docker-compose build symsan cofuzz muse
```

---

## Running AhFuzz

```bash
cd experiments/benchmark

TIMEOUT=48h ANTHROPIC_API_KEY="your_api_key" \
docker-compose up --build \
    --scale bc-ahfuzz=1 \
    bc-ahfuzz
```

**Note**: `48h` here is the upper bound of the runtime. By default, AhFuzz automatically terminates after 30 minutes of coverage plateau.

---

## Running Comparison Tools

### Available Comparison Tools

- `bc-aflplusplus` — AFL++ fuzzer (parallel mode, 2 instances)
- `bc-symsan-afl` — SymSan++ hybrid fuzzer
- `bc-cofuzz` — CoFuzz
- `bc-muse` — MEUZZ

**Note**: Every tool is built from the Dockerfiles in this directory, on top of the base images built above.

### Example: Running All Tools on `bc`

Run 5 parallel instances of each comparison tool for 48 hours:

```bash
cd experiments/benchmark

TIMEOUT=48h docker-compose up --build \
    --scale bc-aflplusplus=5 --scale bc-symsan-afl=5 \
    --scale bc-cofuzz=5 --scale bc-muse=5 \
    bc-aflplusplus bc-symsan-afl bc-cofuzz bc-muse
```

---

## Cleanup

Stop and remove all containers:

```bash
docker-compose down
```

---

## Benchmark Directory Organization

The subject directory contains:
- Dockerfiles for each tool
- `run.sh`, the entrypoint that launches the selected tool for the given time budget and collects coverage
- `afl_config.json`, the AFL++ configuration used by AhFuzz
- Seed inputs in `seeds/`
- `coverage.sh`, which collects line and branch coverage with gcov
- `seed_execs/bc.py`, an alternative seed generator (for `--seed_generator` mode; the Docker runs use `seeds/in` via `--seed_file`)

Shared files in `benchmark/`:
- `docker-compose.yml`, which defines all services
- `*-common.Dockerfile`, the base images

## Results

Results are stored under `<target>/results/<tool>-<MMDDHHMI>-<host>/` after execution:

```
<target>/results/
└── <tool>-<MMDDHHMI>-<host>/
    ├── input/                        # Copy of the seed directory
    └── output/                       # Test cases, logs, and coverage data
```
