# Provenance-backed resource selection preflight

22 November 2026. Implemented as an additive, **read-only inventory milestone**.
No application source or resource is selected for packaging, staged, renamed,
deleted, extracted or executed. Full-source and scoped staging remain blocked.
The existing source stager, package-content verifier and authorization controls
are unchanged.

## Implementation and provenance

`resource_preflight.py` imports the existing source stager's pinned revision,
raw Git object hashing, commit/tree validation primitives, path checks, resource
limits, guarded local object reader and strict JSON/file readers. The revision
remains fixed at `d86c1891b4e1aced7ce84b910d6fba17025bd87c`; no revision override
exists. There is no dependency on the package verifier or application environment.
Python 3.9+ and the standard library are sufficient for offline proofs. Local
repository inspection additionally uses the same trusted Git `cat-file` reader
as source staging, with fetching, replacement objects and optional locks disabled.

An inventory deliberately needs to retain conflicts that the source stager
rejects. Its separate tree walker/reconstruction accepts Git tree entries and
regular-file, symlink and gitlink **metadata** as evidence, not as materializable
source. The source stager's `inventory`/`manifest_tree` rejection rules are neither
patched nor relaxed. No staging function is called by this tool.

Two mutually exclusive inputs are supported:

1. `--source-repository`: inspect already available local commit/tree objects.
   Read raw objects through the existing guarded reader and independently rehash
   them. Never read blob contents, gitlink targets or remote components.
2. `--inventory-proof`: inspect an offline JSON proof containing the raw commit
   and the complete recursive path/mode/object-ID inventory. Rehash the commit
   against the fixed revision and reconstruct **every** directory tree, including
   the root referenced by that commit. A changed, added, renamed or omitted entry
   invalidates the proof. A caller-supplied root/digest cannot replace the pin.

Proof v1 has exactly these fields:

| Field | Required content |
| --- | --- |
| `schema_version` | Integer `1` |
| `revision` | Exact fixed commit |
| `root_tree` | Exact tree ID referenced by the verified raw commit |
| `commit_hex` | Hex-encoded raw Git commit bytes, including any signature header |
| `entries` | Complete list of `{path, mode, git_oid}` records, including all directories |

Tree mode is the raw Git spelling `40000`, not the API display form `040000`.
Other accepted inventory modes are `100644`, `100755`, `120000`, `160000`.
Unknown modes, duplicate exact paths, unsafe paths, non-directory/missing parents,
bad object IDs and count/depth/object-size overruns fail. Case and Unicode-NFD
case-fold groups are **reported**, preserving every original spelling. Both link
modes are reported as unresolved. Gitlink object IDs do not establish component
availability, repository origin, contents, compatibility or licensing.

This establishes commit-to-complete-tree provenance under Git's SHA-1 identity
model. It does **not** verify blob bytes/SHA-256 values, publisher signatures,
resource necessity, license sufficiency or runtime dependency closure. The report
explicitly marks those limits. Missing objects cause refusal, never lazy fetching.

## Classification and selection semantics

Each entry retains its path, Git mode, object ID, classification and basis.
Classification rules are deliberately path-based hints:

| Category | Evidence and limitation |
| --- | --- |
| `application_code` | Python file under `src/`; may include tests/optional modules, and imports are not analyzed |
| `resource_candidate` | Images, library, examples or selected UI/config suffixes under src; not proof that the runtime requires them |
| `generated_candidate` | Output/cache filename convention, such as `.cir.out`; not permission to remove it |
| `documentation` | Documentation/license path convention; notices may be legally required in a bundle |
| `external_component` | Optional integration directory (`nghdl/`, `ihp/`); native dependencies unqualified |
| `unresolved` | Git links or no supported classification rule |
| `directory` | Tree metadata; never a recursive inclusion/exclusion decision |

No classification is a packaging include/exclude list. Priority is link/tree,
external-directory, generated-name, documentation, application-code, resource,
then unresolved. Reclassifying or extending these rules requires a reviewed code
change and tests; no user-supplied glob or executable classification rule exists.

An optional `--draft-policy` records proposals only. It must contain exactly
`schema_version` (1), `status` (`draft`), `revision`, `root_tree`,
`inventory_sha256`, and `decisions`. Each decision must contain:

- `path`: one exact inventory path, with no glob expansion or implicit recursion;
- `git_oid`: the exact object ID for that path;
- `decision`: `include`, `exclude` or `defer`;
- `justification`: explicit, single-line review rationale, 8–4,096 characters;
- `evidence`: 1–32 distinct `{path, git_oid, reason}` references to regular files
  in the same verified inventory, each with an explicit rationale.

Includes and excludes receive the same provenance checks. Unknown paths, stale
identities/digests, duplicate decisions/references, missing reasons, rename/remap
instructions, approval flags and unknown fields fail. Links, directories,
unresolved classifications, collision members **and their descendants** must be
deferred. Generated/external inclusion requires further qualification and is
unsupported here. A documented exclusion proposal is still not an applied or
approved omission, including for generated files, external components or licenses.

A structurally valid proposal is reported as
`DRAFT_STRUCTURALLY_VALID_UNAPPROVED`, with undecided regular-file counts and
`evidence_content_reviewed_by_tool: false`. References bind the reviewer's claimed
evidence to exact source identities, but this metadata-only tool cannot verify
that a rationale is true or that excluding a referenced resource is safe.
There is **no policy-approval mechanism**, staging capability or executable input.
Even a complete draft cannot authorize packaging. All three authorization fields
stay false: `full_source_staging_allowed`, `scoped_staging_allowed`,
`application_packaging_allowed`.

## CLI and deterministic reports

Run from the integration clone root:

```sh
python3 -B -m MacOS.resource_preflight --source-repository /path/to/local/repository
python3 -B -m MacOS.resource_preflight --inventory-proof /path/to/proof.json
python3 -B -m MacOS.resource_preflight \
  --inventory-proof /path/to/proof.json --draft-policy /path/to/draft-policy.json
```

Direct script invocation is also supported. The tool writes one sorted-key JSON
report to stdout, containing no timestamps or local input paths on valid inputs.
It writes no report file itself. A caller may redirect stdout into a fresh ignored
evidence file; avoid overwriting earlier evidence.

- Exit **3**, `INVENTORY_VERIFIED_SELECTION_BLOCKED`: valid inventory, potentially
  a structurally valid draft, but no authorization for staging/packaging. This is
  the expected outcome of this milestone, **not** a completed bundle input.
- Exit **1**, `PREFLIGHT_REFUSED`: invalid/missing provenance, unreadable inputs,
  malformed inventory or unsupported draft policy. No usable selection is issued.
- Exit **2**: CLI usage error. There is intentionally no success/approval exit 0.

Entry order in the proof does not affect the inventory digest or final report.
Git modes and original case/Unicode spellings are retained. The inventory SHA-256
is computed over sorted, compact, ASCII-escaped entry JSON with a trailing LF.
The report is likewise canonical JSON plus LF. Draft policy array ordering is
included in its own canonical policy digest; the displayed decisions are sorted.

## Pinned upstream findings verified on 22 November

The integration clone lacks the pinned application's Git objects. A separate
read-only GitHub API metadata acquisition supplied the commit metadata and complete,
non-truncated recursive tree list. No application blob or gitlink component was
downloaded, and no Git refs/object store were changed.

The signed commit's raw bytes were reconstructed from the API signature/payload;
only the reconstruction whose Git object ID exactly matched the fixed revision
was accepted. The root was derived from those verified bytes, **not** assumed from
the recursive API response's `sha` label. Every tree was reconstructed and matched
its referenced ID. The PGP signature itself was not checked locally. Acquisition
responses and their SHA-256 values remain in ignored evidence, not committed data.

Verified root tree: `ab5f3195659babd2f6b319d9a2febff65d26a043`.

Verified inventory SHA-256:
`d98f604ef8397232492e9d8ed329f1a9e18a15fe800b0329ac893d22bb62c20a`.

| Finding | Count |
| --- | ---: |
| Complete entries, including directories/gitlinks | 15,550 |
| Case/Unicode collision groups | 97 |
| Gitlinks | 2 |
| Symlinks | 0 |
| Path-classified application code | 253 |
| Resource candidates | 12,115 |
| Generated candidates | 1,659 |
| Documentation | 155 |
| External components | 48 |
| Unresolved entries (includes two gitlinks) | 122 |
| Directories | 1,198 |

The report enumerates **all 97 groups**, including
`library/SubcircuitLibrary` versus `library/subcircuitLibrary` and the
`MC1496`/`mc1496` subtree conflicts. Neither branch is omitted or remapped.

Both unresolved gitlinks have pinned object identity
`de13d725c1ffd3e0754b22c0070c0a8be8b829e3`:

1. `library/SubcircuitLibrary/esim_ic_files/sn54ls48/eSim`
2. `library/SubcircuitLibrary/sn54ls48/eSim`

No inclusion/exclusion policy was created. There are **14,350 undecided regular
files**. The unchanged full-source inventory validator was given these exact
reconstructed tree objects and still refused with
`Unsupported Git mode 160000 (links/submodules are not staged)`.

Ignored evidence, relative to the integration clone:

```text
MacOS/.migration-work/resource-preflight-20261122-01/
    acquisition.json
    github-commit-metadata.json
    github-tree-metadata.json
    pinned-inventory-proof.json
    inventory-report.json
    cli-verification.json
```

Offline reproduction, using the retained proof:

```sh
python3 -B -m MacOS.resource_preflight \
  --inventory-proof MacOS/.migration-work/resource-preflight-20261122-01/pinned-inventory-proof.json
```

Expect exit **3**. Two independent CLI processes produced byte-identical stdout,
matching `inventory-report.json`, SHA-256
`87f5578c3876d02ff8b7150780a801bbcfd9ccd142e3e03156d0147015467fd0`.
The local-repository CLI correctly returned **1** for the missing pinned commit.

## Tests and preservation

```sh
python3 -B -m unittest discover -s MacOS/tests -p 'test_resource_preflight.py' -v
TMPDIR="$PWD/MacOS/.migration-work" python3 -B -m unittest discover -s MacOS/tests -v
```

Synthetic fixtures contain inert byte strings, independently hashed synthetic
commit/tree objects, deliberate conflicts/gitlinks and disposable JSON records.
They never create a Git commit, stage source, read private development artifacts,
fetch a component or execute source/native tools. The local-reader unit tests
mock the object transport. Cleanup removes only each test's temporary fixture.

Recorded result: **149 tests passed**, zero failures/errors/skips, OS **0**,
**0.341 s**: the existing **112** plus **37** new preflight tests. New coverage
includes exact inventory reconstruction, order independence, case/Unicode
conflicts, gitlink pins, malformed/omitted/added entries, unsafe paths, limits,
draft provenance/rationale restrictions, local object corruption, unchanged full
stager rejection, no write/staging/network calls, and CLI refusal/blocked statuses.

## Decisions still needed before a 2.6 bundle

1. Review source bytes/imports and all runtime resource lookups for the approved
   GUI/project/basic-SPICE scope. Metadata classifications do not establish the
   minimum resource closure; optional and test modules remain to be distinguished.
2. Obtain a maintainer-approved canonical resolution or explicit provenance-backed
   policy for every collision and gitlink. Establish whether conflicting resources
   and external components are required; do not assume they are safe to exclude.
3. Review licenses/notices and every proposed inclusion/exclusion against exact
   pinned source identities. Approval is a later process, absent from this tool.
4. Design and separately approve any scoped stager, with blob/hash verification,
   an exact approved policy, complete omission/transform records and no weakening
   of the current full-source stager. No reduced staging mode exists here.
5. Integrate reviewed compatibility patches, a locked build/runtime/resource
   contract and a new PyQt6 bundle recipe. Then separately qualify the bundle,
   project lifecycle, selected simulation tools and installer behavior.

The same-user/root trust and concurrent-path-race limitations of the source
stager's local readers still apply; these are not OS sandbox guarantees. Native
Git transport remains a separate dependency for local inspection. The current
offline report proves inventory identity, not an executable application payload.
No existing package-verifier code, source-staging checks, historical evidence,
GUI authorizations, original development workspace, Git commit or PR was changed.
