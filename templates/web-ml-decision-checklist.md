# web-ml decision checklist

Onboarding copies this file to `specification/decision-checklist.md`.

Answer each item or mark it `N/A — {reason}`.

- How is numerical correctness established, including tolerances and boundary cases?
- Are worker messages and the worker boundary compatible?
- How are the `numpy-ts` and WASM backends affected?
- Are state and hydration behavior preserved?
- Do SharedArrayBuffer use and cross-origin isolation requirements change?
- Are packaging and public exports affected?
