---
name: zig-wasm-memory-audit
description: Audit Zig and Emscripten WASM kernels, linear memory layouts, pointer aliasing, ABI contracts, and Web Worker buffer boundaries in web-ml. Use when creating, reviewing, or modifying .zig kernels, libsvm C/C++ bridges, *-wasm.ts host wrappers, or WASM build scripts.
---

# Zig & Emscripten WASM Memory Audit

Audit numerical WASM modules and their TypeScript host wrappers in `web-ml` for memory safety, ABI integrity, and Web Worker boundary compliance.

## Authoritative References

Before auditing, read the applicable sections of:

- `specification/numerical-computing-core.md` (or `specification/internals/` after restructure)
- `specification/worker-training.md` (or `specification/public-api/` for worker boundary contracts)
- `scripts/build-zig-wasm.sh` & `scripts/zig.version`
- `scripts/build-svm-wasm.sh` & `scripts/activate-emsdk.sh`

## Audit Checklist

### 1. ABI & Export Integrity

- [ ] **Version Check:** Every Zig WASM module exports `abi_version() u32` matching the TypeScript host constant (e.g., `LINEAR_REGRESSION_WASM_ABI`).
- [ ] **Export Completeness:** All symbols declared in `scripts/build-zig-wasm.sh` (`--export=...`) exist in the `.zig` file and are verified at instantiation time in `initialize*Wasm()`.
- [ ] **Freestanding Target:** Zig modules compile with `-target wasm32-freestanding -fno-entry -O ReleaseFast -fstrip` and do not pull in OS/libc syscalls.
- [ ] **No Shared Runtime Dependency:** Each migrated family compiles its own versioned WASM artifact (no monolithic `core.wasm`).

### 2. Linear Memory Bounds, Alignment & Scratch Sizing

- [ ] **Explicit Length Bounds:** Every `[*]const f64`, `[*]f64`, or `[*]const u32` slice bound (`ptr[0 .. len]`) matches the host-allocated region size with zero off-by-one or overflow risk (`usize` promotion before multiplication).
- [ ] **Byte Alignment:** `Float64Array` views are 8-byte aligned; `Uint32Array` / `Int32Array` views are 4-byte aligned. Offset arithmetic in the TypeScript wrapper aligns before casting typed views.
- [ ] **Scratch Buffer Isolation:** Scratch offsets (`matrix`, `target`, `reflector`, `pivoted_solution`, etc.) are strictly non-overlapping and never alias read-only input buffers or `output_ptr`.
- [ ] **Memory Growth Safety:** After any `memory.grow()` (if dynamic growth is used), all JavaScript `Float64Array` / `Uint8Array` views over `exports.memory.buffer` are re-acquired before reading or writing (detached `ArrayBuffer` guard).
- [ ] **Emscripten / LIBSVM Ownership:** In `libsvm-bridge.cpp` and `libsvm-wasm.ts`, every heap allocation (`_malloc` / `new`) has a guaranteed `free` / `delete` path even on early error returns, and no native pointers leak across calls.

### 3. Web Worker & Cross-Thread Boundary

- [ ] **Zero Native Pointer Leakage:** Native WASM pointers, `WebAssembly.Memory` instances, and borrowed typed-array views over WASM linear memory **never** cross a Web Worker `postMessage` boundary. Only copied ordinary typed arrays or transferable standalone buffers cross workers.
- [ ] **COOP/COEP & SharedArrayBuffer:** Multi-threaded or shared-buffer paths document `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: require-corp` requirements and degrade cleanly or fail explicitly when `SharedArrayBuffer` is unavailable.
- [ ] **Deterministic Partial Reductions:** Row-sharded operations (`linear_qr_partial`, `linear_gradient`, etc.) produce deterministic outputs independent of worker scheduling order.

### 4. Numerical & Failure Path Verification

- [ ] **Non-Finite & Singularity Handling:** `NaN`/`Inf` inputs, zero rows/columns, and rank-deficient matrices return explicit error codes or finite fallbacks rather than corrupting linear memory.
- [ ] **Build & Tests Pass:** Run the repository `Verification Commands` from `AGENTS.md` (WASM builds + unit/worker tests + typecheck). Report exact memory byte footprints and test counts.
