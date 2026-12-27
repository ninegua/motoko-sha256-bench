#!/usr/bin/env python3
"""Check Wasmtime instruction counts against a committed baseline.

Only deterministic instruction/fuel counts are compared; wall-clock timings are
never used by this script.
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import bench  # noqa: E402

EXPECTED_METRIC = "wasmtime_fuel_instructions"


def measure_instructions():
    values = {}
    for key, (label, wasm) in bench.IMPLS.items():
        if not wasm.exists():
            raise RuntimeError(f"missing {wasm}; run ./build.sh first")
        fuels, results = bench.run_fuel_once(wasm)
        bench.verify(results, label)
        values[key] = {name: int(fuels[name]) for name in bench.CASES}
    return {"metric": EXPECTED_METRIC, "values": values}


def load_results(path: Path):
    data = json.loads(path.read_text())
    if data.get("metric") != EXPECTED_METRIC:
        raise RuntimeError(
            f"{path}: expected metric {EXPECTED_METRIC!r}, got {data.get('metric')!r}"
        )
    if not isinstance(data.get("values"), dict):
        raise RuntimeError(f"{path}: missing 'values' object")
    return data


def comparison_rows(baseline, current, tolerance_pct):
    rows = []
    errors = []
    for impl in bench.IMPLS:
        if impl not in baseline["values"]:
            errors.append(f"baseline is missing implementation {impl!r}")
            continue
        if impl not in current["values"]:
            errors.append(f"current results are missing implementation {impl!r}")
            continue
        for case in bench.CASES:
            try:
                base = int(baseline["values"][impl][case])
                cur = int(current["values"][impl][case])
            except (KeyError, TypeError, ValueError) as exc:
                errors.append(
                    f"missing/invalid instruction count for {impl}/{case}: {exc}"
                )
                continue
            max_delta = int(base * tolerance_pct // 100)
            limit = base + max_delta
            if cur > limit:
                status = "REGRESSION"
                errors.append(
                    f"{impl}/{case}: {cur:,} > baseline {base:,} "
                    f"(+{cur - base:,}, tolerance {tolerance_pct:g}%)"
                )
            elif cur < base:
                status = "improved"
            else:
                status = "ok"
            rows.append((impl, case, base, cur, cur - base, status))
    return rows, errors


def format_markdown(rows, tolerance_pct):
    lines = [
        "### Wasmtime SHA-256 instruction-count regression check",
        "",
        f"Tolerance: **{tolerance_pct:g}%** (instruction/fuel counts only; wall time is ignored).",
        "",
        "| Implementation | Case | Baseline | Current | Delta | Status |",
        "|---|---|---:|---:|---:|---|",
    ]
    for impl, case, base, cur, delta, status in rows:
        label = bench.IMPLS[impl][0]
        sign = "+" if delta > 0 else ""
        pct = (delta / base * 100.0) if base else 0.0
        lines.append(
            f"| {label} | {case} | {base:,} | {cur:,} | "
            f"{sign}{delta:,} ({sign}{pct:.3f}%) | {status} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Compare current Wasmtime instruction counts against a baseline "
            "and fail on regressions."
        )
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=ROOT / "benchmarks" / "baseline.json",
        help="baseline instruction-count JSON (default: benchmarks/baseline.json)",
    )
    parser.add_argument(
        "--current",
        type=Path,
        default=None,
        help=(
            "current results JSON produced by `bench.py --metric instructions --json`; "
            "if omitted, the benchmark is run now"
        ),
    )
    parser.add_argument(
        "--tolerance-pct",
        type=float,
        default=0.0,
        help="allowed instruction-count increase in percent (default: 0, strict)",
    )
    parser.add_argument(
        "--write-baseline",
        type=Path,
        default=None,
        help="write the measured results as a new baseline JSON and exit 0",
    )
    args = parser.parse_args()

    if args.tolerance_pct < 0:
        parser.error("--tolerance-pct must be >= 0")

    if args.current is None:
        current = measure_instructions()
    else:
        if not args.current.exists():
            print(f"error: missing current results file {args.current}", file=sys.stderr)
            return 1
        current = load_results(args.current)

    if args.write_baseline is not None:
        args.write_baseline.parent.mkdir(parents=True, exist_ok=True)
        args.write_baseline.write_text(json.dumps(current, indent=2) + "\n")
        print(f"Wrote baseline to {args.write_baseline}")
        return 0

    if not args.baseline.exists():
        print(f"error: missing baseline file {args.baseline}", file=sys.stderr)
        return 1
    baseline = load_results(args.baseline)

    rows, errors = comparison_rows(baseline, current, args.tolerance_pct)
    markdown = format_markdown(rows, args.tolerance_pct)
    print(markdown, end="")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write(markdown + "\n")

    if errors:
        print("\nInstruction-count regression check FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        print(
            "\nIf the change is intentional, update the baseline with:\n"
            "  python3 check_regression.py --write-baseline benchmarks/baseline.json",
            file=sys.stderr,
        )
        return 1

    print("\nInstruction-count regression check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
