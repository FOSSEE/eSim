# Final internship report material — eSim Installer Development for macOS

Prepared 15 December 2026. This is an evidence-backed report draft; institution, supervisor names, internship dates and required university formatting should be completed from official records. Do not infer those details from unrelated projects.

## Abstract

The internship developed a safer macOS packaging route for FOSSEE eSim, beginning with investigation and hardening of an eSim 2.5 installer and progressing to a restricted eSim 2.6/PyQt6 ARM64 development application and unsigned hook-free installer. Work included source and compatibility analysis, separation of read-only resources from writable project state, Qt lifecycle/cursor/menu qualification, managed text/project workflows, verified external KiCad netlist export, bounded ngspice execution, numerical/plot verification, application freezing, independent payload/BOM validation and actual installation testing.

The final local Build 8 installation passed strict integrity checks and two automated installed LaunchServices sessions (57+32 checks). The six Divider DC sweep samples matched theory with maximum measured deviation0V; parent, worker and Qt exit codes were0. The final source-review subset passes528 synthetic tests without Qt imports or real application/native execution. These are separate layers of evidence, not one combined cumulative test count.

The outcome is a restricted development preview, not full upstream eSim parity: exact ARM64/macOS27.2 scope, external verified KiCad 10.0.8, fixed reviewed Divider DC sweep, five-minute supervised sessions, no schematic editing/SaveAs, broad model libraries or NGHDL. The package remains unsigned and unnotarized. Complete clean-checkout build orchestration and broader binary licensing closure remain future work.

## 1. Problem and objectives

Initial problems included machine-specific dependency locations, installer prerequisite/version handling, mutable application resources, migration from a legacy macOS eSim2.5/PyQt5 packaging tree, optional native integrations, and uncertainty over ARM64/Qt compatibility. The objective was to make concrete, testable progress while preserving historical applications, installers, real user projects and security controls.

Objectives: inspect the existing installer; harden prerequisite and failure behavior; establish source provenance; assess macOS changes against upstream eSim 2.6; qualify a private Python/PyQt6 environment; support a controlled GUI and project lifecycle; integrate a demonstrable primitive circuit workflow; freeze and package the application; independently verify and install it; prepare a reviewable official source contribution.

The work did not replace the entire eSim application or implement PyQt6 wholesale. It reused upstream eSim 2.6, its existing PyQt6 application code and the pinned XML connectivity converter. Original attribution and license identities are preserved.

## 2. Methodology

Work followed bounded milestones: inspect evidence before execution, make narrowly scoped changes, use synthetic temporary fixtures first, require separate artifact-bound runtime consent, compare actual saved data and numerical output, preserve failure evidence and stop on unexplained differences. Source, frozen and installed tests were treated as distinct qualification layers. Hashes, Git identities, process exit statuses, Qt cleanup, payload metadata and BOM checks supported conclusions rather than screenshots or function-return success alone.

Application isolation is a development boundary, not an OS sandbox against hostile native code. Work avoided security bypasses, real project migration and automatic dependency installation. Packages and native tools were exercised only under their specific approvals; full-system recovery was never implied by limited application/receipt rollback.

## 3. eSim 2.5 installer investigation and hardening

Historical work improved prerequisite detection, actionable aggregate errors, structured version/metadata handling and rebuilding/verification safeguards without automatically installing dependencies. An unsigned candidate was produced and independently inspected. The historical complete suite recorded153 passes (188.794s); an earlier candidate stage recorded119 passes (167.129s). These are successive historical suites, not counts to add or claim as freshly rerun on15December.

The earlier independent verification recorded41,611 application entries and4,152 signature-integrity checks with Payload/Bom/PackageInfo identities preserved. That established package/application integrity, not Developer ID trust, notarization or successful installation of that old candidate. This work remains preserved and is not silently reintroduced as current Build 8 installer hooks.

Primary historical reference: original review-2026-11-06/progress-summary.md and its linked installer evidence. Existing legacy macOS hooks and application files remain unchanged in the proposed official contribution.

## 4. eSim 2.6 source comparison and compatibility review

The initial exported-archive comparison reported8,577 added,69 modified,140 absent and5,123 unchanged paths. Export filtering limited that comparison; it was not represented as a complete Git-tree identity proof. Twenty macOS adaptations were assessed for reuse, replacement, redesign or deferral. Reviewing20 adaptations does not mean20 runtime-qualified ports.

The mentor-approved direction became eSim2.6/PyQt6. The pinned baseline is d86c1891b4e1aced7ce84b910d6fba17025bd87c. Later pristine acquisition verified9,500 required objects (8,309 blobs,1,190 trees,1 commit) and analyzed274 pinned Python files without checking out the complete case-colliding tree.

Ninety-seven case/Unicode collision groups and two unresolved gitlinks remain accounted for. Neither gitlink is silently initialized or excluded by a general source policy. The restricted selected GUI/core subset is separate from full application/library support. Its source/resource identities and exact compatibility patch are recorded; no full-source extraction or renaming is claimed.

The final proposed patch is a delta of3 modified and14 added files against the pinned source, with72 selected src files unchanged and46 unchanged pinned resource references. These counts describe the final selected snapshot, not every earlier adaptation ever investigated. The patch applies in an ephemeral exact-base check and all17 resulting changed/added file hashes match the qualified snapshot. Historical MacOS/src remains untouched.

## 5. Python/Qt qualification and native GUI failures

A private Python 3.11.18 ARM64 environment with PyQt6 6.11.0 and SIP 13.13.0 was qualified. M4D proved actual application startup and clean shutdown, but its short automated run did not establish persistent interactive stability. A later interactive session crashed with native SIGTRAP during toolbar cursor handling.

The earlier M4C Qt message-handler shutdown investigation was treated separately; the later cursor crash was not assumed to have the same cause. Existing crash evidence supported QTBUG-147602 as the most likely cursor cause. The corrected Qt6.11.2 runtime was checked against upstream fix evidence and installed in a separate environment; the old Qt6.11.0 environment was preserved. M4E recorded3 native cursor runs and180 operations, clean shutdown and no matching crash. M4F lasted300s with739 mouse movements,1,334 hover events and739 cursor changes without reproducing SIGTRAP, but native menu dropdowns failed and the backstop terminated it. Therefore M4F was not a full GUI PASS.

M4G isolated menu behavior: the corrected non-native fixture passed while native fixture evidence remained inconclusive. A development-only in-window menu adapter was applied before menu population. M4I qualified all five application menus, recorded201 spontaneous toolbar mouse movements,322 hover events,201 cursor changes and26 disabled menu actions, with instrumented normal Exit/Yes and OS/Qt exit0. Only ArrowCursor shape was recorded; no claim of every cursor shape or permanent crash resolution is made.

## 6. Project/editor state, failures and corrections

Initial synthetic investigation showed that cancelling editor closure could leave an editor alive while clearing project state. Development-only protection retained state on cancellation/save failure and treated history-write inconsistency as a STOP condition. Later ProjectSession persists history before releasing active project/buffer state, keeps dirty text on failure, supports conflict-aware writes/recovery drafts and prohibits further transitions after persistence errors.

Early real project qualification failed during workspace initialization because a temporary .esim-probe exclusive-open operation was rejected by an overly narrow development allowlist. The correction admitted one exact owned disposable probe, preserving traversal/symlink/save/native restrictions. A later regression test incorrectly expected a real retained authorization record to be absent. The fixture was isolated instead of deleting/resetting a consumed record; the original launcher continued refusing replay. M4K-C.1 recorded389 development tests and focused gate/regression results in that separate workspace; these are not added to today's528-test source subset.

Early frozen Build 4 manual project attempts proved only some creation/history/shutdown behavior; empty files and timeout did not qualify editing. Direct inspection and widget-level testing addressed editor activation, automatic selection/focus, save wiring, nonempty file content and unsaved-close Cancel. Build 5 became the independently verified project-enabled milestone. Failed attempts and Build 4 were preserved rather than relabeled successful.

## 7. Circuit simulation and dependency integration

The basic route reused the pinned upstream KicadNetlister XML converter while validating its accepted graph, values, source polarity, grounding and node mapping. Typed primitive analysis objects and generated decks reject arbitrary commands/includes/models. Native tools require exact identities, fresh owned outputs and explicit one-use budgets; no unrestricted native launcher was introduced.

An isolated ngspice 47 build was prepared, then qualified with explicit synthetic execution approval. Build 6 froze and executed a real Divider simulation with six verified samples and a plot, then produced an independently verified installer. Build 6 was actually installed and passed its installed qualification. Later Build 7 rebuilt affected ngspice components with clean portable paths, added integrated Finder consent/supervision, and passed actual installed Finder/manual-consent testing with37 functional checks. Those Build 7 results do not substitute for Build 8 qualification.

KiCad 10.0.8 remained an external verified distribution rather than being installed system-wide or bundled into the eSim package. Download interruption, storage constraints and bounded CLI startup diagnostics were investigated without uncontrolled retries. Fixture errors and wiring/rotation mistakes were preserved and corrected before successful real XML-to-SPICE-to-ngspice qualification. A supervised editor-view session exited0 after66.398s; the warning that an older-format schematic would be converted on save was retained. Successful viewing did not qualify editing/SaveAs.

Six separately authorized numerical cases covered additional source-level analyses, including DC/AC/transient ideas. They do not make those analyses supported Build 8 GUI features: the approved release enables only the exact reviewed Divider DC sweep. NumPy, Matplotlib, Pillow, watchdog, psutil, hdlparse, NGHDL and advanced libraries must not be declared integrated merely from upstream references. The restricted plot/table implementation uses Qt.

## 8. Build 8 consolidation and reduced scope

Newer Correction03 source evidence (48+29 checks) was reconciled against actual candidate inputs, avoiding regression to older bootstrap code. User-assisted schematic editing/SaveAs remained incomplete; it was explicitly excluded from release rather than hidden behind a PASS. The final preview provides an in-app read-only topology view of the exact Divider, not unrestricted KiCad authoring.

Low internal storage delayed freezing. Approved cache-only cleanup and a reviewed12GiB APFS sparsebundle on an external FAT32 volume provided a suitable workspace without formatting the drive or deleting research data. The5GiB internal/10GiB external reserve policy was preserved. Permission, symlink and metadata requirements were checked. Historical candidate drafts and qualification records remained intact.

## 9. Frozen application architecture and packaging

The qualified Build 8 stack is Python 3.11.18 ARM64, PyQt6 6.11.0, Qt6.11.2, SIP 13.13.0, PyInstaller 6.22.3 and bundled ngspice 47, with external verified KiCad10.0.8. It is a windowed one-folder app with separate consent parent and supervised worker, private persistent state, no automatic project restoration, disabled unsupported actions and a300s session ceiling. Ordinary use requires no Codex, development Python or manually generated authorization file.

Resources resolve from the verified bundle, writable project/configuration state stays outside the app, and native linkage stays inside the intended closure. Static verification recorded36 ARM64 objects,68 resolved bundled dependency references,219 reviewed Python archive modules and no personal developer-path literals in the reviewed artifact. Read-only licensing/provenance material and corresponding application/ngspice source accompany the local app.

The unsigned hook-free package used metadata-preserving payload preparation and a creator-metadata-free distribution-container construction. Independent verification checked XAR/CPIO bounds, path safety, duplicate/hard-link rules, exact file contents/modes/links, source-bound AppleDouble records and complete BOM membership. The directory AppleDouble nlink issue was resolved only through exact companion/source semantics, not a blanket exception; the original strict verifier remained unchanged.

The proposed standalone constructor does not yet include the complete metadata/privacy wrapper used locally. This is an explicit source-integration gap, not a reason to weaken verification.

## 10. Frozen and installed qualification results

| Layer | Actual result | Interpretation |
|---|---|---|
| Original source Correction03 |48+29 checks |Source evidence only; not frozen/installed substitution |
| Frozen Build 8 session1 |57 checks;129.671s |Project/text/Cancel, preview, actual export/conversion/simulation/plot |
| Frozen Build 8 session2 |32 checks;5.626s |Cross-launch state/results;zero native executions |
| Package |1,141 payload/BOM entries;570 source-app entries |Strict source-bound content and metadata checks |
| Installation |Standard macOS Installer succeeded |User authenticated manually; distinct Build 8 destination/receipt |
| Installed integrity |570 matching app entries;1,141 receipt BOM entries |Root:wheel, receipt/package BOM byte-identical, strict signatures |
| Installed session1 |57 checks;70.097s |Actual installed LaunchServices entry;export6.278s/simulation0.048s |
| Installed session2 |32 checks;3.282s |Cross-launch persistence;zero native tools |
| Process/lifecycle |Parent OS,worker OS,Qt exits0 |Actual parent exit observed by Darwin kqueue, not inferred from open |
| Numerical accuracy |Six samples;maximum deviation0V |V(out)=V(in)/2 over Vin0..5V |
| Fresh final source review |528 tests pass |101-file proposed subset; no Qt import or real Popen execution |

No frozen/installed automatic retry, backstop termination or matching new crash was recorded in these successful sessions. Six nonfatal macOS text-service diagnostics during installed typing and KiCad Fontconfig warnings are retained; exact typed saved content and all functional checks passed. Earlier Qt font fallback limitations remain documented.

Installed com.apple.provenance was absent on63 unchanged symlinks. Only that exact source-bound macOS-managed attribute omission was accepted under the previously established policy; all other metadata was compared strictly. No attributes were altered. A full-system backup was not available; accepted recovery was limited to the new app and receipt, preserving user projects and older builds.

The installed sessions used LaunchServices/open with fresh artifact-bound automatic consent. Literal manual Finder double-click, ordinary manual consent and manual KiCad-location UI were not independently tested for Build8. Build 7 did have separate real Finder/manual-consent evidence; it cannot be relabeled as Build 8 evidence.

## 11. Final artifact identity and supported functionality

Package: eSim-2.6-macOS-ARM64-Build8-UNSIGNED.pkg;49,965,514 bytes;SHA256 `4cf7adc8e743b49f121cce5e8ef7ea55926efd28e408511e69b4f3849d7002aa`.

Application inventory SHA256: `1053746f34a04c9fb1d77db2186108ddf2573cb590b6f71f74bb55c1d2b30090`. Version2.6.0/build8; identifier org.fossee.esim26.build8development.pkg; destination /Applications/eSim26Build8Development.app. The app is ad-hoc signed for integrity; the package is unsigned and neither is Developer ID/notarized distribution.

Supported tested scope: managed project create/open/close/reopen, text typing/save and unsaved-close Cancel, explicit private history/settings persistence, read-only Divider preview, exact KiCad XML export, SPICE conversion, real Divider DC sweep, numerical table/plot and normal shutdown.

Not supported: schematic editing/SaveAs or arbitrary authoring, arbitrary raw SPICE execution, broad model/component/subcircuit libraries, NGHDL, complete legacy compatibility, Intel Macs, unqualified macOS versions or full upstream eSim feature parity. Each local session is capped at300s, with one export<=60s and one simulation<=20s. Application guards are not a security sandbox against hostile code.

## 12. Official source contribution

PR655 in FOSSEE/eSim is open against installers and currently contains only the original build-validation/source-staging commits. The final review examined107 additions and recommends101, deferring four unused historical Build 7 launch files and two unused experimental schematic helpers without deleting them. Existing13 PR files and official MacOS/src/hooks remain unchanged. All101 proposed paths are under MacOS, text-only, with no personal paths, credentials, binary artifacts or runtime authorization records.

The contribution is organized into six proposed new commits: package verification, provenance/readiness tools, managed project/editor state, restricted circuit support, current Build 8 profile/compatibility patch, and truthful documentation. No commits, staging, pushes or PR changes occurred during review. Extend the existing PR instead of opening a duplicate; maintainers may request a separate main-source change later.

Source review confirmed528 synthetic tests for the narrowed subset and Python 3.11 grammar. Static lint still reports17 unused imports, no undefined-name reports; this is disclosed rather than called lint-clean. The clean-checkout build gap remains: portable dependency/resource assembly, locked acquisition, PyInstaller and exact metadata/privacy packaging orchestration are not yet complete. Local artifact qualification does not establish that this proposed checkout rebuilds the same application.

## 13. Challenges, lessons and future recommendations

Key lessons: a short GUI smoke test does not prove interactive stability; native crash evidence must distinguish startup/running/shutdown; higher Qt version numbers alone are not fix proof; manual selections must be cross-checked against recorded callbacks; failed authoring attempts must remain unqualified; code/data identities and transactional state matter more than successful function returns; AppleDouble/provenance differences need precise source-bound treatment; and packaging success is different from installation, signing trust and reproducible rebuilding.

Next priorities: integrate the existing portable build recipes/locks into a clean-checkout route; reduce unused imports and improve compact code readability in reviewed source-only follow-ups; add hosted POSIX test coverage after confirming platform assumptions; test ordinary Build 8 Finder/manual-consent/tool-location usability separately; review dependency-specific public binary source/notice obligations; broaden macOS compatibility deliberately; resolve library/gitlink policy with maintainers; then qualify schematic editing and additional circuits. NGHDL/PDK/model libraries and signing/notarization are later, separately scoped work.

## 14. Suggested report appendices and evidence index

Appendices should include a source-provenance table, environment/version inventory, architecture diagram, supported/unsupported matrix, synthetic test commands/results, frozen versus installed comparison, package identity, selected screenshots from existing evidence, challenges/failure corrections, and PR contribution summary. Do not publish private logs, absolute personal paths, user data, credentials, authorization nonces/consumption records, large artifacts or downloaded dependencies in the source PR.

Primary records: original milestone-4c/4d/4e/4f/4g/4h/4i reports; milestone-4j/4j1/4ka/4kb/4kc/4kc1 readiness/failure reports; pinned-source acquisition verification; build5/project and build6 simulation/install reports; Build 7 completion/install/Finder records; Correction03 and edit/SaveAs records; Build 8 frozen qualification, independent package verification, installed postinstall/final qualification and preservation reports. These are private evidence references, not copied raw into this public draft.

Historical test counts refer to their named suite and date; never sum153/184/389/61/240/528 as if they were distinct current tests. A fresh528-pass source run and historical artifact results are presented separately.

## 15. Dependency and licensing review

eSim's pinned GPLv3 notice, the upstream converter header and fixture/component provenance are preserved. The source PR adds no third-party binaries. The app includes license texts and corresponding application/ngspice source, but full dependency-specific binary redistribution/source obligations still need review before broader release. Refer to [PyQt licensing](https://www.riverbankcomputing.com/software/), [PyInstaller's exception](https://www.pyinstaller.org/en/stable/license.html), and [ngspice licensing](https://ngspice.sourceforge.io/devel.html), together with exact bundled-version notices. This report does not certify legal compliance merely because a LICENSE file exists.
