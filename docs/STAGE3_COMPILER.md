# Sollang 0.4 Fixed-Point Compiler

Sollang 0.4 publishes one compiler executable per platform: `sollang.exe` on
Windows x64 and `sollang` on Linux x64. Each executable is compiled from the
`.slg` self-host compiler sources and reproduces itself at the verified Stage 3
fixed point. The public archives do not contain the C# bootstrap compiler,
`sollangc-stage3`, or `.NET` support artifacts.

The native executable preserves the public CLI used by earlier releases:

```text
sollang --version
sollang build <source-or-project> [options]
sollang run <source-or-project> [options] [-- program-arguments]
sollang test <project> [options]
sollang format <source> [options]
sollang resolve --project <project>
sollang grammar build <grammar> [options]
sollang language-server
sollang bind-cpp <source-or-project> [options]
```

Project, product, package, workspace, dependency, lock-file, diagnostic,
stdout/stderr, and exit-code behavior is checked against the C# bootstrap after
the `.slg` candidate passes its focused proof. The C# compiler is a recovery
bootstrap and independent oracle, not the design authority or a release asset.

## Development authority order

Normal compiler work follows this order:

1. implement the contract or fix in C# and verify its focused behavior;
2. compare the corresponding C# and SLG source structure, branches, logic, and
   diagnostic decisions before changing the separate SLG compiler;
3. make the SLG implementation match those decisions, then compile and run
   focused paired cases and related controls;
4. after every unit is resolved, run the exhaustive compiler comparison and
   require Stage 2/Stage 3 fixed-point convergence before release or global
   installation.

A reproduced mismatch or a rule name alone does not authorize a self-host
build before source comparison. Prefer a verified fixed-point Stage 3 seed;
a receipt-bound Stage 2 may bridge one generation when Stage 3 cannot represent
the current source. Use the C# bootstrap when no compatible verified SLG seed
exists, while retaining the same source comparison and verification gates.

## Bootstrap and fixed-point proof

The cold trust-bootstrap release chain, used only when a verified SLG seed is
unavailable or when rebuilding the complete trust proof, is:

1. the C# bootstrap compiles the complete `.slg` compiler into Stage 2;
2. Stage 2 compiles the same ordered source manifest into Stage 3;
3. normalized Stage 2 and Stage 3 LLVM must have the same SHA-256;
4. Stage 3 LLVM must assemble and link into the native compiler;
5. the immutable native executable must pass the complete public CLI matrix;
6. the packaged executable hash must equal that verified Stage 3 executable.

Stage 2 and Stage 3 share common execution checks when their executable images
and test conditions match. Windows compares unsigned x64 PE images with only
the COFF `TimeDateStamp` zeroed in memory. Windows Stage 3 compares the images
before running the common checks. It reuses the verified Stage 2 native results
and runs only the managed cases that lack a matching Stage 2 result. Reuse
requires matching test inputs, toolchain, and compiled managed test runner.
Linux requires identical executable SHA-256 values. The Linux Stage 3 exact
suite can reuse a verified Stage 2 run when its fixture and expected output
contents, toolchain, execution settings, and result record still match. Each
stage retains its own build, LLVM, and artifact checks and its original
executable SHA-256.

On Linux, both stages link their independently verified LLVM with the same
input basename so generation-dependent filenames cannot change the ELF hash.
Multi-source Linux checks create compiler intermediates on the Linux filesystem
and copy the LLVM and executable to the verifier output directory for checks.
A successful check removes its temporary Linux directory after confirming input
stability.

After the fixed-point and artifact gates pass, the Stage 3 verifier publishes a
schema-bound `.stage3-seed.json` beside the copied feedback seed. Formal SLG
Stage 2 accepts that seed only after rehashing the retained Stage 2 and Stage 3
executables, LLVM, bitcode, completion receipts, and Stage 3 input receipt. The
receipt also fixes the target, Stage 3 gate producer, O1 optimization profile,
and normalized fixed-point LLVM hash. A sibling executable SHA-256 or a Stage 1
generation receipt alone does not authorize formal fixed-point seeding.

Current fixed-point evidence for the 2026-08-25 source tree:

| Target | LLVM bytes | Normalized LLVM SHA-256 | Native executable SHA-256 |
| --- | ---: | --- | --- |
| Windows x64 | 30,318,335 | `E46E5C75F457F738B09EEF86DF8380124BD0F953BEC19684F129F02561DC98FC` | `C9ED64FB9E1F33FB3F078D50DD1B6D2E20975FC0C79C3082F75159B9494A0585` |
| Linux x64 | 30,297,787 | `DAD5300890F22B96A05EADA3FA84CF03CE6606679E7BFA79B89804558096F4CE` | `AD21BC826C944A270716AA57A12E137E7AEDAAB56579FED2771554D8BDB62CE1` |

The complete logical catalog contains 20 user examples, 995 regression cases,
and 274 diagnostics. Windows passes 1269/1269 selected cases. Linux passes all
1268/1268 applicable cases; the Windows COM case is structurally validated on
Linux but is not executed there.

Each fixed-point executable passes 16 exact top-level command contracts plus
the following retained matrices:

- native source/project/dependency/workspace/lock build and run;
- grammar build 4/4;
- native test 10/10;
- format 11/11;
- streaming language server 4/4;
- bind-cpp generation, compilation, and execution 6/6.

## Native-only release boundary

`publish-release.ps1` accepts only a complete receipt-bound fixed-point artifact
set. A custom `WindowsStage3Path` or `LinuxStage3Path` must retain its sibling
Stage 2 compiler, Stage 3 LLVM/bitcode, Linux object, and published input/output
receipts; packaging recomputes the current ordered-source input fingerprint
and rechecks Stage2/Stage3 normalized LLVM equality before copying the
executable. For
0.4 it rejects `.dll`, `.deps.json`, `.runtimeconfig.json`, `.pdb`, and Stage
driver files, verifies `sollang --version`, and uses the compiler and bundled
standard library to build and run a smoke program before archiving.

The `0.4.260817` packages contain only the native compiler, `stdlib`, `README`,
and `LICENSE`. Their archive SHA-256 values are:

- Windows x64 ZIP: `55e0c55d9687d04b788f94584e3f634c894d8c6427bef5b7b6563eef8973c400`
- Linux x64 tar.gz: `042f0df38e28d4e0ce332fab76ffe1d0dae45bc347f79ca01d3f2ab7d7c5d82c`

## Root-cause-only gate

Temporary fallback paths, defensive success defaults, swallowed errors,
diagnostic suppression, command- or test-specific hard-coded branches, and
silent feature reduction are release failures. Every defect requires a
permanent focused reproduction, owning-layer diagnosis, shared-invariant
correction, retained regression, complete cross-platform suites, and the
applicable fixed-point proofs.
