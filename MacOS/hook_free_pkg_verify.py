"""Separate read-only GUI-development pkg profile; never extracts or installs.

Supports bounded XAR, gzip/odc payloads and exact source-bound internal symlinks
and AppleDouble metadata. The existing two-hook contract is not modified.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import plistlib
import stat
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zlib

from . import package_validation as strict

LIMIT = 256 * 1024 * 1024
TOC_LIMIT = 2 * 1024 * 1024
ENTRY_LIMIT = 4096
require = strict.require


def inflate(data, maximum, gzip=False):
    try:
        d = zlib.decompressobj(31 if gzip else 15)
        out = d.decompress(data, maximum + 1)
        require(len(out) <= maximum and d.eof and not d.unused_data
                and not d.unconsumed_tail, 'Oversized, truncated or trailing compressed data')
        return out
    except zlib.error as error:
        raise strict.VerificationError('Invalid compression') from error


def xml(data):
    require(len(data) <= TOC_LIMIT and b'<!DOCTYPE' not in data.upper()
            and b'<!ENTITY' not in data.upper(), 'Unsafe XML')
    try:
        return ET.fromstring(data)
    except ET.ParseError as error:
        raise strict.VerificationError('Malformed XML') from error


def xar_members(data):
    require(28 <= len(data) <= LIMIT, 'Package size limit')
    magic, header, version, compressed, expanded, algorithm = struct.unpack('>IHHQQI', data[:28])
    require((magic, header, version, algorithm) == (0x78617221, 28, 1, 1), 'Unsupported XAR header')
    require(0 < compressed <= TOC_LIMIT and 0 < expanded <= TOC_LIMIT
            and 28 + compressed + 20 <= len(data), 'Invalid XAR TOC bounds')
    archived_toc = data[28:28 + compressed]
    toc_bytes = inflate(archived_toc, TOC_LIMIT)
    require(len(toc_bytes) == expanded, 'XAR TOC size mismatch')
    root = xml(toc_bytes)
    require(root.tag == 'xar' and len(root) == 1 and root[0].tag == 'toc', 'Unexpected XAR root')
    toc = root[0]; heap = data[28 + compressed:]
    require(len(toc.findall('checksum')) == 1, 'Missing or duplicate TOC checksum')
    checksum = toc.find('checksum')
    require(checksum.attrib == {'style': 'sha1'} and checksum.findtext('offset') == '0'
            and checksum.findtext('size') == '20', 'Unsupported TOC checksum')
    require(hashlib.sha1(archived_toc).digest() == heap[:20], 'TOC checksum mismatch')
    require(all(n.tag in {'checksum', 'creation-time', 'file'} for n in toc), 'Signed/unsupported XAR')
    intervals = [(0, 20)]; result = {}
    def decode(node):
        require(all(len(node.findall(k)) == 1 for k in
                    ('offset','length','size','encoding','archived-checksum','extracted-checksum')),
                'Missing/duplicate XAR data field')
        try:
            offset, length, size = (int(node.findtext(k)) for k in ('offset','length','size'))
        except (TypeError, ValueError) as error:
            raise strict.VerificationError('Invalid XAR data bounds') from error
        require(offset >= 20 and 0 < length <= LIMIT and 0 <= size <= LIMIT
                and offset + length <= len(heap), 'XAR member bounds')
        intervals.append((offset, offset + length)); packed = heap[offset:offset + length]
        for name in ('archived-checksum', 'extracted-checksum'):
            require(node.find(name).attrib == {'style': 'sha1'}, 'Unsupported member checksum')
        require(hashlib.sha1(packed).hexdigest() == node.findtext('archived-checksum'), 'Archived member checksum mismatch')
        encoding = node.find('encoding').get('style')
        require(encoding in {'application/x-gzip', 'application/octet-stream'}, 'Unsupported XAR encoding')
        out = inflate(packed, LIMIT) if encoding == 'application/x-gzip' else packed
        require(len(out) == size and hashlib.sha1(out).hexdigest() == node.findtext('extracted-checksum'),
                'Extracted member checksum/size mismatch')
        return out
    for entry in toc.findall('file'):
        require(len(entry.findall('name')) == 1 and len(entry.findall('type')) == 1
                and len(entry.findall('data')) == 1 and not entry.findall('file')
                and entry.findtext('type') == 'file', 'Unsupported XAR file')
        name = strict.safe_path(entry.findtext('name'))
        require(name in {'Bom','Payload','PackageInfo'} and name not in result,
                'Unexpected/duplicate member or installation hook')
        result[name] = decode(entry.find('data'))
        for ea in entry.findall('ea'):
            require(ea.findtext('name') == 'com.apple.provenance', 'Unexpected XAR extended attribute')
            decode(ea)  # Verify metadata bytes and account for their heap extent.
    require(set(result) == {'Bom','Payload','PackageInfo'}, 'Incomplete hook-free member inventory')
    end = 0
    for start, finish in sorted(intervals):
        require(start == end, 'Overlapping or unaccounted XAR heap data'); end = finish
    require(end == len(heap), 'Unaccounted trailing XAR data')
    return result


def parse_payload(data, directory_links=None):
    """Directory metadata needs exact source-bound evidence, never a suffix exemption.

    AppleDouble records can inherit their associated directory's nlink. They
    are not accepted as ordinary multiply-linked files: require unique archive
    identities, canonical metadata and matching source AND payload directories.
    """
    require(len(data) <= LIMIT and data.startswith(b'\x1f\x8b'), 'Expected bounded gzip payload')
    raw = inflate(data, LIMIT, gzip=True); position = 0; entries = {}
    identities = set(); link_counts = {}; candidates = []
    directory_links = {} if directory_links is None else dict(directory_links)
    while True:
        h = raw[position:position + 76]
        require(len(h) == 76 and h[:6] == b'070707' and all(c in b'01234567' for c in h[6:]),
                'Malformed old-ASCII CPIO header')
        mode, uid, gid, links, device = (int(h[a:b],8) for a,b in
                                       ((18,24),(24,30),(30,36),(36,42),(42,48)))
        name_size, size = int(h[59:65],8), int(h[65:76],8); position += 76
        require(2 <= name_size <= 4097 and size <= LIMIT and position + name_size + size <= len(raw),
                'Invalid CPIO bounds')
        name = raw[position:position + name_size]; position += name_size
        require(name[-1:] == b'\0' and b'\0' not in name[:-1], 'Invalid CPIO name')
        try:
            name = name[:-1].decode('utf-8')
        except UnicodeError as error:
            raise strict.VerificationError('Invalid CPIO UTF-8') from error
        content = raw[position:position + size]; position += size
        if name == 'TRAILER!!!':
            require(size == 0 and not any(raw[position:]), 'Unexpected CPIO trailer data'); break
        name = strict.safe_path(name)
        require(name not in entries and len(entries) < ENTRY_LIMIT, 'Duplicate/excessive CPIO entries')
        require(uid == gid == device == 0 and not mode & ~0o170777, 'Unsafe payload ownership/permissions/device')
        kind = stat.S_IFMT(mode)
        require(kind in {stat.S_IFREG,stat.S_IFDIR,stat.S_IFLNK}, 'Unsupported payload type')
        identity = (int(h[6:12],8),int(h[12:18],8))
        require(identity not in identities, 'Shared archive identity/hard link prohibited')
        identities.add(identity); link_counts[name] = links
        if kind == stat.S_IFDIR:
            require(size == 0 and links >= 1, 'Invalid directory or hard link')
            if name in directory_links:
                require(links == directory_links[name], 'Source/payload directory link-count mismatch')
        elif Path(name).name.startswith('._') and kind == stat.S_IFREG:
            # Defer identity-bound metadata validation until its companion has
            # been read; metadata can precede or follow the normal entry.
            require(links >= 1, 'Invalid directory or hard link'); candidates.append(name)
        else:
            require(links == 1, 'Invalid directory or hard link')
        entries[name] = {'mode':mode,'size':size,'content':content}
    strict.unique_names(entries)
    require('.' in entries and entries['.']['mode'] == 0o40755, 'Unsafe installation destination mode')
    for name in candidates:
        path = Path(name); target = (path.parent/path.name[2:]).as_posix()
        if target in directory_links:
            require(target in entries and stat.S_ISDIR(entries[target]['mode'])
                    and type(directory_links[target]) is int and directory_links[target] >= 1
                    and link_counts[name] == link_counts[target] == directory_links[target]
                    and entries[name]['mode'] == 0o100644,
                    'Directory metadata link-count/type mismatch')
            apple_double(entries[name]['content'])
        else:
            require(link_counts[name] == 1, 'Invalid directory or hard link')
            require(target not in entries or not stat.S_ISDIR(entries[target]['mode']),
                    'Directory metadata requires approved source link-count evidence')
    return entries


def source_inventory(app):
    rows = []; expected = {}
    require(not app.is_symlink() and stat.S_IMODE(app.stat().st_mode) == 0o755, 'Unsafe app root')
    for path in sorted(app.rglob('*')):
        info = path.lstat(); name = path.relative_to(app).as_posix(); strict.safe_path(name)
        mode = stat.S_IMODE(info.st_mode); row = {'path':name,'mode':mode}
        if stat.S_ISLNK(info.st_mode):
            require(path.exists() and path.resolve().is_relative_to(app), 'Escaping/dangling source symlink')
            target = os.readlink(path); row.update(type='symlink',target=target); content = target.encode()
        elif stat.S_ISDIR(info.st_mode):
            row.update(type='directory'); content = b''
        elif stat.S_ISREG(info.st_mode):
            content, digest, _ = strict.read_regular(path,LIMIT)
            row.update(type='file',size=len(content),sha256=digest)
        else:
            raise strict.VerificationError('Unsupported source entry')
        rows.append(row); expected[app.name+'/'+name] = {'mode':stat.S_IFMT(info.st_mode)|mode,'size':len(content),'content':content}
    expected[app.name] = {'mode':0o40755,'size':0,'content':b''}
    digest = hashlib.sha256((json.dumps(sorted(rows,key=lambda r:r['path']),sort_keys=True,separators=(',',':'))+'\n').encode()).hexdigest()
    return expected, digest


def mac_xattrs(path):
    """Read-only, no-follow macOS xattr snapshot; no attribute mutation."""
    require(sys.platform == 'darwin', 'AppleDouble comparison requires macOS xattr evidence')
    lib = ctypes.CDLL(None,use_errno=True)
    lib.listxattr.argtypes = [ctypes.c_char_p,ctypes.c_void_p,ctypes.c_size_t,ctypes.c_int]
    lib.listxattr.restype = ctypes.c_ssize_t
    lib.getxattr.argtypes = [ctypes.c_char_p,ctypes.c_char_p,ctypes.c_void_p,ctypes.c_size_t,ctypes.c_uint32,ctypes.c_int]
    lib.getxattr.restype = ctypes.c_ssize_t
    encoded = os.fsencode(path); count = lib.listxattr(encoded,None,0,1)
    require(0 <= count <= 65536, 'Cannot read bounded source xattrs')
    names = ctypes.create_string_buffer(count)
    require(lib.listxattr(encoded,names,count,1) == count, 'Source xattrs changed')
    result = {}
    for name in names.raw.split(b'\0'):
        if not name: continue
        size = lib.getxattr(encoded,name,None,0,0,1); require(0 <= size <= 65536,'Source xattr bounds')
        value = ctypes.create_string_buffer(size)
        require(lib.getxattr(encoded,name,value,size,0,1) == size,'Source xattr changed')
        result[name.decode()] = value.raw
    return result


def apple_double(content):
    require(len(content) >= 50, 'Malformed AppleDouble')
    magic, version, filler, count = struct.unpack('>II16sH',content[:26])
    require(magic == 0x00051607 and version == 0x00020000 and filler == b'Mac OS X        '
            and count == 2, 'Unsupported AppleDouble header')
    records = [struct.unpack('>III',content[26+i*12:38+i*12]) for i in range(2)]
    require(records[0][0:2] == (9,50) and records[1] == (2,len(content),0)
            and 50 + records[0][2] == len(content), 'Unsupported AppleDouble entries/resource fork')
    # Apple's apple_double_header_t has 32 FinderInfo bytes followed by pad[2].
    # attr_header_t therefore begins at byte 84, not 82. See copyfile.c.
    require(content[50:84] == bytes(34), 'Unexpected Finder metadata/alignment')
    h = content[84:120]; require(len(h) == 36, 'Missing AppleDouble attribute header')
    magic, debug, total, start, length, a,b,c,flags,n = struct.unpack('>8I2H',h)
    require(magic == 0x41545452 and debug == a == b == c == flags == 0
            and total == len(content) and start + length == len(content) and n == 1,
            'Unsupported AppleDouble attributes')
    require(len(content) >= 131, 'Truncated AppleDouble attribute entry')
    offset, size, flags, name_size = struct.unpack('>IIHB',content[120:131])
    require(flags == 0 and offset == start and size == length and 131 + name_size <= start,
            'AppleDouble attribute bounds')
    name = content[131:131+name_size]
    require(name == b'com.apple.provenance\0' and not any(content[131+name_size:start]),
            'Unexpected AppleDouble attribute')
    return {'com.apple.provenance':content[start:]}


def compare_payload(entries, expected, app, xattrs=mac_xattrs):
    normal = {'.':{'mode':0o40755,'size':0,'content':b''},**expected}; metadata = {}
    for name, entry in entries.items():
        if name in normal:
            require(entry == normal[name], 'Payload file/type/mode/content mismatch: '+name)
        else:
            p = Path(name); require(p.name.startswith('._'), 'Unexpected payload entry: '+name)
            target = (p.parent/p.name[2:]).as_posix()
            require(target in expected and target not in metadata and stat.S_ISREG(entry['mode'])
                    and stat.S_IMODE(entry['mode']) == 0o644, 'Unapproved AppleDouble target/type/mode')
            attributes = apple_double(entry['content'])
            require(attributes == xattrs(app.parent/target), 'AppleDouble/source xattr mismatch')
            metadata[target] = attributes
    require(set(normal).issubset(entries), 'Missing application payload entries')
    for target in expected:
        attributes = xattrs(app.parent/target)
        require(attributes == metadata.get(target,{}), 'Missing/unexpected extended attribute metadata')
    return len(metadata)


def validate_metadata(data, package_id, app_name, info, count):
    root = xml(data)
    require(root.tag == 'pkg-info', 'Invalid package metadata root')
    required = {'identifier':package_id,'version':info['CFBundleShortVersionString'],
                'install-location':'/Applications','relocatable':'false','auth':'root',
                'postinstall-action':'none','overwrite-permissions':'true','format-version':'2'}
    require(set(root.attrib) == set(required)|{'generator-version'}
            and all(root.get(k) == v for k,v in required.items()), 'Package metadata mismatch')
    tags = {'payload','bundle','bundle-version','upgrade-bundle','update-bundle','atomic-update-bundle','strict-identifier','relocate'}
    require(len(root) == len(tags) and {n.tag for n in root} == tags, 'Unexpected scripts/hooks or metadata elements')
    require(root.find('payload').get('numberOfFiles') == str(count), 'Payload count mismatch')
    require(set(root.find('payload').attrib) <= {'numberOfFiles','installKBytes'}, 'Unexpected payload metadata')
    require(not len(root.find('payload')) and not len(root.find('bundle')), 'Unexpected nested package metadata')
    require(root.find('bundle').attrib == {'path':'./'+app_name,'id':info['CFBundleIdentifier'],
            'CFBundleShortVersionString':info['CFBundleShortVersionString'],'CFBundleVersion':info['CFBundleVersion']}, 'Bundle metadata mismatch')
    for tag in ('bundle-version','upgrade-bundle','strict-identifier'):
        require(len(root.find(tag)) == 1 and root.find(tag)[0].tag == 'bundle'
                and root.find(tag)[0].attrib == {'id':info['CFBundleIdentifier']}, 'Bundle handling mismatch')
    require(all(len(root.find(tag)) == 0 for tag in ('update-bundle','atomic-update-bundle','relocate')),
            'Unexpected bundle behavior')
    return required


def validate_bom(text, entries):
    """Compare lsbom -p fmugs output with the independently parsed CPIO."""
    observed = {}
    for line in text.splitlines():
        fields = line.split('\t'); require(len(fields) == 5, 'Malformed BOM listing')
        name = strict.safe_path(fields[0]); require(name not in observed,'Duplicate BOM entry')
        require(name in entries, 'Unexpected BOM entry')
        mode,uid,gid = int(fields[1],8),int(fields[2]),int(fields[3])
        require(uid == gid == 0, 'Unsafe BOM ownership')
        expected = entries[name]
        if Path(name).name.startswith('._'):
            p = Path(name); target = (p.parent/p.name[2:]).as_posix()
            require(expected['mode'] == 0o100644 and target in entries
                    and mode == entries[target]['mode'] and fields[4] == '0',
                    'AppleDouble BOM mismatch')
            apple_double(expected['content'])
        else:
            require(mode == expected['mode'], 'BOM mode/type mismatch')
            if stat.S_ISREG(mode) or stat.S_ISLNK(mode):
                require(fields[4] == str(expected['size']), 'BOM size mismatch')
        observed[name] = mode
    require(set(observed) == set(entries), 'BOM/payload inventories differ')
    return len(observed)


def verify(package, app, expected_digest, package_id):
    package = strict.checked_path(package); app = strict.checked_path(app)
    data, digest, stamp = strict.read_regular(package,LIMIT)
    expected, app_digest = source_inventory(app)
    require(app_digest == expected_digest, 'Application no longer matches qualified identity')
    directory_links = {name:(app.parent/name).lstat().st_nlink for name,entry in expected.items()
                       if stat.S_ISDIR(entry['mode'])}
    members = xar_members(data); entries = parse_payload(members['Payload'],directory_links)
    metadata_count = compare_payload(entries,expected,app)
    info = plistlib.loads(expected[app.name+'/Contents/Info.plist']['content'])
    metadata = validate_metadata(members['PackageInfo'],package_id,app.name,info,len(entries))
    natives = []
    for name, entry in expected.items():
        h = entry['content'][:8]
        if h[:4] == b'\xcf\xfa\xed\xfe':
            require(len(h) == 8 and struct.unpack('<II',h) == (0xfeedfacf,0x0100000c),'Non-ARM64 native object')
            natives.append(name)
    require(natives and info.get('LSMinimumSystemVersion') == '27.2','Missing ARM64/macOS scope')
    _, after = source_inventory(app); require(after == app_digest, 'Source app changed during verification')
    require(strict._fingerprint(package.lstat()) == stamp, 'Package changed during verification')
    report = {'profile':'hook-free-gui-development-v1','status':'PAYLOAD_VERIFIED_BOM_CHECK_PENDING',
              'package_sha256':digest,'package_bytes':len(data),'package_metadata':metadata,
              'bundle_identifier':info['CFBundleIdentifier'],'bundle_version':info['CFBundleVersion'],
              'application_inventory_sha256':app_digest,'application_entries_including_root':len(expected),
              'payload_entries_including_root':len(entries),'apple_double_records':metadata_count,
              'apple_double_directory_records':sum(Path(name).name.startswith('._') and
                  (Path(name).parent/Path(name).name[2:]).as_posix() in directory_links for name in entries),
              'unique_cpio_identities':len(entries),'directory_metadata_bound_to_source_link_counts':True,
              'native_arm64_objects':len(natives),'minimum_macos':info['LSMinimumSystemVersion'],
              'installer_hooks':[],'unsigned_xar':True,'installed':False,
              'limitations':['GUI-only; no project/simulation/native-tool qualification',
                             'ARM64 and macOS 27.2 only','Ad-hoc app signatures; no notarization',
                             'Font fallback warning retained','Not installation-qualified']}
    return report, members['Bom'], entries


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('package','app','expected-inventory-sha256','package-id','report-directory'):
        parser.add_argument('--'+flag,required=True)
    args = parser.parse_args(argv)
    output = None; created = False
    try:
        require(sys.platform == 'darwin','Native BOM/signature inspection requires macOS')
        require(strict.SHA256.fullmatch(args.expected_inventory_sha256),'Invalid expected digest')
        output = strict.checked_path(args.report_directory)
        for source in (strict.checked_path(args.app),strict.checked_path(args.package)):
            require(not source.is_relative_to(output) and not output.is_relative_to(source),'Report/input paths overlap')
        output.mkdir(mode=0o700)  # Never overwrite a prior report, including failure.
        created = True
        report,bom,entries = verify(Path(args.package),Path(args.app),args.expected_inventory_sha256,args.package_id)
        with (output/'Bom').open('xb') as stream:stream.write(bom)
        commands = []
        def inspect(command, expected_code=0):
            p = subprocess.run(command,capture_output=True,text=True,timeout=30,
                               env={**os.environ,'LC_ALL':'C','LANG':'C'})
            commands.append({'command':command,'exit_code':p.returncode,'stdout':p.stdout,'stderr':p.stderr})
            require(p.returncode == expected_code,'Native inspection failed: '+command[0])
            return p
        listing = inspect(['/usr/bin/lsbom','-p','fmugs',str(output/'Bom')]).stdout
        report['bom_entries_verified'] = validate_bom(listing,entries)
        inspect(['/usr/bin/codesign','--verify','--deep','--strict',args.app])
        signature = inspect(['/usr/sbin/pkgutil','--check-signature',args.package],1)
        require('Status: no signature' in signature.stdout,'Package is not confirmed unsigned')
        _, digest, _ = strict.read_regular(Path(args.package),LIMIT,collect=False)
        require(digest == report['package_sha256'],'Package changed during native inspection')
        _, app_digest = source_inventory(Path(args.app))
        require(app_digest == report['application_inventory_sha256'],'Application changed during native inspection')
        report.update(status='PASS_UNSIGNED_GUI_DEVELOPMENT_PACKAGE',application_signature_integrity=True,
                      package_signature='unsigned',installation_qualified=False)
        (output/'native-inspection.json').write_text(json.dumps(commands,indent=2)+'\n')
        (output/'verification.json').write_text(json.dumps(report,sort_keys=True,indent=2)+'\n')
        print(json.dumps(report,sort_keys=True));return 0
    except (ValueError,OSError,subprocess.SubprocessError,struct.error) as error:
        report = {'status':'HOOK_FREE_VERIFICATION_FAILED','error':str(error)}
        if created and output is not None and not (output/'verification.json').exists():
            with (output/'FAILED.json').open('x') as stream:json.dump(report,stream,sort_keys=True)
        print(json.dumps(report,sort_keys=True));return 1


if __name__ == '__main__':
    raise SystemExit(main())
