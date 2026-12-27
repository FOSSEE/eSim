"""Read-only component-package content checks, independent of build/staging code.

The bounded old-ASCII CPIO checks build on the internship's legacy package
verification work. No legacy release constants, reconstruction helpers or private
artifacts are used. This module never extracts archives or executes their content.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import unicodedata
import xml.etree.ElementTree as ET
import zlib


MAX_CONTRACT_BYTES = 512 * 1024
MAX_METADATA_BYTES = 1024 * 1024
MAX_ARCHIVE_BYTES = 8 * 1024 * 1024
MAX_EXPANDED_BYTES = 16 * 1024 * 1024
MAX_ENTRY_BYTES = 4 * 1024 * 1024
MAX_ENTRIES = 1024
MAX_NAME_BYTES = 4096
MAX_MEMBER_BYTES = 2 * 1024 * 1024 * 1024
MEMBERS = frozenset({'Bom', 'Payload', 'Scripts', 'PackageInfo'})
SHA256 = re.compile(r'[0-9a-f]{64}')
EMPTY_SHA256 = hashlib.sha256(b'').hexdigest()


class VerificationError(ValueError):
    """An unsupported, malformed or mismatched verification input."""


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def exact_keys(value, keys, label):
    require(type(value) is dict and set(value) == set(keys),
            'Unexpected fields in ' + label)


def text(value):
    return (type(value) is str and bool(value) and value == value.strip()
            and not any(unicodedata.category(c).startswith('C') for c in value))


def safe_path(value):
    """Return one canonical archive-relative name; never resolve on disk."""
    require(type(value) is str, 'Archive path must be a string')
    require(len(value.encode('utf-8')) <= MAX_NAME_BYTES, 'Archive path too long')
    if value.startswith('./'):
        value = value[2:]
    if value == '.':
        return value
    require(bool(value) and '\\' not in value and ':' not in value,
            'Unsafe archive path')
    for component in value.split('/'):
        require(text(component) and component not in {'.', '..'}
                and not component.endswith('.')
                and unicodedata.normalize('NFC', component) == component,
                'Unsafe archive path')
    return value


def unique_names(names):
    folded = set()
    for name in names:
        key = name.casefold()
        require(key not in folded, 'Duplicate or case-colliding path')
        folded.add(key)


def hierarchy(entries):
    require('.' in entries and entries['.']['type'] == 'directory',
            'Explicit archive root directory required')
    for name in entries:
        if name == '.':
            continue
        parent = name.rpartition('/')[0] or '.'
        require(parent in entries and entries[parent]['type'] == 'directory',
                'Missing directory or file used as parent')


def validate_contract(contract):
    """Validate the closed v1 contract, including semantics beyond JSON Schema."""
    exact_keys(contract, {'schema_version', 'members', 'package_info',
                          'scripts', 'hooks'}, 'contract')
    require(type(contract['schema_version']) is int and contract['schema_version'] == 1,
            'Unsupported contract version')
    exact_keys(contract['members'], MEMBERS, 'member hashes')
    for digest in contract['members'].values():
        require(type(digest) is str and SHA256.fullmatch(digest), 'Invalid SHA-256')
    attrs = contract['package_info']
    require(type(attrs) is dict and {'identifier', 'version', 'install-location'} <= set(attrs),
            'Required package metadata attributes missing')
    for key, value in attrs.items():
        require(type(key) is str and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]*', key)
                and text(value), 'Invalid package metadata attribute')
    location = attrs['install-location']
    require(location.startswith('/') and (location == '/' or
            safe_path(location[1:]) == location[1:] and location[1:] != '.'),
            'Unsafe installation location in contract')
    scripts = contract['scripts']
    require(type(scripts) is dict and 1 <= len(scripts) <= MAX_ENTRIES,
            'Invalid Scripts inventory size')
    for path, record in scripts.items():
        require(safe_path(path) == path, 'Contract paths must be canonical')
        exact_keys(record, {'type', 'mode', 'sha256'}, 'Scripts inventory record')
        require(record['type'] in ('file', 'directory'), 'Unsupported inventory type')
        require(type(record['mode']) is str and re.fullmatch(r'0[0-7]{3}', record['mode']),
                'Invalid inventory permissions')
        require(type(record['sha256']) is str and SHA256.fullmatch(record['sha256']),
                'Invalid SHA-256')
        if record['type'] == 'directory':
            require(record['sha256'] == EMPTY_SHA256, 'Directory content must be empty')
    unique_names(scripts)
    hierarchy(scripts)
    hooks = contract['hooks']
    require(type(hooks) is dict and bool(hooks)
            and set(hooks) <= {'preinstall', 'postinstall'}, 'Unsupported hook declarations')
    paths = set()
    for hook in hooks.values():
        exact_keys(hook, {'path', 'interpreter', 'timeout'}, 'hook')
        path = hook['path']
        require(safe_path(path) == path and path in scripts and path not in paths,
                'Missing or duplicate hook path')
        paths.add(path)
        require(scripts[path]['type'] == 'file' and scripts[path]['mode'] == '0755',
                'Hooks must be regular files with mode 0755')
        require(text(hook['interpreter']) and hook['interpreter'].startswith('#!/')
                and '\n' not in hook['interpreter'] and '\r' not in hook['interpreter'],
                'Invalid expected hook interpreter')
        require(type(hook['timeout']) is str
                and re.fullmatch(r'[1-9][0-9]{0,5}', hook['timeout']), 'Invalid hook timeout')
    return contract


def load_contract(data):
    require(len(data) <= MAX_CONTRACT_BYTES, 'Contract exceeds size limit')

    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'Duplicate JSON key')
            result[key] = value
        return result

    def reject_constant(_):
        raise VerificationError('Non-finite JSON value')

    try:
        contract = json.loads(data.decode('utf-8'), object_pairs_hook=unique,
                              parse_constant=reject_constant)
        return validate_contract(contract)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise VerificationError('Malformed contract JSON') from error


def parse_cpio(data):
    """Inspect raw odc CPIO or one gzip stream, with bounded decompression."""
    require(len(data) <= MAX_ARCHIVE_BYTES, 'Scripts archive exceeds size limit')
    if data.startswith(b'\x1f\x8b'):
        try:
            decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
            raw = decoder.decompress(data, MAX_EXPANDED_BYTES + 1)
            require(len(raw) <= MAX_EXPANDED_BYTES, 'Expanded Scripts archive exceeds size limit')
            require(decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail,
                    'Truncated or concatenated gzip stream')
        except zlib.error as error:
            raise VerificationError('Malformed gzip stream') from error
    else:
        raw = data
    position, entries, contents = 0, {}, {}
    while True:
        header = raw[position:position + 76]
        require(len(header) == 76 and header[:6] == b'070707',
                'Expected complete old-ASCII CPIO header')
        require(all(c in b'01234567' for c in header[6:]), 'Invalid octal CPIO fields')
        mode = int(header[18:24], 8)
        nlink = int(header[36:42], 8)
        rdev = int(header[42:48], 8)
        name_size, size = int(header[59:65], 8), int(header[65:76], 8)
        position += 76
        require(2 <= name_size <= MAX_NAME_BYTES + 1, 'Invalid CPIO name length')
        require(size <= MAX_ENTRY_BYTES, 'CPIO entry exceeds size limit')
        require(position + name_size + size <= len(raw), 'Truncated CPIO record')
        name = raw[position:position + name_size]
        require(name.endswith(b'\0') and b'\0' not in name[:-1], 'Invalid CPIO name terminator')
        try:
            name = name[:-1].decode('utf-8')
        except UnicodeError as error:
            raise VerificationError('CPIO names must be UTF-8') from error
        position += name_size
        content = raw[position:position + size]
        position += size
        if name == 'TRAILER!!!':
            require(size == 0 and not any(raw[position:]), 'Unexpected CPIO trailer content')
            break
        path = safe_path(name)
        require(path not in entries, 'Duplicate CPIO entry')
        require(len(entries) < MAX_ENTRIES, 'CPIO entry-count limit exceeded')
        require(not mode & ~0o170777 and rdev == 0, 'Unsupported CPIO permissions/device')
        if stat.S_ISREG(mode):
            require(nlink == 1, 'Hard-linked CPIO entries unsupported')
            kind = 'file'
        elif stat.S_ISDIR(mode):
            require(size == 0 and nlink >= 1, 'Invalid CPIO directory')
            kind = 'directory'
        else:
            raise VerificationError('Symlinks and unsupported CPIO entries prohibited')
        entries[path] = {'type': kind, 'mode': f'{stat.S_IMODE(mode):04o}',
                         'sha256': sha256(content)}
        contents[path] = content
    unique_names(entries)
    hierarchy(entries)
    return entries, contents


def validate_metadata(data, contract):
    require(len(data) <= MAX_METADATA_BYTES, 'PackageInfo exceeds size limit')
    try:
        source = data.decode('utf-8')
        require('<!DOCTYPE' not in source.upper() and '<!ENTITY' not in source.upper(),
                'XML declarations of entities/DTDs prohibited')
        root = ET.fromstring(source)
    except (UnicodeError, ET.ParseError) as error:
        raise VerificationError('Malformed PackageInfo XML') from error
    require(root.tag == 'pkg-info' and root.attrib == contract['package_info'],
            'PackageInfo attributes differ from contract')
    containers = root.findall('.//scripts')
    require(len(containers) == 1 and containers[0] in list(root),
            'Expected one direct scripts declaration')
    container = containers[0]
    require(not container.attrib and not (container.text or '').strip(),
            'Malformed scripts declaration')
    observed = {}
    for child in container:
        require(child.tag not in observed and len(child) == 0
                and not (child.text or '').strip() and not (child.tail or '').strip(),
                'Duplicate or malformed hook declaration')
        observed[child.tag] = child.attrib
    expected = {name: {'file': './' + value['path'], 'timeout': value['timeout']}
                for name, value in contract['hooks'].items()}
    require(observed == expected, 'PackageInfo hooks differ from contract')
    return {'attributes': dict(root.attrib), 'hooks': observed}


def _fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mode,
            info.st_nlink, info.st_mtime_ns, info.st_ctime_ns)


def checked_path(path):
    """Reject links in the supplied path, including its ancestors."""
    path = Path(os.path.abspath(path))
    for component in (*reversed(path.parents), path):
        require(not component.is_symlink(), 'Symlinked input paths prohibited')
    return path


def read_regular(path, limit, collect=True):
    path = checked_path(path)
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1,
            'Input must be a regular, non-hard-linked file')
    require(before.st_size <= limit, 'Input exceeds size limit')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    descriptor = os.open(path, flags)
    chunks, count, digest = [], 0, hashlib.sha256()
    with os.fdopen(descriptor, 'rb') as stream:
        require(_fingerprint(before) == _fingerprint(os.fstat(stream.fileno())),
                'Input changed before reading')
        while True:
            chunk = stream.read(min(1024 * 1024, limit - count + 1))
            if not chunk:
                break
            count += len(chunk)
            require(count <= limit, 'Input exceeds size limit')
            digest.update(chunk)
            if collect:
                chunks.append(chunk)
        require(count == before.st_size
                and _fingerprint(before) == _fingerprint(os.fstat(stream.fileno()))
                and _fingerprint(before) == _fingerprint(path.lstat()),
                'Input changed during reading')
    return b''.join(chunks), digest.hexdigest(), _fingerprint(before)


def verify_contents(members_directory, contract_path):
    """Verify four already-separated members; never open a .pkg or extract it."""
    contract_data, _, contract_stamp = read_regular(contract_path, MAX_CONTRACT_BYTES)
    contract = load_contract(contract_data)
    root = checked_path(members_directory)
    require(root.is_dir(), 'Members input must be a directory')
    root_stamp = _fingerprint(root.stat())
    require({p.name for p in root.iterdir()} == MEMBERS, 'Member inventory differs from contract')
    hashes, data, stamps = {}, {}, {}
    for name in sorted(MEMBERS):
        limit = {'Scripts': MAX_ARCHIVE_BYTES, 'PackageInfo': MAX_METADATA_BYTES}.get(
            name, MAX_MEMBER_BYTES)
        content, digest, stamp = read_regular(root / name, limit,
                                              collect=name in {'Scripts', 'PackageInfo'})
        require(digest == contract['members'][name], 'Member SHA-256 mismatch: ' + name)
        hashes[name], stamps[name] = digest, stamp
        if name in {'Scripts', 'PackageInfo'}:
            data[name] = content
    entries, contents = parse_cpio(data['Scripts'])
    require(entries == contract['scripts'], 'Scripts inventory/content/permissions differ from contract')
    metadata = validate_metadata(data['PackageInfo'], contract)
    for hook in contract['hooks'].values():
        require(contents[hook['path']].startswith((hook['interpreter'] + '\n').encode('utf-8')),
                'Hook interpreter differs from contract')
    for name, stamp in stamps.items():
        require(_fingerprint((root / name).lstat()) == stamp, 'Member changed during verification')
    require(_fingerprint(root.stat()) == root_stamp
            and {p.name for p in root.iterdir()} == MEMBERS, 'Member directory changed during verification')
    require(_fingerprint(Path(contract_path).lstat()) == contract_stamp,
            'Contract changed during verification')
    return {'status': 'VERIFIED_PACKAGE_CONTENTS_UNAPPROVED', 'schema_version': 1,
            'contract_sha256': sha256(canonical_json(contract).encode('ascii')),
            'members': hashes, 'scripts': entries, 'package_info': metadata,
            'whole_package_verified': False, 'installation_authorized': False}
