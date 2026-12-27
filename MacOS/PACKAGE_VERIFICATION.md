# Portable package-content verification

Implemented 22 November 2026 for the eSim 2.6 macOS installer migration. This is
an independent packaging verification component, not a finished installer or an
installation authorization. Existing source staging, application source, build
configuration, installer hooks and development authorization gates are unchanged.

## Scope and trust boundary

`package_validation.py` uses only Python's standard library. `pkg_verify.py` is
its read-only CLI. Neither imports the application, source-staging module,
configuration validator or legacy reconstruction helper. Neither invokes
subprocesses, downloads, extracts, reconstructs, installs or signs anything.

Inputs are an explicitly selected directory containing **exactly four regular
files** named `Bom`, `Payload`, `Scripts` and `PackageInfo`, and a separately
reviewed JSON contract. The caller must already have obtained those members
through a trusted, independently qualified process. This tool does not open XAR
`.pkg` containers. There is no extraction mode or automatic artifact discovery.

The expected inventory and SHA-256 values are trust inputs. Generating or editing
a contract merely to match an unknown artifact is not integrity verification.
The verifier proves consistency with the supplied contract, not publisher
authenticity, correct artifact acquisition or approval of a release policy.
The canonical contract digest in the report identifies that exact semantic
contract; no signature or secret authorization is created.

The parser reuses the bounded old-ASCII CPIO approach developed in the internship's
legacy macOS package verifier. The new implementation has no legacy package
hashes, release values, branch/commit requirements, private logs or reconstruction
dependencies. No legacy source file is copied wholesale or modified. This work
does not introduce third-party runtime code or dependencies; contribution licensing
remains subject to the repository maintainers' policy.

## Explicit v1 contract

The machine-readable shape is in
`build_config/package-contract.schema.json`. The standalone implementation checks
its closed v1 structure directly without a JSON Schema dependency. It additionally
enforces path, hierarchy, permission and cross-field semantics. The existing
build-configuration validator is not used to interpret this schema.

All five top-level fields are required; unknown fields and duplicate JSON keys
are rejected:

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer `1`; booleans are rejected |
| `members` | Exactly `Bom`, `Payload`, `Scripts`, `PackageInfo`, each mapped to its expected lowercase 64-character SHA-256 |
| `package_info` | Exact expected `pkg-info` root attributes; `identifier`, `version`, `install-location` required. Every attribute value is explicit. Installation location must be an absolute, traversal-free path |
| `scripts` | Complete canonical CPIO inventory, including `.`. Each entry declares `type` (`file`/`directory`), `mode` (four octal characters without special bits) and content `sha256`. Directories have empty contents and the SHA-256 of empty bytes |
| `hooks` | One or both of `preinstall`/`postinstall`, each declaring `path`, exact `interpreter` line and positive decimal-string `timeout` |

Hook paths must identify distinct inventory files of mode `0755`. Their complete
bytes are pinned by the inventory SHA-256, and their first line must equal the
expected interpreter plus LF. No shell syntax check or execution is performed.
PackageInfo must contain exactly one direct `scripts` declaration with exactly
the expected hook names and `file="./<canonical-path>"`, `timeout` attributes.
Other XML content, including payload declarations, is pinned by the complete
PackageInfo hash but is not given additional installation semantics here.

No eSim release identifier, version, destination, timeout, interpreter or approved
hook digest is supplied as a production default. The tests construct a complete
**synthetic** contract; their values are not proposed release settings. A future
2.6 build needs independently reviewed expected values and artifact provenance.

## Archive and filesystem checks

Supported Scripts encodings are raw old-ASCII (`070707`, odc) CPIO or one complete
gzip stream containing that format. Concatenated/truncated gzip streams, CRC
errors, unsupported CPIO encodings, malformed octal headers, invalid UTF-8 names,
embedded NULs and incomplete/missing trailers fail. Only zero padding is allowed
after the trailer.

One leading `./` is normalized in archive entries; contract paths must already
be canonical. Absolute paths, empty components, `.`/`..` traversal, backslashes,
colons, control/format characters, surrounding whitespace, trailing dots and
non-NFC names fail. Canonical duplicates and case-fold collisions fail. Every
parent must be an explicitly inventoried directory. The archive root must be `.`.
Only regular files and empty directories are supported; symlinks, hard-linked
file entries, devices, sockets, FIFOs and special permission bits fail. Unexpected
sidecars or dotfiles fail unless explicitly inventoried and otherwise safe.

Member and contract inputs must be regular, non-hard-linked files. Symlinks in
the selected input paths or their ancestors fail. Member inventory is exact;
extra files or directories fail. Size checks occur before reading and during
streaming. File descriptor/path fingerprints and a final inventory check detect
ordinary concurrent input changes. Opaque Bom/Payload members are hashed in chunks,
not loaded completely into memory.

| Limit | Fixed v1 maximum |
| --- | --- |
| Contract JSON | 512 KiB |
| PackageInfo XML | 1 MiB |
| Scripts input (compressed or raw) | 8 MiB |
| Expanded gzip Scripts | 16 MiB |
| Individual CPIO entry content | 4 MiB |
| CPIO inventory | 1,024 entries, excluding trailer |
| Archive name | 4,096 UTF-8 bytes, excluding terminator |
| Each opaque Bom/Payload member | 2 GiB |

UTF-8 PackageInfo XML only is accepted. DTD/entity declarations are prohibited.
JSON duplicate keys and non-finite constants fail. Limits cannot be raised through
the CLI or contract. This intentionally narrow format support must be revisited
with tests if a future build emits a different legitimate format.

## Usage and reports

From the integration repository root, using Python 3.9+:

```sh
python3 -B -m MacOS.pkg_verify \
  --members-dir /path/to/reviewed-members \
  --contract /path/to/reviewed-contract.json
```

Direct script invocation is also supported. There is no default input, output
directory or private artifact lookup. The verifier writes one sorted-key compact
JSON report to stdout, with no timestamps or input filesystem paths. An expected
installation destination remains visible as part of the explicit metadata
contract. It creates no files.
Normal reads can affect filesystem access timestamps according to OS policy.

- Exit **0**: `VERIFIED_PACKAGE_CONTENTS_UNAPPROVED` with member hashes, complete
  Scripts inventory, inspected metadata and canonical-contract SHA-256.
- Exit **1**: `VERIFICATION_FAILED` with a reason. OS read errors are summarized
  without disclosing local paths.
- Exit **2**: argparse usage failure (for example, missing required arguments).

Both success and verification-failure reports state
`whole_package_verified: false` and `installation_authorized: false`.
For identical inputs, successful reports are byte-deterministic. JSON whitespace
and object-key order in the contract do not change its canonical digest.

## Synthetic verification

Tests use only new temporary fixtures under the clone's ignored
`MacOS/.migration-work/`. Their hook bytes are inert data and are never executed.
Cleanup removes each test's own fixture tree. No historical package, user project,
GUI, installed application, native package tool or privileged directory is used.

```sh
python3 -B -m unittest discover -s MacOS/tests -p 'test_package_validation.py' -v
TMPDIR="$PWD/MacOS/.migration-work" python3 -B -m unittest discover -s MacOS/tests -v
```

Positive fixtures cover both accepted archive encodings, exact inventories,
metadata, hashes, hooks, deterministic reports and unchanged input bytes/modes.
Negative fixtures cover tampering, incorrect hashes, missing/extra members and
archive entries, traversal, case collisions, links, unsupported types, malformed
CPIO/gzip/XML/JSON, hook permissions/interpreters/declarations, size/count limits,
input replacement and refusal without an explicit contract. CLI tests check
success/failure JSON and usage status. No test constructs an installable package.

### Results recorded on 22 November 2026

- **112 tests passed**, zero failures/errors/skips, OS exit **0**, in **0.307 s**:
  **51 new package-validation tests**, **34 existing configuration tests**, and
  **27 existing staging tests**. Counts are test methods; subcases are not added.
- A separate synthetic CLI process returned **0** for valid contents. A repeat
  produced byte-identical stdout. After changing only the fixture Payload, the
  CLI returned **1** with `Member SHA-256 mismatch: Payload`. Both reports kept
  installation authorization and whole-package verification false; stderr was
  empty. The temporary fixture was cleaned up.
- Python 3.9 grammar parsing passed for the three new Python files; the schema
  parsed as JSON. Native package compatibility and installation were not tested.

## Remaining qualification

This milestone does not verify the XAR envelope, BOM semantics, Payload archive
contents/paths/links, code signatures, architectures, dependency linkage,
Gatekeeper/notarization, Installer behavior or runtime correctness. Hashing opaque
Payload/Bom bytes is not validation of their internal structure. There is no
eSim 2.6 package artifact or approved production contract in this contribution.

The filesystem checks are intended for trusted local custody, not an OS sandbox
or complete defense against hostile same-user/root processes and every concurrent
ancestor replacement. POSIX behavior is the primary target; Windows filesystem
semantics and native macOS package interoperability remain unqualified. A future
artifact lane must establish correspondence between the inspected members and
the exact original `.pkg`, then independently qualify package/runtime behavior.

Source staging still refuses upstream case collisions and gitlinks. This module
does not alter that refusal or any GUI authorization/isolation control. No commit,
push, PR change, dependency installation or installer execution is part of this
milestone.
# Separate hook-free development profile (1 December 2026)

The existing strict verifier described below is unchanged. A separate
`hook_free_pkg_verify.py` profile supports the new GUI-development package lane;
it is not a flag that relaxes the two-hook contract. The first real package was
constructed and initially stopped on AppleDouble directory metadata. An approved,
source-bound correction now passes full payload/BOM inspection and 295 regressions,
without changing this strict verifier. See [the investigation](APPLEDOUBLE_VERIFICATION.md)
and [package report](UNSIGNED_DEVELOPMENT_PACKAGE.md). Installation remains unqualified
and requires separate approval.
