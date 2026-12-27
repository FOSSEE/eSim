# Draft bundle-input preflight

22 November 2026. A read-only, standard-library validation milestone for future
eSim 2.6 macOS packaging. This tool does not produce a bundle or package, install
dependencies, fetch source/components, execute application/native/build tools,
approve source selection or change any authorization record.

## Scope and reuse

`bundle_input_validate.py` evaluates declared inputs, not the host's installed
software. It has no implicit environment discovery, application import or native
execution route. All source/evidence input paths must be supplied explicitly.

It reuses:

- `build_config_validate`: the existing closed schema checker, duplicate-key and
  non-finite JSON rejection, package-name normalization and OS-version comparison;
- `resource_preflight`: complete pinned commit/tree reconstruction, exact inventory
  identity, all collision/gitlink diagnostics and draft-policy restrictions;
- `source_stage`: the pinned revision and Git blob hashing, via the reused modules;
- `package_validation`: bounded regular-file reads, SHA-256 checks, canonical safe
  paths, ancestor-link rejection and file fingerprints.

The existing build validator's complete release-validation entry point is not
called: its historical minimum-OS policy is not a newly approved 2.6 release
choice. That policy and all earlier implementations remain unchanged. The new
schema uses the existing checker's supported vocabulary; it introduces no JSON
Schema dependency or alternative schema engine.

## Versioned contract

The closed, machine-readable schema is
`build_config/bundle-input.schema.json`. Its required fields are:

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1`; other versions and booleans fail |
| `status` | `draft` only; approval/build flags are unsupported |
| `target` | Explicit `architecture: arm64` and minimum macOS; no deployment default |
| `source` | Exact pinned `revision`, `root_tree` and verified `inventory_sha256` |
| `entry_point` | Exact source `path`, `git_oid`, content `sha256` and evidence ID |
| `resources` | At least one exact source reference, plus relative bundle `destination` and justification |
| `runtime` | Required declarations for `python`, `pyqt6`, `qt`, `sip`, `cocoa` |
| `build_tools` | Required `pyinstaller` declaration |
| `compatibility` | ID of explicit version-relationship evidence |
| `native_dependencies` | Explicit records including KiCad and ngspice; additional named dependencies can be declared |
| `evidence` | Exact registry of local source blobs, artifacts, dependency metadata and compatibility evidence |

Only the current ARM64 assessment scope is supported. Universal2/x86_64 require
a later reviewed schema/implementation change. No production Python, PyQt6, Qt,
SIP, KiCad, ngspice, PyInstaller, release identifier or minimum-OS value is chosen.
The synthetic test versions are test data, not an approved dependency lock.

Every dependency declaration contains exactly:

```text
name, version, architecture, minimum_macos,
location: {root, path}, artifact_sha256, evidence, artifact
```

Versions are exact three-part numeric releases. `architecture` must match the
ARM64 target; only the PyInstaller declaration may use `any`. Minimum OS values
must not exceed the explicit target. Core role names must identify CPython,
PyQt6, PyQt6-Qt6, PyQt6-sip, Qt-Cocoa-Plugin and PyInstaller respectively.

Locations identify **expected file locations**, not directories to inspect:
`root` is one of `runtime`, `build`, `bundle`, `prerequisite`, and `path` is a
canonical relative file path. Core runtime inputs use `runtime`, PyInstaller uses
`build`, and native integrations use `bundle` or `prerequisite`. The symbolic
roots do not resolve to /Applications, a user home or any host installation.
Absolute paths, traversal, aliases and ambiguous/case-colliding locations fail.
File destinations cannot serve as parents of other file destinations.

## Source and resource evidence

The complete inventory proof is reverified, never trusted as an earlier report.
An explicit draft resource policy must satisfy Milestone 2's provenance and
justification checks. Every entry point/resource must be a regular inventory
blob and have an exact `include` proposal. Draft includes and declared source
references must match exactly; extra includes cannot be silently ignored.

The entry point must be a Python file under `src/`. Both its raw Git blob ID and
SHA-256 are recalculated from the supplied evidence bytes. Resource bytes receive
the same checks. No source file is imported or executed. A hash-matching receipt
alone cannot replace the raw source bytes. Every resource has an explicit
justification and a destination beneath `Contents/Resources/`; there is no glob
expansion, directory inclusion or implicit copy operation.

Collision members/descendants, gitlinks and unresolved resource decisions remain
rejected by the existing draft-policy checks. Even when declared files do not
touch conflicts, all global collisions/gitlinks stay visible as blockers. This
does not authorize an undeclared reduced-source inventory.

## Evidence registry and receipts

Each registry item contains `id`, canonical relative `path`, `kind` and `sha256`.
Paths are relative to the explicit `--evidence-dir`. Duplicate IDs/paths,
case-colliding paths, wrong-kind/missing references, unreferenced registry entries,
symlinks, hard links and content mismatches fail. There is no automatic discovery
or copying of files not listed in the registry.

Supported kinds:

- `source_blob`: actual source/resource bytes, verified against the pinned inventory;
- `artifact`: already-acquired artifact bytes, streamed and SHA-256 verified;
- `dependency_metadata`: a JSON receipt binding dependency claims to artifact identity;
- `compatibility`: a JSON receipt binding declared versions to explicit constraints.

A dependency receipt has exactly `schema_version: 1`, `kind: dependency`,
`claims`, and `provenance`. `claims` must equal the declaration's name, version,
architecture, minimum OS, location and artifact SHA-256. The referenced artifact
must actually match that hash. A receipt cannot substitute for artifact bytes.

Provenance contains a credential-free HTTPS `url` and explicit `method`/`notes`.
URLs are data only and are never fetched. Receipts are independently supplied
trust inputs: the tool verifies their hash and consistency, not their authorship
or the truth of binary version/architecture claims. Reports therefore state
`version_architecture_independently_verified: false`, even after artifact hashes
pass. An archive hash does not inspect its Mach-O contents, installed layout,
wheel tags, licenses or dependency linkage. The expected location is not tested
on the host.

Compatibility receipts contain exactly:

```text
schema_version: 1
kind: compatibility
versions: exact role -> version mapping for runtime and build_tools
qt_compile_version: exact version used to compile the declared binding
constraints:
    pyqt6_python: list of explicit comparisons
    pyqt6_qt: list of explicit comparisons
    pyqt6_sip: list of explicit comparisons
    pyinstaller_python: list of explicit comparisons
provenance: {url, method, notes}
```

Supported comparisons are `>=`, `<=`, `==`, `<`, `>` with three-part numeric
versions; every relationship requires 1–8 conjunctive clauses. This is a limited
release-version language, **not** a full PEP 440 parser. Prereleases, wildcards,
markers, `~=`, OR expressions and unspecified ranges are refused.

Python must be major 3; the binding and Qt runtime must be major 6. Runtime Qt
cannot predate the declared compile Qt, and the Cocoa plugin must have the same
version as the runtime. PyQt6 and runtime Qt patch versions need not be identical.
All declared constraints must be satisfied. Matching version numbers or a higher
Qt version alone do not establish ABI/runtime compatibility or crash correction.

## Native dependencies and readiness

Every native record contains `name`, `status` and a reason. Status is either:

- `unresolved`: no declaration permitted; produces a named readiness blocker;
- `declared`: requires a matching dependency declaration, artifact and metadata.

KiCad and ngspice cannot be silently omitted or treated as installed. Declaring
one does not qualify its execution. Even a hash-verified artifact with consistent
metadata remains unqualified for architecture/linkage, selected-version APIs and
application integration until separately reviewed and tested.

This v1 contract does not establish complete application imports, scientific and
optional dependency closure, a locked SDK/compiler toolchain, a production bundle
recipe or a frozen-runtime qualification. Those remain explicit blockers rather
than implied by the core Python/Qt checks. Resource policy approval and source
staging are likewise absent. There is no route to `bundle_ready: true`, build
authorization or installation authorization through this draft-only validator.

## Commands and status codes

Run from the integration repository root, with Python 3.9+ and no added packages:

```sh
# Assess missing bundle declarations using only the retained verified inventory.
python3 -B -m MacOS.bundle_input_validate \
  --inventory-proof MacOS/.migration-work/resource-preflight-20261122-01/pinned-inventory-proof.json

# Validate explicit draft inputs; paths below are placeholders, not host discovery.
python3 -B -m MacOS.bundle_input_validate \
  --inventory-proof /path/to/pinned-proof.json \
  --contract /path/to/draft-contract.json \
  --draft-policy /path/to/draft-policy.json \
  --evidence-dir /path/to/reviewed-evidence
```

Direct script invocation is also supported. Output is sorted-key compact JSON
with a trailing LF, no timestamps and no local input paths on valid inputs.
The contract digest covers its exact semantic JSON, including array ordering.
Inventory entry ordering does not affect reports. The validator writes no files;
the caller may retain stdout in a **fresh** ignored evidence file.

| Exit | Report status | Meaning |
| --- | --- | --- |
| 3 | `BUNDLE_INPUTS_INCOMPLETE` | Inventory verified; contract/evidence not supplied |
| 3 | `DRAFT_INPUTS_CONSISTENT_BLOCKED` | Supplied declarations/evidence internally consistent; qualification/approval incomplete |
| 1 | `BUNDLE_INPUTS_REFUSED` | Invalid/missing required declarations, contradictory evidence or unsafe input |
| 2 | argparse usage error | Missing required command options |

All reports keep `bundle_ready`, `build_authorized`, `installation_authorized`
false. There is intentionally no approval exit 0.

JSON inputs are bounded to 2 MiB (inventory proofs retain the existing 32 MiB
limit). There are at most 256 evidence records, 4,096 resources and 64 native
records. Source-blob evidence is bounded to 8 MiB per file, collected evidence to
64 MiB, each streamed artifact to 2 GiB and total referenced evidence to 4 GiB.
File fingerprints detect ordinary input replacement. Existing readers' trusted
local-custody/race limitations apply; this is not an OS sandbox. POSIX/macOS is
the primary filesystem target; Windows-specific filesystem behavior is unqualified.

## Results recorded on 22 November 2026

**189 tests passed**, zero failures/errors/skips, OS **0**, **0.600 s**: all earlier
149 plus 40 new bundle-input tests. Fixtures contain inert source/artifact bytes
and explicit synthetic metadata; none is represented as a genuine runtime.

Independent CLI smoke results:

- Internally consistent synthetic draft: exit **3**,
  `DRAFT_INPUTS_CONSISTENT_BLOCKED`.
- Synthetic draft missing PyQt6: exit **1**, `BUNDLE_INPUTS_REFUSED`.
- Actual pinned inventory, without a production contract: exit **3**,
  `BUNDLE_INPUTS_INCOMPLETE`; all **97** collision groups and **two** gitlinks
  retained. KiCad/ngspice and all core runtime/build evidence remain undeclared
  in this assessment. This is not a claim that those tools are absent from the Mac.
- Two actual inventory assessments produced byte-identical stdout, SHA-256
  `bb725b0a25bd7e64b0c42745eccf0292f721bac05cf9f0c78a280a20e02fa06b`.

Retained ignored evidence is in `MacOS/.migration-work/bundle-input-20261122-01/`:
`actual-readiness.json`, `synthetic-valid-report.json`,
`synthetic-invalid-report.json` and `verification.json`.
The earlier proof, reports, application files, hooks, package verifier, resource
preflight, source stager and authorization evidence remain unchanged.

Reproduce tests:

```sh
python3 -B -m unittest discover -s MacOS/tests -p 'test_bundle_input_validate.py' -v
TMPDIR="$PWD/MacOS/.migration-work" python3 -B -m unittest discover -s MacOS/tests -v
```

Before packaging, obtain reviewed source/resource decisions, verified source bytes
and compatibility patches, a complete dependency/toolchain lock and provenance,
independent native architecture/linkage inspection, an approved PyQt6 bundle
recipe, and separately authorized frozen-GUI/project/simulation qualification.
No bundle, package, installer execution, dependency acquisition, commit, push or
PR modification occurred during this milestone.
