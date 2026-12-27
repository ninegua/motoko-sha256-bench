# SHA-256 benchmark: Motoko vs Rust on Wasmtime

This project compares three SHA-256 implementations compiled to WebAssembly and
run under Wasmtime:

1. **Motoko custom** (`motoko/Bench.mo` + `motoko/Sha256.mo`) — a standalone
   SHA-256 using `Nat32` arithmetic and direct `Blob` primitives, with no Motoko
   `sha2` package dependency.
2. **Motoko `sha2` package** (`motoko/BenchSha2.mo`) — the same benchmark driver
   using the `mo:sha2/Sha256` package (`sha2` v0.4.0).
3. **Rust `sha2`** (`rust/src/lib.rs`) — using the Rust `sha2` crate.

> **Compiler note:** The Motoko results use a custom Motoko compiler from
> <https://github.com/ninegua/motoko>, branch `many-opts`. Many optimizations
> have been made to this compiler specifically to make the custom SHA-256
> implementation run fast (including unboxing/range optimizations, blob-load
> and bounds-check optimizations, and improved code generation). The results
> should not be taken as representative of the stock Motoko compiler.

Both Motoko programs hash the same deterministic input and expose the same
`START`/`END` marker protocol as the Rust program. Each case hashes **64 MiB**
total:

| Case | Message size | Iterations |
|------|--------------|------------|
| 64B | 64 bytes | 1,048,576 |
| 1KiB | 1,024 bytes | 65,536 |
| 64KiB | 65,536 bytes | 1,024 |
| 1MiB | 1,048,576 bytes | 64 |

## Measurement methods

### Instruction counts (default)

`tools/fuel_runner` is a native Wasmtime host that enables Wasmtime fuel
metering and records fuel consumed between the `START`/`END` markers. Startup,
JIT compilation, and input generation are excluded. Most Wasm operators cost 1
fuel; `nop`, `drop`, `block`, and `loop` cost 0. This metric is deterministic.

### Wall-clock timing

`bench.py --metric time` runs the modules directly under `wasmtime` and
timestamps marker output lines. Wall-clock measurements depend on host load.

Every digest is verified against Python `hashlib.sha256`.

## Latest results

### Instruction counts

| Case | Motoko custom | Motoko sha2 | Rust | custom/Rust | sha2/Rust | custom/sha2 |
|---|---:|---:|---:|---:|---:|---:|
| 64B | 10,470,097,811 | 17,733,696,739 | 11,150,559,263 | 0.94x | 1.59x | 0.59x |
| 1KiB | 5,408,415,622 | 8,987,475,206 | 5,573,773,271 | 0.97x | 1.61x | 0.60x |
| 64KiB | 5,076,242,148 | 8,413,503,594 | 5,207,796,659 | 0.97x | 1.62x | 0.60x |
| 1MiB | 5,071,297,096 | 8,404,960,347 | 5,202,350,471 | 0.97x | 1.62x | 0.60x |

Per 64-byte compression block:

| Implementation | Instructions / block | Padding + wrapper / hash |
|---|---:|---:|
| Rust `sha2` | ~4,961 | ~5,673 |
| Motoko custom | ~4,836 | ~5,149 |
| Motoko `sha2` package | ~8,015 | ~8,897 |

The custom Motoko implementation executes ~40% fewer instructions than the
Motoko `sha2` package (~1.65x fewer), and ~3% fewer than Rust.

### Wall-clock timing (median of 5 runs)

| Case | Custom ms | sha2 ms | Rust ms | custom/Rust | sha2/Rust | custom/sha2 |
|---|---:|---:|---:|---:|---:|---:|
| 64B | 564.10 | 1013.87 | 345.07 | 1.63x | 2.94x | 0.56x |
| 1KiB | 148.38 | 367.95 | 130.15 | 1.14x | 2.83x | 0.40x |
| 64KiB | 113.49 | 323.90 | 113.98 | 1.00x | 2.84x | 0.35x |
| 1MiB | 114.16 | 322.65 | 114.76 | 0.99x | 2.81x | 0.35x |

The custom Motoko implementation matches Rust on large messages, while the
`sha2` package is ~2.8x slower in wall time on medium/large messages. Small
messages still pay output Blob allocation/GC overhead.

## Key implementation findings

- Custom Motoko uses native `Nat32`/`i32` arithmetic, producing `i32.rotr`,
  `i32.add`, `i32.xor`, and `i32.and` with no `i64.mul`.
- `Prim.blobLoadNat32`/`Prim.blobLoadNat8` read directly from `Blob`; the
  assertion plus loop range allows blob bounds checks to be eliminated and keeps
  `o`/`full` unboxed in the hot loop.
- Inline byteswap:
  `((((x << 8) & 0xff00ff00) | ((x >> 8) & 0x00ff00ff)) <>> 16)` compiles to
  a compact mask + `i32.rotr 16`.
- `Prim.arrayNat32ToBlobBE([sa, ..., sh])` writes the digest directly into a
  single output Blob, avoiding an intermediate array/copy.
- Padding words are computed directly from input bytes and length bits, without
  temporary padding arrays/Blobs.
- The `mo:sha2` package uses its older doubled-`Nat64`/byte-oriented approach,
  resulting in ~8.0k instructions/block under the current compiler.

See `ANALYSIS.md` for detailed disassembly analysis and remaining optimization
opportunities.

## Run

```bash
./run.sh
```

Or build and run separately:

```bash
./build.sh
python3 bench.py                              # instruction counts (default)
python3 bench.py --metric time --rounds 5     # wall-clock timing
```

## Layout

- `motoko/Bench.mo` — benchmark driver for custom Motoko implementation.
- `motoko/Sha256.mo` — standalone custom Motoko SHA-256 using `Nat32` and Blob primitives.
- `motoko/BenchSha2.mo` — benchmark driver using `mo:sha2/Sha256`.
- `rust/src/lib.rs` — `no_std` Rust benchmark using `sha2::Sha256::digest`.
- `build.sh` — compiles all three benchmarks with the `moc` from `PATH` (the custom
  `many-opts` compiler for the results above) and optimizes each with `wasm-opt -O3`.
- `tools/fuel_runner` — native Wasmtime fuel/instruction-count host.
- `bench.py` — runner, verifier, and reporting script.
