[简体中文](../README.md) · English

# trace-diff

Lightweight session diagnostics and diff tool for Coding Agents. Pinpoint **KV cache busts**, **tool-call thrashing**, and **context spikes** from local `.jsonl` / `.json` traces — inspect a single run or compare `Run A` vs `Run B` side by side.

![trace-diff interface preview](assets/preview.png)

## Highlights

- **Three targeted anomaly detectors**
  - **Cache Bust**: Detects sharp cache hit-rate drops or prefix invalidations and quantifies uncached re-prefill tokens.
  - **Thrashing**: Flags repeated edit/retry loops on the same target or consecutive failing tool calls with total burned tokens.
  - **Context Spike**: Isolates sudden single-step context jumps and estimates carry-forward inflation across subsequent steps.
- **Run A / Run B Diff**: Computes step, token, cache hit-rate, and reference cost deltas along with the first divergence step.
- **Multi-format trace parsing**: Auto-detects **Codex CLI**, **Claude Code**, **Antigravity / Transcript**, and open generic JSONL/JSON logs with malformed-line resilience.
- **Local & strictly read-only**: Pure Python 3 standard library at runtime. Local session discovery is strictly read-only; no traces ever leave your machine.

## Quick Start

### 1. Standalone Desktop App

```powershell
# Launch the standalone chromeless app window directly
python -m trace_diff --app

# Or build a single-file Windows executable at release\TraceDiff.exe
.\build_app.ps1
```

### 2. CLI

```bash
pip install .

# Run the built-in synthetic demo (14 steps / 92% cache vs 29 steps / 41% cache)
trace-diff --demo --lang en

# Diagnose a single session
trace-diff run.jsonl --lang en

# Diff two sessions and export a self-contained offline HTML report
trace-diff run_a.jsonl run_b.jsonl --lang en --export report.html

# Machine-readable JSON output
trace-diff --demo --json
```

## Development & Tests

```bash
python -m unittest discover -s tests -v
```

## License

[MIT](../LICENSE)
