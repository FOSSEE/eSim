"""Reviewed KiCad 10.0.8 divider metadata boundary, not a general XML sanitizer.

Only empty mandatory Footprint/Datasheet/Description fields and the exact
observed diagnostic metadata are accepted. Electrical data are preserved and
passed through the existing strict validator. Original XML is never overwritten.
"""
from dataclasses import dataclass
import hashlib
import xml.etree.ElementTree as ET
from ..simulation_candidate.basic import MAX_XML, validated_xml
from ..project_candidate.runtime_paths import IsolationError
from .divider import prepare_divider


@dataclass(frozen=True)
class ReviewedExport:
    original_sha256: str
    primitive_sha256: str
    primitive_xml: bytes
    reviewed_empty_fields: tuple


def require(condition, message):
    if not condition: raise IsolationError(message)


def review_divider_export(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_XML, 'Bounded KiCad XML required')
    try:
        text = raw.decode('utf-8')
        require('\x00' not in text and '<!DOCTYPE' not in text.upper()
                and '<!ENTITY' not in text.upper(), 'DTD/entities/unsafe encoding refused')
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError) as exc:
        raise IsolationError('Malformed KiCad XML') from exc
    require(root.tag == 'export' and root.attrib == {'version':'E'}, 'Expected KiCad export E')
    require([x.tag for x in root] == ['design','components','libparts','libraries','nets'],
            'Unreviewed top-level export structure')
    require(root.findtext('./design/tool') == 'Eeschema 10.0.8', 'Unreviewed exporter version')
    require(all(not root.find(name).attrib for name in ('components','libparts','libraries','nets')),
            'Unexpected container attributes')
    require(not len(root.find('libraries')), 'External symbol libraries require separate review')
    # KiCad serializes Sheetfile relative to the export job, not the XML's
    # eventual managed-project destination. These are exact observed diagnostic
    # strings for our fixed Divider job layout. They are NEVER resolved/opened,
    # used for source selection or interpreted as path authorization. The
    # source schematic is separately exact-hash bound before/after export.
    reviewed_sheetfiles = frozenset(('Divider.kicad_sch',
                                    '../../projects/Divider/Divider.kicad_sch'))
    sheetfiles_seen = set()
    required_fields = {'Footprint', 'Datasheet', 'Description'}
    parts = {'R1':'R-RESCUE-RC','R2':'R-RESCUE-RC','V1':'DC'}
    expected_libparts = {
        'DC': ([('Reference','V'),('Value','DC'),('Footprint',''),('Datasheet',''),('Description','')],
               [{'num':'1','name':'+','type':'power_in'},{'num':'2','name':'-','type':'power_in'}]),
        'R-RESCUE-RC': ([('Reference','R'),('Value','R-RESCUE-RC'),('Footprint',''),('Datasheet',''),('Description','')],
               [{'num':'1','name':'','type':'passive'},{'num':'2','name':'','type':'passive'}])}
    seen=set()
    for part in root.find('libparts'):
        name=part.get('part')
        require(part.tag=='libpart' and part.attrib=={'lib':'Build8','part':name}
                and name in expected_libparts and name not in seen, 'Unreviewed/duplicate library part')
        seen.add(name); expected_fields,expected_pins=expected_libparts[name]
        require([x.tag for x in part]==['fields','pins'], 'Unreviewed symbol library metadata')
        require(not part.find('fields').attrib and not part.find('pins').attrib,
                'Unexpected library field/pin attributes')
        require([(f.get('name'),f.text or '') for f in part.find('fields')]==expected_fields
                and all(f.tag=='field' and f.attrib=={'name':f.get('name')} and len(f)==0
                        for f in part.find('fields')), 'Unreviewed library fields/model')
        require([p.attrib for p in part.find('pins')]==expected_pins
                and all(p.tag=='pin' and len(p)==0 for p in part.find('pins')), 'Unreviewed library pin mapping')
    require(seen==set(expected_libparts), 'Missing embedded symbol library evidence')
    primitive = ET.Element('export', {'version':'E'})
    components = ET.SubElement(primitive,'components'); reviewed = []
    require(len(root.find('components')) == 3, 'Expected three divider components')
    for comp in root.find('components'):
        ref = comp.get('ref')
        require(comp.tag == 'comp' and comp.attrib == {'ref':ref} and ref in parts,
                'Unreviewed component or flags')
        require([x.tag for x in comp] == ['value','fields','libsource','property','property',
                                        'sheetpath','tstamps','units'], 'Unreviewed component metadata')
        value = comp.find('value')
        require(not value.attrib and not len(value), 'Ambiguous device value')
        fields = comp.find('fields'); names = []
        require(not fields.attrib, 'Unexpected fields flags')
        for field in fields:
            name=field.get('name'); names.append(name)
            require(field.tag=='field' and field.attrib=={'name':name}
                    and name in required_fields and field.text in (None,'') and not len(field),
                    'Only exact empty mandatory descriptive fields are supported')
        require(len(names)==3 and set(names)==required_fields, 'Missing/duplicate metadata fields')
        require(comp.find('libsource').attrib == {'lib':'Build8','part':parts[ref],'description':''},
                'Unreviewed symbol identity')
        require(all(not len(comp.find(tag)) for tag in ('libsource','sheetpath','tstamps'))
                and all(not len(p) for p in comp.findall('property')), 'Unexpected nested metadata')
        properties = [p.attrib for p in comp.findall('property')]
        sheetfile = properties[1].get('value') if len(properties) == 2 else None
        require(sheetfile in reviewed_sheetfiles and properties == [
            {'name':'Sheetname','value':'Root'}, {'name':'Sheetfile','value':sheetfile}],
            'Unreviewed property, including simulation exclusions or models')
        sheetfiles_seen.add(sheetfile)
        require(comp.find('sheetpath').attrib=={'names':'/','tstamps':'/'}, 'Unexpected hierarchy')
        units=comp.find('units')
        require(not units.attrib and len(units)==1 and units[0].tag=='unit' and units[0].attrib=={'name':'A'}
                and len(units[0])==1 and units[0][0].tag=='pins'
                and not units[0][0].attrib
                and [p.attrib for p in units[0][0]]==[{'num':'1'},{'num':'2'}]
                and all(p.tag=='pin' and len(p)==0 for p in units[0][0]),
                'Unreviewed pin remapping or multi-unit device')
        item=ET.SubElement(components,'comp',{'ref':ref})
        ET.SubElement(item,'value').text=value.text
        reviewed.extend((ref,name) for name in sorted(names))
    require(len(sheetfiles_seen) == 1, 'Inconsistent diagnostic sheetfile metadata')
    # Do not filter nets, rename nodes or remove disconnected terminals. Existing
    # validation must see and reject the actual electrical graph unchanged.
    for net in root.find('nets'):
        require(net.tag=='net' and set(net.attrib)=={'code','name','class'}
                and net.get('class')=='Default', 'Unreviewed net metadata')
        for node in net:
            ref,pin=node.get('ref'),node.get('pin')
            expected={'ref':ref,'pin':pin,'pintype':'passive'}
            if ref=='V1': expected.update(pintype='power_in',pinfunction={ '1':'+_1','2':'-_2'}.get(pin))
            require(node.tag=='node' and node.attrib==expected and len(node)==0,
                    'Unreviewed terminal identity/type/metadata')
    primitive.append(root.find('nets'))
    data=ET.tostring(primitive,encoding='utf-8')
    validated_xml(data)
    return ReviewedExport(hashlib.sha256(raw).hexdigest(),hashlib.sha256(data).hexdigest(),
                          data,tuple(reviewed))


def prepare_reviewed_divider(raw, scratch):
    reviewed=review_divider_export(raw)
    return reviewed, prepare_divider(reviewed.primitive_xml,scratch)
