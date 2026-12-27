# AppleDouble verification correction — 1 December 2026

**PASS: static/content qualification of the existing unsigned GUI-development
package. Installation remains unqualified and unauthorized.** No app/package rebuild,
application modification, extraction, relaunch, installation or signing occurred.

## Root cause and authoritative evidence

The new hook-free verifier treated every regular CPIO record as an application
file and required nlink 1. In this pkg, directory-associated AppleDouble metadata
records are regular archive records but carry the associated directory's link
count. The first example is `Contents/.__CodeSignature`: mode 0100644, nlink 3,
163 bytes; its `Contents/_CodeSignature` companion is a directory with nlink 3.

Apple's [copyfile manual](https://github.com/apple-oss-distributions/copyfile/blob/9f91eb6ced021952278816cdc76ad68da8631ccb/copyfile.3)
documents AppleDouble serialization of extended metadata and its inverse.
Apple's [PAX implementation](https://github.com/apple-oss-distributions/file_cmds/blob/659a8a301e2acf0343f8b8673a154a2ca4d07084/pax/ar_subs.c)
demonstrates synthesis of companion `._` names and application of their metadata
to the corresponding node during unpacking. These establish the companion
semantics, not a public guarantee of pkgbuild's exact link-count serialization.
PAX is not asserted to be the implementation used by this closed-source pkgbuild.

Actual package inspection provides the artifact-specific evidence:

- 445 AppleDouble records map one-to-one to 445 approved app entries.
- All 445 link counts match their respective normal archive entries.
- All 121 directory metadata link counts also match the source directories'
  no-follow stat values, including counts 3, 4, 5 and larger values.
- All 891 archive entries have distinct device/inode identities: none describes
  another archive entry as the same inode.
- All 445 decoded metadata values equal the corresponding source xattrs.

The conclusion is that the observed higher counts are directory metadata, not
genuine archived hard links. This is a source-bound determination for this profile,
not permission to accept arbitrary `._` names or nlink values in other packages.

A second verifier error was exposed: its initial synthetic AppleDouble fixture
omitted two alignment bytes. Apple's
[copyfile layout](https://github.com/apple-oss-distributions/copyfile/blob/9f91eb6ced021952278816cdc76ad68da8631ccb/copyfile.c)
defines 32 FinderInfo bytes followed by two padding bytes. Thus `ATTR` starts at
byte 84, the attribute entry at byte 120 and its name at byte 131. The actual
163-byte records match that layout. The parser and synthetic fixture now use
those documented offsets and continue to reject nonzero padding or invalid bounds.

## Narrow correction

Only `hook_free_pkg_verify.py` and its tests implement the correction. The
production/legacy strict verifier and two-hook contract are byte-for-byte unchanged.

For directory-associated metadata, acceptance requires all of:

1. Unique archive device/inode identity; no shared identities even if nlink is 1.
2. Exactly one safe sibling mapping from `._name` to an existing approved directory.
3. Exact equality of metadata nlink, normal archived directory nlink and source
   directory nlink, using independent no-follow source evidence.
4. Regular metadata type/mode 0100644, root:wheel ownership, fully validated
   AppleDouble layout, no resource fork, zero FinderInfo/alignment/reserved fields
   and only the specifically supported `com.apple.provenance` attribute.
5. Exact metadata-value equality with source xattrs, followed by complete app
   path/type/mode/content/internal-symlink comparison and BOM correspondence.

Normal files/symlinks still require nlink 1. Malformed metadata, absent or incorrect
companions, unexplained counts, unknown attributes, shared inode identities,
unsafe paths, duplicates, extras and missing entries remain failures. Directory
metadata without approved source evidence fails closed. Nothing is extracted.

## Verification results

- **891 CPIO entries and 891 BOM entries verified**, including archive root,
  445 app entries (including app root), and 445 metadata records.
- File bytes, modes, internal symlink targets, exact inventory, source xattrs,
  BOM sizes/types/modes and root:wheel ownership match the profile.
- `/Applications` archive root is 0755; app destination is
  `/Applications/eSim26Development.app`.
- Package ID `org.fossee.esim26.development.pkg`, version 2.6.0, app build 3,
  non-relocation and strict bundle identity verified.
- Exactly Bom/Payload/PackageInfo, no Scripts or other installer hooks.
- 33 ARM64 native objects; deep/strict application signature verification exit 0.
  Payload identity preserves those signed bytes. App signing remains ad-hoc.
- Package signature inspection confirms unsigned status (expected exit 1).
- **295 regressions pass**, including 33 hook-free tests, of which 12 are new
  targeted cases for source-bound directory metadata, real hard links, shared
  inode identities, malformed/alignment data, link-count changes, incorrect
  companions, xattr changes and payload/BOM inconsistencies.
- Python 3.11 grammar, Git preservation and original-workspace integrity pass.

The existing 283-test failure-era evidence and blocked report remain preserved.
The new local evidence root is `.migration-work/appledouble-qualification-20261201-01/`:
`record-analysis.json`, `xattr-and-inode-analysis.json`, authoritative-source
snapshots/provenance, `focused-tests.log`, `regression.log`,
`independent-verification/verification.json`, native inspection output and
`completion.json`. Public documents contain no one-time authorization values.

## Unchanged checksums

| Artifact | SHA-256 before = after |
| --- | --- |
| Existing pkg, 31,040,702 bytes | `af6b90568b820a3d51e8a4b38185b865c41ef212976ed8ceb0b5449a940fce67` |
| App canonical inventory | `fd1af4066492e15d7ca46008502e693cee6ea548fe387bd791a57934a34bff0f` |
| Existing ZIP | `ad60777396d7cf81ae195f1f6d6b8ed6a52a838e9839c5e8561df5f063c97a86` |

Original workspace: 24,399 entries/16 symlinks retain the recorded aggregate hash.
HEAD, branch, index, tracked diff and remotes remain unchanged. No commit or push.

## Remaining limitations and next milestone

The pkg has passed content/static qualification, not installation or release
qualification. Its scope remains restricted GUI-only, ARM64 and macOS 27.2.
Project/editor workflows, simulation, native tools, networking, Intel and older
macOS remain unqualified. Retain the nonfatal Segoe UI Variable font fallback
warning, ad-hoc-only app signature, unsigned pkg and absence of notarization.
The component pkg does not independently enforce architecture/macOS prerequisites.
Source custody and same-user race limitations of the existing verifier still apply.
Ordinary XAR build-user metadata remains; anonymization/bit reproducibility is not claimed.

Recommended next milestone: prepare a recoverable installation-test plan on a
disposable ARM64/macOS 27.2 system, including filesystem/receipt baselines, collision
and rollback checks, post-install hash/signature comparison, and a separately
approved fresh installed-app GUI authorization. Neither installation nor GUI
execution is authorized by this report. Do not reuse the consumed smoke-test record.

Daily progress: resolved two false rejections in the separate hook-free verifier,
fully verified the first existing unsigned development pkg without rebuilding it,
and passed 295 regressions while preserving the package, app and ZIP identities.
