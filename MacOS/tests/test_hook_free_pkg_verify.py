"""Portable inert fixtures: no pkgbuild, application, installation or extraction."""
import gzip
import hashlib
import json
from pathlib import Path
import plistlib
import stat
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib

from MacOS import hook_free_pkg_verify as v
from MacOS import package_validation as strict
from MacOS.esim26_development_entry import bundle_inventory_digest


def cpio(records, links=None, inodes=None):
    result = b''
    for inode,(name,mode,content) in enumerate([*records,('TRAILER!!!',0,b'')]):
        nlink=(links or {}).get(name,1);inode=(inodes or {}).get(name,inode)
        name = name.encode()+b'\0'
        h = '070707'+''.join(f'{x:06o}' for x in [0,inode,mode,0,0,nlink,0])+f'{0:011o}{len(name):06o}{len(content):011o}'
        result += h.encode()+name+content
    return gzip.compress(result,mtime=0)


def xar(members):
    root=ET.Element('xar');toc=ET.SubElement(root,'toc');ch=ET.SubElement(toc,'checksum',style='sha1')
    ET.SubElement(ch,'offset').text='0';ET.SubElement(ch,'size').text='20';heap=b''
    for name,content in members:
        f=ET.SubElement(toc,'file');ET.SubElement(f,'name').text=name;ET.SubElement(f,'type').text='file'
        d=ET.SubElement(f,'data')
        for key,value in [('offset',len(heap)+20),('length',len(content)),('size',len(content))]:ET.SubElement(d,key).text=str(value)
        ET.SubElement(d,'encoding',style='application/octet-stream')
        for key in ('archived-checksum','extracted-checksum'):ET.SubElement(d,key,style='sha1').text=hashlib.sha1(content).hexdigest()
        heap+=content
    raw=ET.tostring(root);packed=zlib.compress(raw)
    return struct.pack('>IHHQQI',0x78617221,28,1,len(packed),len(raw),1)+packed+hashlib.sha1(packed).digest()+heap


def double(value=b'12345678901'):
    name=b'com.apple.provenance\0';start=152;end=start+len(value)
    return (struct.pack('>II16sH',0x51607,0x20000,b'Mac OS X        ',2)
            +struct.pack('>III',9,50,end-50)+struct.pack('>III',2,end,0)+bytes(34)
            +struct.pack('>8I2H',0x41545452,0,end,start,len(value),0,0,0,0,1)
            +struct.pack('>IIHB',start,len(value),0,len(name))+name
            +bytes(start-131-len(name))+value)


class HookFreeTests(unittest.TestCase):
    def records(self):return [('.',0o40755,b''),('Fixture.app',0o40755,b''),('Fixture.app/file',0o100644,b'fixture')]
    def parsed(self):return v.parse_payload(cpio(self.records()))
    def expected(self):return {k:x for k,x in self.parsed().items() if k!='.'}
    def test_valid_xar_and_payload(self):
        members=v.xar_members(xar([('Bom',b'bom'),('Payload',cpio(self.records())),('PackageInfo',b'<pkg-info/>')]))
        self.assertEqual(v.parse_payload(members['Payload']),self.parsed())
    def test_hooks_extra_and_duplicate_members_rejected(self):
        for names in [('Bom','Payload','Scripts'),('Bom','Payload','PackageInfo','Scripts'),('Bom','Payload','PackageInfo','Bom')]:
            with self.assertRaises(ValueError):v.xar_members(xar([(n,b'inert') for n in names]))
    def test_toc_and_member_tampering_rejected(self):
        good=xar([('Bom',b'bom'),('Payload',b'payload'),('PackageInfo',b'xml')])
        for index in (30,len(good)-1):
            bad=bytearray(good);bad[index]^=1
            with self.assertRaises(ValueError):v.xar_members(bytes(bad))
    def test_xar_truncation_and_trailing_data_rejected(self):
        good=xar([('Bom',b'bom'),('Payload',b'payload'),('PackageInfo',b'xml')])
        for bad in (good[:10],good[:-1],good+b'unknown'):
            with self.assertRaises(ValueError):v.xar_members(bad)
    def test_archive_bounds_and_compression_rejected(self):
        for data in (b'bad',gzip.compress(b'x'*100)):
            with self.assertRaises(ValueError):v.inflate(data,10,gzip=True)
        with self.assertRaises(ValueError):v.inflate(gzip.compress(b'ok')+b'bad',100,gzip=True)
    def test_traversal_and_duplicate_payload_rejected(self):
        for extra in [('../outside',0o100644,b'x'),('/outside',0o100644,b'x'),('Fixture.app/file',0o100644,b'x')]:
            with self.assertRaises(ValueError):v.parse_payload(cpio(self.records()+[extra]))
    def test_malformed_and_special_entries_rejected(self):
        for data in [gzip.compress(b'bad'),cpio([('.',0o40755,b''),('device',0o20600,b'')]),cpio([('.',0o40700,b'')])]:
            with self.assertRaises(ValueError):v.parse_payload(data)
    def test_setuid_rejected(self):
        with self.assertRaises(ValueError):v.parse_payload(cpio(self.records()+[('Fixture.app/evil',0o104755,b'x')]))
    def test_directory_apple_double_inherited_link_count_remains_blocked(self):
        raw=bytearray(gzip.decompress(cpio(self.records()+[('Fixture.app/._directory',0o100644,double())])))
        position=0
        while True:
            header=raw[position:position+76];n=int(header[59:65],8);size=int(header[65:76],8)
            name=bytes(raw[position+76:position+76+n-1])
            if name==b'Fixture.app/._directory':
                raw[position+36:position+42]=b'000003';break
            position+=76+n+size
        with self.assertRaisesRegex(ValueError,'Invalid directory or hard link'):
            v.parse_payload(gzip.compress(raw,mtime=0))
    def directory_fixture(self, metadata=None):
        return self.records()+[('Fixture.app/directory',0o40755,b''),
                              ('Fixture.app/._directory',0o100644,double() if metadata is None else metadata)]
    def directory_payload(self, metadata=None, links=None, evidence=None, inodes=None):
        return v.parse_payload(cpio(self.directory_fixture(metadata),
             {'Fixture.app/directory':3,'Fixture.app/._directory':3} if links is None else links,inodes),
             {'Fixture.app/directory':3} if evidence is None else evidence)
    def test_approved_directory_metadata_inherited_nlink(self):
        entries=self.directory_payload();expected={k:e for k,e in entries.items() if k!='.' and not Path(k).name.startswith('._')}
        attrs=lambda p:{'com.apple.provenance':b'12345678901'} if p.name=='directory' else {}
        self.assertEqual(v.compare_payload(entries,expected,Path('/fixture/Fixture.app'),attrs),1)
    def test_regular_file_genuine_hard_link_rejected(self):
        for n in (0,2,3,98):
            with self.assertRaisesRegex(ValueError,'Invalid directory or hard link'):
                v.parse_payload(cpio(self.records(),{'Fixture.app/file':n}))
    def test_shared_inode_hard_link_even_claiming_nlink_one_rejected(self):
        with self.assertRaisesRegex(ValueError,'Shared archive identity'):
            v.parse_payload(cpio(self.records(),inodes={'Fixture.app/file':1}))
    def test_metadata_shared_inode_with_directory_rejected(self):
        with self.assertRaisesRegex(ValueError,'Shared archive identity'):
            self.directory_payload(inodes={'Fixture.app/._directory':3})
    def test_directory_metadata_wrong_source_or_payload_counts_rejected(self):
        for links in ({'Fixture.app/directory':3,'Fixture.app/._directory':1},
                      {'Fixture.app/directory':3,'Fixture.app/._directory':2},
                      {'Fixture.app/directory':4,'Fixture.app/._directory':4},
                      {'Fixture.app/directory':3,'Fixture.app/._directory':98}):
            with self.assertRaises(ValueError):self.directory_payload(links=links)
        with self.assertRaises(ValueError):self.directory_payload(evidence={'Fixture.app/directory':True})
    def test_directory_metadata_requires_explicit_source_evidence(self):
        with self.assertRaises(ValueError):self.directory_payload(evidence={})
    def test_metadata_for_regular_file_never_inherits_high_nlink(self):
        records=self.records()+[('Fixture.app/._file',0o100644,double())]
        with self.assertRaises(ValueError):
            v.parse_payload(cpio(records,{'Fixture.app/._file':3}),{})
    def test_missing_or_wrong_kind_directory_companion_rejected(self):
        for records in [self.directory_fixture()[0:3]+[self.directory_fixture()[-1]],
                        self.records()+[('Fixture.app/directory',0o100644,b'fake'),self.directory_fixture()[-1]]]:
            with self.assertRaises(ValueError):
                v.parse_payload(cpio(records,{'Fixture.app/._directory':3}),{'Fixture.app/directory':3})
    def test_malformed_directory_metadata_never_uses_exception(self):
        for bad in (b'garbage',double()[:-1],double()+b'extra',double().replace(b'ATTR',b'EVIL')):
            with self.assertRaises(ValueError):self.directory_payload(metadata=bad)
    def test_documented_apple_double_alignment_and_bounds(self):
        good=double();self.assertEqual(good[82:84],b'\0\0');self.assertEqual(good[84:88],b'ATTR')
        for index in (50,82,83):
            bad=bytearray(good);bad[index]=1
            with self.assertRaises(ValueError):v.apple_double(bytes(bad))
        with self.assertRaises(ValueError):v.apple_double(good[:82]+good[84:])
    def test_directory_metadata_changed_xattrs_rejected(self):
        entries=self.directory_payload();expected={k:e for k,e in entries.items() if k!='.' and not Path(k).name.startswith('._')}
        with self.assertRaisesRegex(ValueError,'xattr mismatch'):
            v.compare_payload(entries,expected,Path('/fixture/Fixture.app'),lambda p:{'com.apple.provenance':b'tampered'})
    def test_directory_metadata_bom_matches_underlying_directory_not_transport_type(self):
        entries=self.directory_payload()
        good='.\t40755\t0\t0\t\n./Fixture.app\t40755\t0\t0\t\n./Fixture.app/file\t100644\t0\t0\t7\n./Fixture.app/directory\t40755\t0\t0\t\n./Fixture.app/._directory\t40755\t0\t0\t0\n'
        self.assertEqual(v.validate_bom(good,entries),5)
        for bad in (good.replace('._directory\t40755','._directory\t100644'),
                    good.replace('._directory\t40755\t0\t0\t0','._directory\t40755\t0\t0\t163'),
                    good.replace('._directory','._missing'),good+good.splitlines(True)[0]):
            with self.assertRaises(ValueError):v.validate_bom(bad,entries)
    def test_exact_payload_and_missing_extra_modified_rejected(self):
        entries=self.parsed();expected=self.expected();empty=lambda p:{}
        self.assertEqual(v.compare_payload(entries,expected,Path('/fixture/Fixture.app'),empty),0)
        for bad in [{k:x for k,x in entries.items() if k!='Fixture.app/file'},
                    {**entries,'extra':{'mode':0o100644,'size':0,'content':b''}},
                    {**entries,'Fixture.app/file':{'mode':0o100644,'size':7,'content':b'tampered'}}]:
            with self.assertRaises(ValueError):v.compare_payload(bad,expected,Path('/fixture/Fixture.app'),empty)
    def test_internal_symlink_exact_target(self):
        entries=v.parse_payload(cpio(self.records()+[('Fixture.app/link',0o120755,b'file')]))
        expected={k:x for k,x in entries.items() if k!='.'}
        v.compare_payload(entries,expected,Path('/fixture/Fixture.app'),lambda p:{})
        changed={**entries,'Fixture.app/link':{**entries['Fixture.app/link'],'content':b'../outside'}}
        with self.assertRaises(ValueError):v.compare_payload(changed,expected,Path('/fixture/Fixture.app'),lambda p:{})
    def test_source_digest_matches_qualified_algorithm(self):
        # macOS /var is a symlink: retain the strict ancestor-link guard.
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'.migration-work') as d:
            app=Path(d)/'Fixture.app';app.mkdir();(app/'Contents').mkdir();(app/'Contents/file').write_bytes(b'x')
            (app/'Contents/link').symlink_to('file')
            self.assertEqual(v.source_inventory(app)[1],bundle_inventory_digest(app))
            (app/'Contents/escape').symlink_to('/outside')
            with self.assertRaises(ValueError):v.source_inventory(app)
    def test_apple_double_exact_xattrs(self):
        data=double();self.assertEqual(v.apple_double(data),{'com.apple.provenance':b'12345678901'})
        expected=self.expected();entries=self.parsed();entries['Fixture.app/._file']={'mode':0o100644,'size':len(data),'content':data}
        attrs=lambda p: {'com.apple.provenance':b'12345678901'} if p.name=='file' else {}
        self.assertEqual(v.compare_payload(entries,expected,Path('/fixture/Fixture.app'),attrs),1)
        with self.assertRaises(ValueError):v.compare_payload(entries,expected,Path('/fixture/Fixture.app'),lambda p:{})
    def test_apple_double_arbitrary_data_or_target_rejected(self):
        for data in (b'arbitrary',double()+b'extra',double().replace(b'com.apple.provenance',b'com.apple.XXXXXXXXX')):
            with self.assertRaises(ValueError):v.apple_double(data)
        entries={**self.parsed(),'Fixture.app/._foreign':{'mode':0o100644,'size':len(double()),'content':double()}}
        with self.assertRaises(ValueError):v.compare_payload(entries,self.expected(),Path('/fixture/Fixture.app'),lambda p:{})
    def test_missing_xattr_metadata_rejected(self):
        with self.assertRaises(ValueError):v.compare_payload(self.parsed(),self.expected(),Path('/fixture/Fixture.app'),lambda p:{'com.apple.provenance':b'abc'})
    def test_bom_inventory_permissions_and_ownership(self):
        good='.\t40755\t0\t0\t\n./Fixture.app\t40755\t0\t0\t\n./Fixture.app/file\t100644\t0\t0\t7\n'
        self.assertEqual(v.validate_bom(good,self.parsed()),3)
        for bad in (good.replace('100644','100755'),good.replace('\t0\t0\t','\t501\t20\t'),good+good.splitlines(True)[0],good.rsplit('\n',2)[0]+'\n'):
            with self.assertRaises(ValueError):v.validate_bom(bad,self.parsed())
    def metadata(self):
        return b'''<pkg-info overwrite-permissions="true" relocatable="false" identifier="org.example.pkg" postinstall-action="none" version="2.6.0" format-version="2" generator-version="fixture" install-location="/Applications" auth="root"><payload numberOfFiles="3"/><bundle path="./Fixture.app" id="org.example.app" CFBundleShortVersionString="2.6.0" CFBundleVersion="3"/><bundle-version><bundle id="org.example.app"/></bundle-version><upgrade-bundle><bundle id="org.example.app"/></upgrade-bundle><update-bundle/><atomic-update-bundle/><strict-identifier><bundle id="org.example.app"/></strict-identifier><relocate/></pkg-info>'''
    def check_metadata(self,data):
        info={'CFBundleIdentifier':'org.example.app','CFBundleShortVersionString':'2.6.0','CFBundleVersion':'3'}
        return v.validate_metadata(data,'org.example.pkg','Fixture.app',info,3)
    def test_valid_metadata(self):self.assertEqual(self.check_metadata(self.metadata())['install-location'],'/Applications')
    def test_metadata_hooks_wrong_destination_version_and_relocation(self):
        data=self.metadata()
        for bad in [data.replace(b'</pkg-info>',b'<scripts><postinstall file="evil"/></scripts></pkg-info>'),data.replace(b'/Applications',b'/tmp'),data.replace(b'2.6.0',b'2.5.0'),data.replace(b'relocatable="false"',b'relocatable="true"'),data.replace(b'numberOfFiles="3"',b'numberOfFiles="99"')]:
            with self.assertRaises(ValueError):self.check_metadata(bad)
    def test_unsafe_xml_rejected(self):
        for data in (b'<invalid',b'<!DOCTYPE x><x/>',b'<!ENTITY x "abc"><x/>'):
            with self.assertRaises(ValueError):v.xml(data)
    def test_deterministic_payload(self):
        self.assertEqual(self.parsed(),self.parsed())
        self.assertEqual(v.xar_members(xar([('Bom',b'b'),('Payload',b'p'),('PackageInfo',b'i')])),
                         v.xar_members(xar([('Bom',b'b'),('Payload',b'p'),('PackageInfo',b'i')])))
    def test_strict_two_hook_profile_preserved(self):
        self.assertEqual(strict.MEMBERS,frozenset({'Bom','Payload','Scripts','PackageInfo'}))
        with self.assertRaises(ValueError):strict.parse_cpio(cpio([('.',0o40755,b''),('link',0o120755,b'file')]))


if __name__=='__main__':unittest.main()
