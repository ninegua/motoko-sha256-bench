#!/usr/bin/env python3
"""Compare Motoko custom, Motoko sha2 library, and Rust SHA-256 benchmarks under Wasmtime.

By default this reports deterministic Wasm fuel/instruction counts via the
`fuel_runner` host. Use `--metric time` to report wall-clock timings instead.
"""

import argparse
import hashlib
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
FUEL_RUNNER = BUILD / "fuel_runner"

IMPLS = {
    "custom": ("Motoko custom", BUILD / "motoko_bench.wasm"),
    "sha2": ("Motoko sha2", BUILD / "motoko_sha2_bench.wasm"),
    "rust": ("Rust", BUILD / "rust_bench.wasm"),
}

CASES = {
    "64B": (64, 1_048_576),
    "1KiB": (1024, 65_536),
    "64KiB": (64 * 1024, 1_024),
    "1MiB": (1024 * 1024, 64),
}
TOTAL_BYTES = 64 * 1024 * 1024  # each case hashes 64 MiB


def make_data(size: int) -> bytes:
    return bytes(((i * 31 + 7) % 256) for i in range(size))


def motoko_blob_debug(digest: bytes) -> str:
    return '"' + "".join(f"\\{b:02X}" for b in digest) + '"'


EXPECTED_DIGESTS = {
    name: hashlib.sha256(make_data(size)).digest()
    for name, (size, _) in CASES.items()
}


def run_time_once(wasm: Path):
    """Run one wasm module under wasmtime and timestamp START/END markers."""
    proc = subprocess.Popen(
        ["wasmtime", str(wasm)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    )
    timings = {}
    results = {}
    current = None
    start_time = None
    try:
        assert proc.stdout is not None
        while True:
            raw = proc.stdout.readline()
            if not raw:
                break
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("START "):
                current = line[len("START "):]
                start_time = time.perf_counter()
            elif line.startswith("END "):
                end_time = time.perf_counter()
                parts = line.split(" ", 3)
                if len(parts) != 4:
                    raise RuntimeError(f"unexpected output line: {line!r}")
                _, name, acc, digest = parts
                if current != name or start_time is None:
                    raise RuntimeError(f"unmatched END line: {line!r}")
                timings[name] = end_time - start_time
                results[name] = (int(acc.replace("_", "")), digest)
                current = None
    finally:
        rc = proc.wait()
        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""

    if rc != 0:
        raise RuntimeError(f"wasmtime {wasm} exited with {rc}:\n{stderr}")
    if set(timings) != set(CASES):
        raise RuntimeError(
            f"{wasm.name}: missing cases {set(CASES) - set(timings)}, got {timings}"
        )
    return timings, results


def run_fuel_once(wasm: Path):
    """Run one wasm module under the fuel_runner host and capture fuel counts."""
    if not FUEL_RUNNER.exists():
        raise RuntimeError(f"missing {FUEL_RUNNER}; run ./build.sh first")
    proc = subprocess.run(
        [str(FUEL_RUNNER), str(wasm)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"fuel_runner {wasm} exited with {proc.returncode}:\n"
            f"{proc.stderr.decode('utf-8', 'replace')}"
        )

    fuels = {}
    results = {}
    for raw in proc.stdout.decode("utf-8", "replace").splitlines():
        line = raw.strip()
        if line.startswith("END "):
            parts = line.split(" ", 3)
            if len(parts) != 4:
                raise RuntimeError(f"unexpected output line: {line!r}")
            _, name, acc, digest = parts
            results[name] = (int(acc.replace("_", "")), digest)
        elif line.startswith("FUEL "):
            parts = line.split()
            if len(parts) != 3:
                raise RuntimeError(f"unexpected fuel line: {line!r}")
            _, name, count = parts
            fuels[name] = int(count)

    if set(fuels) != set(CASES):
        raise RuntimeError(
            f"{wasm.name}: missing cases {set(CASES) - set(fuels)}, got {fuels}"
        )
    return fuels, results


def verify(results, language: str):
    if set(results) != set(CASES):
        raise RuntimeError(f"{language}: missing results for {set(CASES) - set(results)}")
    for name, (acc, digest) in results.items():
        expected_bytes = EXPECTED_DIGESTS[name]
        expected_digest = motoko_blob_debug(expected_bytes)
        if digest != expected_digest:
            raise RuntimeError(
                f"{language} {name}: digest mismatch\n  got:      {digest}\n  expected: {expected_digest}"
            )
        expected_acc = expected_bytes[0] * CASES[name][1]
        if acc != expected_acc:
            raise RuntimeError(
                f"{language} {name}: accumulator mismatch: got {acc}, expected {expected_acc}"
            )


def median(values):
    return statistics.median(values)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--metric",
        choices=["instructions", "time"],
        default="instructions",
        help="measure Wasm instruction/fuel counts (default) or wall-clock time",
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=None,
        help="number of runs (default: 1 for instructions, 5 for time)",
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=None,
        metavar="PATH",
        help="write measured results as JSON to PATH",
    )
    args = parser.parse_args()
    rounds = args.rounds
    if rounds is None:
        rounds = 1 if args.metric == "instructions" else 5
    if rounds < 1:
        parser.error("--rounds must be >= 1")

    for label, wasm in IMPLS.values():
        if not wasm.exists():
            print(f"error: missing {wasm}; run ./build.sh first", file=sys.stderr)
            return 1
    if args.metric == "instructions" and not FUEL_RUNNER.exists():
        print(f"error: missing {FUEL_RUNNER}; run ./build.sh first", file=sys.stderr)
        return 1

    if args.metric == "instructions":
        all_fuels = {
            key: {name: [] for name in CASES} for key in IMPLS
        }
        for key, (label, wasm) in IMPLS.items():
            for round_idx in range(rounds):
                fuels, results = run_fuel_once(wasm)
                verify(results, label)
                for name, count in fuels.items():
                    all_fuels[key][name].append(count)
                if rounds > 1:
                    print(f"  {label} round {round_idx + 1}/{rounds} complete", file=sys.stderr)

        print()
        print(
            f"Wasmtime SHA-256 benchmark — instruction/fuel counts, {TOTAL_BYTES // (1024 * 1024)} MiB per case"
        )
        print("(Wasmtime fuel: 1 unit per Wasm operator; nop/drop/block/loop/etc. cost 0)")
        print()
        header = (
            f"{'Case':<8} {'Motoko custom':>16} {'Motoko sha2':>16} {'Rust':>16} "
            f"{'custom/Rust':>12} {'sha2/Rust':>11} {'custom/sha2':>12}"
        )
        print(header)
        print("-" * len(header))
        for name in CASES:
            c = median(all_fuels["custom"][name])
            s = median(all_fuels["sha2"][name])
            r = median(all_fuels["rust"][name])
            print(
                f"{name:<8} {c:>16,.0f} {s:>16,.0f} {r:>16,.0f} "
                f"{c / r:>11.2f}x {s / r:>10.2f}x {c / s:>11.2f}x"
            )
        print()
        print("All digests and accumulators verified against Python hashlib.sha256.")
        if args.json:
            data = {
                "metric": "wasmtime_fuel_instructions",
                "values": {
                    key: {name: int(median(all_fuels[key][name])) for name in CASES}
                    for key in IMPLS
                },
            }
            args.json.parent.mkdir(parents=True, exist_ok=True)
            args.json.write_text(json.dumps(data, indent=2) + "\n")
        return 0

    all_times = {
        key: {name: [] for name in CASES} for key in IMPLS
    }
    for key, (label, wasm) in IMPLS.items():
        for round_idx in range(rounds):
            timings, results = run_time_once(wasm)
            verify(results, label)
            for name, elapsed in timings.items():
                all_times[key][name].append(elapsed)
            print(f"  {label} round {round_idx + 1}/{rounds} complete", file=sys.stderr)

    print()
    print(f"Wasmtime SHA-256 benchmark — {TOTAL_BYTES // (1024 * 1024)} MiB per case, median of {rounds} runs")
    print()
    header = (
        f"{'Case':<8} {'Custom ms':>10} {'sha2 ms':>10} {'Rust ms':>10} "
        f"{'Custom/Rust':>12} {'sha2/Rust':>11} {'Custom/sha2':>12}"
    )
    print(header)
    print("-" * len(header))
    for name in CASES:
        c = median(all_times["custom"][name])
        s = median(all_times["sha2"][name])
        r = median(all_times["rust"][name])
        print(
            f"{name:<8} {c * 1000:>10.2f} {s * 1000:>10.2f} {r * 1000:>10.2f} "
            f"{c / r:>11.2f}x {s / r:>10.2f}x {c / s:>11.2f}x"
        )
    print()
    print("All digests and accumulators verified against Python hashlib.sha256.")
    if args.json:
        data = {
            "metric": "wall_clock_seconds",
            "values": {
                key: {name: median(all_times[key][name]) for name in CASES}
                for key in IMPLS
            },
        }
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(data, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
