# Static source dependency and resource-policy analysis

22 November 2026. The analysis implementation is synthetically verified. **Actual
application dependency analysis is PARTIAL because the pinned application bytes
are unavailable in this clone.** No resource policy is approved, source staged,
application/native code executed or remote component fetched.

## Evidence boundary and current blocker

The retained complete inventory proof binds 15,550 entries to eSim 2.6 commit
`d86c1891b4e1aced7ce84b910d6fba17025bd87c`. It identifies paths/object IDs but
does not contain Python source bytes. The pinned commit is absent from this
clone's Git object database. The checked-out `MacOS/src` is an older application.

Within the authorized workspace, **22 of 274 pinned Python files** have matching
bytes at corresponding paths below `MacOS/`; **45 differ** and **207 are absent**.
The analyzer accepts only bytes whose raw Git blob identity matches the pinned
inventory. Different-revision source is never parsed as eSim 2.6 evidence. It
does not read the original development workspace, acquire blobs from remotes or
copy/extract source into a new tree.

The principal filename candidate is `src/frontEnd/Application.py`, pinned blob
`92601b70fc804c70edc9fb60b64cb209b00e0be5`. Its local bytes differ, so the candidate
is **inventory-only**, not a verified launch route or analyzed GUI entry point.
There is no demonstrated complete GUI/project/basic-SPICE dependency closure.
No absence of a reference in this incomplete subset means a resource is unused.

## Implementation

`source_dependency_analyze.py` reuses `resource_preflight` to reverify the complete
pinned commit/tree proof, including all collisions and gitlinks. It reuses
`package_validation` for bounded regular-file reads and link rejection, and
`source_stage.git_id` to authenticate each source blob before parsing.

It statically inspects syntax through Python's standard-library AST, without
importing source modules, evaluating expressions, changing sys.path, loading
plugins, launching processes or consulting installed application dependencies.
Parsing uses a conservative Python 3.9 grammar for portable analysis. Unsupported
syntax is reported as unresolved, not broken application behavior.

Supported findings include:

- `import`/`from` dependencies, aliases, relative imports and possible from-import
  submodules. Imports inside functions, classes, try blocks and conditions retain
  context. Wildcard names remain uncertain.
- Candidate internal modules indexed beneath `src/`, including a sibling-module
  lookup hypothesis. Competing module/package paths are reported as ambiguous.
  Namespace-package behavior, real startup search roots and module shadowing are
  not resolved. Standard-library names use a fixed advisory subset, not discovery
  from the analyzer host. Other names are **external-or-missing-internal**, not
  proof that a distribution is installed or must be installed.
- Literal `importlib.import_module`/`__import__` calls and nonliteral dynamic
  imports. Alias recognition is a conservative syntax hypothesis, not a complete
  scope/control-flow binding analysis. Eval/exec, sys.path changes, glob/walk,
  native/process APIs and formatted runtime strings produce uncertainty records.
- Constant resource strings and conservative string/Path/join algebra. No variable,
  environment value or application resource helper is evaluated. Repository-root,
  source-parent and basename matches are explicitly labeled hypotheses. Absolute,
  unsafe or outside-anchor literals never trigger filesystem reads. References
  are bounded to 64 matches with an explicit truncation flag.
- Verified `__name__ == '__main__'` guards as entry-point candidates, and
  `Application.py`/`__main__.py` inventory filenames as weaker candidates. A guard
  can belong to an optional tool; it does not establish the main application's
  launch procedure or authorize execution.

Candidate resolution is deliberately incomplete. Local constants, arbitrary
helper functions, decorators, import hooks, plugins, non-Python configuration,
model includes, native loaders and runtime directory enumeration need additional
analysis/review. No executable import graph or full packaging recipe is produced.

The tool reads only inventory-listed `.py` paths below an explicitly supplied
existing source root. Extra root files are not discovered or selected. Limits
are 2,048 Python files, 2 MiB per inspected file and 32 MiB total inspected bytes.
The existing proof reader's 32 MiB JSON limit and trusted-custody assumptions apply.
Missing files and different-revision bytes remain coverage gaps; unsafe/link
inputs or exceeded limits cause refusal. This is not an OS sandbox against
hostile same-user/root changes.

## Findings from available pinned bytes

| Finding | Verified result |
| --- | ---: |
| Pinned Python paths | 274 |
| Matching bytes successfully parsed | 22 |
| Different-revision bytes excluded from AST analysis | 45 |
| Missing source files | 207 |
| Import records | 43 |
| Distinct internal-module candidates | 7 |
| External-or-missing-internal import names in this subset | 0 |
| Resource literal candidates | 7 |
| Nonliteral runtime-path uncertainties | 18 |
| Wildcard-import uncertainties | 23 |

The seven internal candidates are converter helpers beneath
`src/converter/schematic_converters/lib/PythonLib/`:
`attribute.py`, `component.py`, `component_instance.py`, `design.py`, `header.py`,
`misc.py`, `wire.py`. These are inclusion **candidates for review**, not proof they
belong in the initial GUI/project/basic-SPICE scope. Their references have exact
caller blob identities and AST line numbers.

The seven resource literals are converter suffix fragments such as `.lib`,
`.sch` and `.sch.sch`, with unresolved runtime filenames. None resolves to an
exact packaged resource. There is no confirmed GUI image/UI/model/example closure
from the available bytes. Zero external names in this subset does **not** imply
eSim has no external dependencies; the main GUI/import path is missing.
The PyQt6 migration direction and prior GUI qualifications are separate evidence,
not substitutes for analyzing the pinned source.

## Collision and gitlink impact

All **97** case/Unicode groups are under library resource paths and potentially
affect runtime resources. Each group retains every spelling and object identity,
reference evidence from the analyzed subset where available, and required next
evidence. **None is classified safe to exclude.** The main resolver, dynamic
library lookups, both branches' model/include dependencies, content differences
and license notices must be reviewed before a canonical policy can be proposed.

Both gitlinks retain exact identity
`de13d725c1ffd3e0754b22c0070c0a8be8b829e3`:

- `library/SubcircuitLibrary/esim_ic_files/sn54ls48/eSim`
- `library/SubcircuitLibrary/sn54ls48/eSim`

There are no direct references in the analyzed subset. That is insufficient
evidence to exclude them, especially because the main application is unparsed.
Component origin, exact commit contents, licenses and verified consumer/include
graphs remain required; no gitlink target was fetched or inspected. Neither
source collision handling nor gitlink validation was changed.

## Non-actionable machine-readable proposal

The generated proposal is deliberately a different closed format from Milestone
2's draft selection policy. Status is `ANALYSIS_PROPOSAL_NOT_RESOURCE_POLICY`.
It cannot be supplied as a valid inclusion/exclusion policy to the existing
resource or bundle preflight. There is no implicit conversion or staging route.

Each entry contains exact `path`, pinned `git_oid`, `mode`, category,
`proposed_action: defer`, reason, evidence references and confidence. Evidence
distinguishes an inventory identity from verified caller syntax/line references.
The complete proposal contains all 15,550 entries, including directories/links;
there is no implicit recursive selection or silent omission.

Categories and the actual proposal's nonzero counts:

| Category | Count | Meaning |
| --- | ---: | --- |
| `inclusion_candidate` | 7 | Syntax-supported converter helpers; runtime necessity/scope unqualified |
| `collision_affected` | 13,442 | Collision members and descendants; no omission/remapping |
| `external_component_review` | 48 | Additional optional integration components needing separate review |
| `unresolved_resource` | 2,053 | Insufficient packaging evidence |
| `exclusion_candidate` | 0 | No exclusion candidate established by this available inventory/subset |

The implementation can identify compiler-cache paths as weak exclusion-review
candidates in synthetic/future inputs, but never concludes those files are unused.
Example output files, documentation and unreferenced resources are not automatically
excluded. Category counts omit zero values in JSON. The two gitlinks also carry
external-component flags but are counted under collision-affected paths.

`--check-proposal` recomputes and requires exact equality with the non-actionable
proposal. Include/exclude actions, approval flags, omitted entries or changed
evidence are refused. A separately reviewed human resource policy remains future
work and must satisfy the unchanged earlier validators.

## Commands, evidence and verification

From the integration clone root, Python 3.9+:

```sh
python3 -B -m MacOS.source_dependency_analyze \
  --inventory-proof MacOS/.migration-work/resource-preflight-20261122-01/pinned-inventory-proof.json \
  --source-root MacOS

python3 -B -m MacOS.source_dependency_analyze \
  --inventory-proof MacOS/.migration-work/resource-preflight-20261122-01/pinned-inventory-proof.json \
  --source-root MacOS --output-kind proposal
```

Exit **3** means partial static evidence, no approval/staging. Invalid/unsafe
inputs or altered proposals return **1**; usage errors return **2**. There is no
ready/approval exit 0. Reports use deterministic sorted-key JSON, without timestamps
or local input-root paths. Literal strings are upstream source evidence, not host
path discovery. The tool writes stdout only; the caller retained fresh ignored
evidence files rather than overwriting previous milestone evidence.

Final evidence is under
`MacOS/.migration-work/source-dependency-20261122-02/`:

- `dependency-report.json`: SHA-256
  `e4a792ac12b8ab247041ccdb6f5178d5b3fc8c6b183f893f3d57a071f4a498f5`;
- `resource-policy-proposal.json`: SHA-256
  `70aba6a7be1109381d8670424e6991740faca4e0e9509484ae4546771dc1e32a`;
- `verification.json`: repeated-process equality, counts and CLI results.

Two analysis processes produced byte-identical reports; the proposal also passed
its independent CLI recheck. All returned **3**. Earlier preliminary run evidence
is retained separately. No package, bundle, source tree or authorization was created.

**224 tests passed**, zero failures/errors/skips, OS **0**, **0.671 s**: previous
189 plus **35** new tests. Coverage includes import/relative/conditional analysis,
dynamic uncertainty, resource extraction, lexical normalization, ambiguity,
missing/wrong-revision source, collisions/gitlinks, proposal refusal, determinism,
limits, links and no execution/staging/write calls. Fixtures remain inert data;
temporary test artifacts are cleaned up.

```sh
python3 -B -m unittest discover -s MacOS/tests -p 'test_source_dependency_analyze.py' -v
TMPDIR="$PWD/MacOS/.migration-work" python3 -B -m unittest discover -s MacOS/tests -v
```

## Exact next action before safe staging

First obtain separate authorization to make the already-preserved **pristine local
eSim 2.6 baseline** available as read-only analysis evidence. Supply actual blob
bytes matching the retained inventory, especially Application.py and the other
45 differing/207 absent files. This could use the preserved original source
baseline/archive through an explicitly reviewed evidence-only operation; it must
not use the modified development files as pristine replacements or extract a
complete conflicting tree. No external fetch is required if those local bytes
are available. Access to the other workspace is not assumed by this milestone.

Then rerun analysis, review the main GUI/project/library/example resolver and
native/model include paths, resolve dynamic/import-root uncertainties, and obtain
maintainer decisions for all collisions/gitlinks with license review. Only after
an explicit, provenance-backed resource policy is approved should a separate
scoped stager be designed/authorized. Keep the existing full-source refusal intact.
This milestone's tool/test completion is **not** a completed runtime-resource
analysis or permission to stage source.
