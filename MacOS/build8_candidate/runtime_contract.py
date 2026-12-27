"""Fail closed before Qt import if the fixed Build7 runtime is not selected.

Pure file/metadata validation only: no QApplication, Qt import, native execution,
package installation or mutation. Contract bytes belong in the source manifest.
"""
import hashlib
import json
import os
from pathlib import Path
import sys


class RuntimeMismatch(RuntimeError):pass


def _sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def _native(path):
    with path.open('rb') as stream:magic=stream.read(4)
    return magic in {b'\xcf\xfa\xed\xfe',b'\xfe\xed\xfa\xcf',b'\xca\xfe\xba\xbe',b'\xbe\xba\xfe\xca',b'\xca\xfe\xba\xbf'}


def verify_runtime(prefix,contract_path,*,actual_prefix=None,python_version=None,machine=None):
    contract_path=Path(contract_path)
    if contract_path.is_symlink():raise RuntimeMismatch('Symlinked runtime contract')
    contract=json.loads(contract_path.read_text())
    prefix=Path(prefix)
    actual=Path(sys.prefix if actual_prefix is None else actual_prefix)
    version=list(sys.version_info[:3] if python_version is None else python_version)
    architecture=os.uname().machine if machine is None else machine
    if (set(contract)!={'schema','prefix','python','architecture','packages','files','native_files'}
            or contract['schema']!=1 or not prefix.is_absolute() or '..' in prefix.parts
            or prefix!=actual or str(prefix)!=contract['prefix']
            or version!=contract['python'] or architecture!=contract['architecture']):
        raise RuntimeMismatch('Wrong interpreter/prefix: the October 6.11.0 environment is not Build8')
    site=prefix/'lib/python3.11/site-packages'
    if any(p.is_symlink() for p in (prefix,site,*site.parents)):
        raise RuntimeMismatch('Unexpected symlinked site-packages')
    for name,pinned in contract['packages'].items():
        matches=[]
        for p in site.glob('*.dist-info/METADATA'):
            fields={}
            for line in p.read_text().splitlines():
                if not line:break
                if ': ' in line:
                    k,v=line.split(': ',1)
                    if k in ('Name','Version'):fields[k]=v
            if fields.get('Name','').lower().replace('_','-')==name.lower().replace('_','-'):
                matches.append(fields.get('Version'))
        if matches!=[pinned]:raise RuntimeMismatch('Wrong/ambiguous package identity: '+name)
    for relative,sha in contract['files'].items():
        p=site/relative
        if (Path(relative).is_absolute() or '..' in Path(relative).parts or p.is_symlink()
                or not p.is_file() or not p.resolve().is_relative_to(site.resolve()) or _sha(p)!=sha):
            raise RuntimeMismatch('Runtime/framework/plugin bytes changed: '+relative)
    native=[]
    for p in (site/'PyQt6').rglob('*'):
        if p.is_symlink():raise RuntimeMismatch('Unexpected plugin/framework link')
        if p.is_file() and p.suffix!='.pyc' and _native(p):native.append(p.relative_to(site).as_posix())
    if sorted(native)!=contract['native_files']:
        raise RuntimeMismatch('Mixed or unreviewed native plugin/framework set')
    return {'status':'PASS_STATIC_RUNTIME_CONTRACT','prefix':str(prefix),
        'packages':contract['packages'],'files_verified':len(contract['files']),
        'native_files_verified':len(native),'Qt_imported':False}


def verify_loaded_runtime(prefix,core,sip,distribution_version):
    """Check distinct product identities; SIP_VERSION_STR names the generator.

    The PyQt6-sip distribution version13.13.0 and build-tool version6.17.0
    are different namespaces. Native file identity is checked before imports.
    """
    prefix=Path(prefix)
    if (core.qVersion()!='6.11.2' or core.PYQT_VERSION_STR!='6.11.0'
            or distribution_version!='13.13.0'):
        raise RuntimeMismatch('Qualified PyQt/Qt/PyQt6-sip distribution required')
    for module in (core,sip):
        if not Path(module.__file__).resolve().is_relative_to(prefix.resolve()):
            raise RuntimeMismatch('Loaded Qt/SIP module outside verified runtime')
    return {'qt_runtime':core.qVersion(),'pyqt_binding':core.PYQT_VERSION_STR,
            'PyQt6_sip_distribution':distribution_version,
            'sip_build_tool_version':sip.SIP_VERSION_STR,
            'native_modules_inside_verified_prefix':True}
