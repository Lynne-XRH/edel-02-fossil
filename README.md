# edel-02-fossil

[简体中文](README_zh.md) · [Format](docs/spec-v0.1.md) · [Measurements](docs/verification-v0.1.md)

Edel Lab 02 is an offline compiler for a self-describing digital time capsule. Preserve text or a small file as a binary `.fossil` or as a printable black-and-white SVG. Three separated ASCII headers describe how to recover the bytes without the original software.

![Ten-second demo showing damage, recovery and over-limit refusal](docs/demo.gif)

## Quick start

Use Python 3.9 or newer (macOS, Linux, or Windows). The lab uses only the Python standard library and native HTML, CSS and JavaScript.

```sh
./start.command
```

The launcher creates `.venv` if needed, starts a loopback server on an available port and opens the browser. Use `./start.command --no-browser` to print the address only. Stop with Ctrl+C. No account, CDN, database or network service is required.

## A ten-second experiment

1. Select a sample or enter your own text. Drag across the matrix, erase the 20% corner or flip random bits.
2. Choose **执行跨世纪还原** and compare the two SHA-256 digests.
3. Choose **超限拒收演示**. The lab erases a 60% corner and rejects the damaged capsule without returning partial bytes.

**Export .fossil** saves the current state, including damage. Reset first to save the initial state. **打印 SVG** validates the capsule and prints the recovered data. A scan still requires manual or external grid registration. The “50 years” control is an experiment, not a prediction of media lifetime.

## Files and recovery

Paths below are examples. Use a different output name if a file already exists.

```sh
.venv/bin/python -m edel_fossil encode README.md archive.fossil
.venv/bin/python -m edel_fossil inspect archive.fossil
.venv/bin/python -m edel_fossil decode archive.fossil restored.md
.venv/bin/python -m edel_fossil svg archive.fossil sheet.svg
python3 -I -S reference_decoder.py archive.fossil independent.md
cmp README.md independent.md
```

The standalone reader uses the Berlekamp–Welch equations printed in the header. The main reader uses syndromes and Berlekamp–Massey. Both check every block, zero padding, exact length and the global digest before releasing bytes.

Each RS(255,127) codeword guarantees recovery when **2 × unknown byte errors + known erasures ≤ 128**. Interleaving spreads bursts. Overall damage alone cannot certify recovery. The maximum payload is 71,928 bytes. Preserve offsets, at least one intact header and the erasure map when present. Digests detect accidental damage. Keep an independent trusted copy for authenticity and retain multiple physical copies.

## Verify

Create the virtual environment via `./start.command` (or `python3 -m venv .venv`), install test dependencies, and run:

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
.venv/bin/python -m scripts.verify
```

The measurement script uses no test dependencies. See [LICENSE](LICENSE) for the MIT terms.
