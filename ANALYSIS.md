# Disassembly analysis: Motoko vs Rust SHA-256

This document reflects the current benchmarks, compiled with the `moc` on
`PATH` and optimized with `wasm-opt -O3`:

- **Motoko custom**: `motoko/Sha256.mo`, standalone, no `sha2` package.
- **Motoko sha2 package**: `mo:sha2/Sha256` v0.4.0 (`motoko/BenchSha2.mo`).
- **Rust**: `sha2` crate (`rust/src/lib.rs`).

Disassembly commands:

```bash
wasm-dis build/motoko_bench.wasm       -o /tmp/motoko_custom.wat
wasm-dis build/motoko_sha2_bench.wasm  -o /tmp/motoko_sha2.wat
wasm-dis build/rust_bench.wasm         -o /tmp/rust.wat
```

## Current instruction-cost breakdown

All cases hash 64 MiB total, so each executes 1,048,576 data blocks of 64
bytes. Comparing 64B and 1KiB isolates per-message padding and wrapper
overhead:

| Implementation | Instructions / 64-byte data block | Padding + wrapper / hash |
|---|---:|---:|
| Rust `sha2` | ~4,961 | ~5,673 |
| Motoko custom | ~4,836 | ~5,149 |
| Motoko `sha2` package | ~8,015 | ~8,897 |

Current deterministic instruction totals:

| Case | Motoko custom | Motoko sha2 | Rust | custom/Rust | sha2/Rust | custom/sha2 |
|---|---:|---:|---:|---:|---:|---:|
| 64B | 10,470,097,811 | 17,733,696,739 | 11,150,559,263 | 0.94x | 1.59x | 0.59x |
| 1KiB | 5,408,415,622 | 8,987,475,206 | 5,573,773,271 | 0.97x | 1.61x | 0.60x |
| 64KiB | 5,076,242,148 | 8,413,503,594 | 5,207,796,659 | 0.97x | 1.62x | 0.60x |
| 1MiB | 5,071,297,096 | 8,404,960,347 | 5,202,350,471 | 0.97x | 1.62x | 0.60x |

Wall-clock medians (5 runs):

| Case | Custom ms | sha2 ms | Rust ms | custom/Rust | sha2/Rust | custom/sha2 |
|---|---:|---:|---:|---:|---:|---:|
| 64B | 564.10 | 1013.87 | 345.07 | 1.63x | 2.94x | 0.56x |
| 1KiB | 148.38 | 367.95 | 130.15 | 1.14x | 2.83x | 0.40x |
| 64KiB | 113.49 | 323.90 | 113.98 | 1.00x | 2.84x | 0.35x |
| 1MiB | 114.16 | 322.65 | 114.76 | 0.99x | 2.81x | 0.35x |

## Why the custom Motoko implementation is faster than the sha2 package

The original `mo:sha2` implementation (analyzed in earlier versions of this
document) used doubled-`Nat64` arithmetic and checked byte-wise `Blob`
indexing, giving a ~2x instruction gap vs Rust. The custom implementation
addressed the main causes:

1. **Native `Nat32` arithmetic**
   - All SHA state/schedule/round words use `Nat32`.
   - Generated Wasm now uses `i32.rotr`, `i32.add`, `i32.xor`, `i32.and` and
     has **0 `i64.mul`**.
   - Eliminated the `(x & 0xffffffff) * 0x1_0000_0001` re-tagging multiplies
     and most 64-bit masking.

2. **Direct `Blob` word loads**
   - Uses `Prim.blobLoadNat32(data, o + k)` for 16 big-endian words per block.
   - `assert (full <= data.size())` plus `while (o + 64 <= full)` allows blob
     bounds-check elimination and keeps `o` and `full` as raw/unboxed `i64`.
   - The full-block loop is allocation-free and call-free in the hot path.

3. **Optimized inline byteswap**
   - Uses:
     ```motoko
     ((((x << 8) & 0xff00ff00) | ((x >> 8) & 0x00ff00ff)) <>> 16)
     ```
   - Lowers to a compact mask/shift sequence + `i32.rotr 16` instead of the
     original 10-operation expression.

4. **Direct digest Blob output**
   - Uses:
     ```motoko
     Prim.arrayNat32ToBlobBE([sa, sb, sc, sd, se, sf, sg, sh])
     ```
   - The compiler emits one `alloc_blob` and writes the 32 digest bytes
     directly, avoiding the former `explodeNat32` → array → `arrayToBlob`
     allocation/copy path.

5. **Allocation-free padding path**
   - Padding words are computed directly from residual input bytes, `0x80`,
     and message length bits via `padByte`/`padWord`, with `Nat64` padding
     indices/offsets/lengths.
   - No temporary padding array or padding Blob is allocated.
   - The alignment benchmark cases skip padding entirely.

6. **`wasm-opt -O3`**
   - Applied to all Wasm binaries.
   - Folded blob load offsets into immediate `i32.load offset=4k` addressing
     and cleaned up redundant tag/address operations.

### Why the `mo:sha2` package is slower

Under the current compiler and `wasm-opt`, the `mo:sha2` package still uses:

- the doubled-`Nat64` compression representation,
- checked byte-wise `Blob` loading via its `process` implementation,
- per-call digest/setup overhead from its public API path.

That leaves it at ~8,015 instructions/block vs ~4,836 for the custom
implementation and ~4,961 for Rust. Wall time is ~2.8x Rust on media/large
messages, while custom Motoko matches Rust on large messages.

## Remaining optimization opportunities

1. **`Maj` 2-XOR recurrence** — current custom code uses 3 XORs per round:
   `b ^ ((a ^ b) & (b ^ c))`. Reusing `a ^ b` as the next round's `b ^ c`
   would save up to 64 XORs per block. Source-level carry rewrites regressed
   because Motoko emitted extra `local.get`/`local.set` traffic; this needs
   compiler SSA/CSE + register coalescing with a single `local.tee`.

2. **Padding helper inlining / unboxed ABI** — `padWord`/`padByte` remain
   separate functions with tagged Motoko argument/return boundaries (cold
   boxing checks for `bits : Nat64`, tagged padding offsets). Inlining or
   unboxed function signatures would remove remaining padding overhead.

3. **Fused big-endian blob load** — a `Prim.blobLoadNat32BE` intrinsic could
   combine `i32.load` and the mask/`i32.rotr` byteswap.

4. **Hoist immutable blob payload pointer** — the full-block loop is
   call-free/read-only, so the blob payload pointer could be hoisted outside
   the loop.

5. **Cold padding outlining** — padding and full-block compression both appear
   in the hot function; outlining padding after unboxed Wasm codegen (rather
   than as a tagged Motoko local function, which regressed) would reduce
   hot-function size.

6. **Small-message allocation overhead** — the returned 32-byte digest Blob is
   still allocated per call; escape analysis/scalar replacement or a
   caller-provided buffer API would help 64B wall time.

## Verification

All benchmark digests and edge lengths
(`0, 1, 2, 3, 55, 56, 57, 63, 64, 65, 119, 120, 128, 1024`) are verified
against Python `hashlib.sha256`.
