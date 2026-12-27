"""Synthetic observed-format XML; never substituted for real export evidence."""
import hashlib
import tempfile
import unittest
import xml.etree.ElementTree as ET
from MacOS.build8_candidate.kicad_xml import review_divider_export, prepare_reviewed_divider
from MacOS.project_candidate.runtime_paths import IsolationError
from MacOS.simulation_candidate.basic import validated_xml
from MacOS.tests.test_basic_circuit import DIVIDER_XML


def synthetic_export():
    seed=ET.fromstring(DIVIDER_XML)
    root=ET.Element('export',version='E');design=ET.SubElement(root,'design')
    ET.SubElement(design,'tool').text='Eeschema 10.0.8'
    components=seed.find('components');root.append(components)
    for comp in components:
        source=comp.get('ref')=='V1';part='DC' if source else 'R-RESCUE-RC'
        fields=ET.SubElement(comp,'fields')
        for name in ('Footprint','Datasheet','Description'):ET.SubElement(fields,'field',name=name)
        ET.SubElement(comp,'libsource',lib='Build8',part=part,description='')
        ET.SubElement(comp,'property',name='Sheetname',value='Root')
        ET.SubElement(comp,'property',name='Sheetfile',value='Divider.kicad_sch')
        ET.SubElement(comp,'sheetpath',names='/',tstamps='/');ET.SubElement(comp,'tstamps').text='synthetic'
        pins=ET.SubElement(ET.SubElement(ET.SubElement(comp,'units'),'unit',name='A'),'pins')
        for n in ('1','2'):ET.SubElement(pins,'pin',num=n)
    parts=ET.SubElement(root,'libparts')
    for name,ref in [('DC','V'),('R-RESCUE-RC','R')]:
        part=ET.SubElement(parts,'libpart',lib='Build8',part=name);fields=ET.SubElement(part,'fields')
        for key,value in [('Reference',ref),('Value',name),('Footprint',''),('Datasheet',''),('Description','')]:
            ET.SubElement(fields,'field',name=key).text=value
        pins=ET.SubElement(part,'pins')
        for n in ('1','2'):ET.SubElement(pins,'pin',num=n,name=('+' if n=='1' else '-') if ref=='V' else '',type='power_in' if ref=='V' else 'passive')
    ET.SubElement(root,'libraries');nets=seed.find('nets');root.append(nets)
    for net in nets:
        net.set('class','Default')
        for node in net:
            node.set('pintype','power_in' if node.get('ref')=='V1' else 'passive')
            if node.get('ref')=='V1':node.set('pinfunction','+_1' if node.get('pin')=='1' else '-_2')
    return ET.tostring(root)


class KiCadMetadataTests(unittest.TestCase):
    def test_reviewed_empty_metadata_converts_with_original_identity(self):
        raw=synthetic_export()
        with tempfile.TemporaryDirectory() as scratch:reviewed,prepared=prepare_reviewed_divider(raw,scratch)
        self.assertEqual(reviewed.original_sha256,hashlib.sha256(raw).hexdigest())
        self.assertEqual(len(reviewed.reviewed_empty_fields),9)
        self.assertIn(b'v1 in 0 5\n',prepared.deck)
        self.assertIn(b'r2 out 0 1k\n',prepared.deck)
        self.assertEqual(raw,synthetic_export())

    def test_original_validator_still_refuses_all_fields(self):
        with self.assertRaises(IsolationError):validated_xml(synthetic_export())

    def test_sim_fields_nonempty_descriptions_and_duplicates_rejected(self):
        raw=synthetic_export()
        for altered in [raw.replace(b'name="Footprint"',b'name="Sim.Device"',1),
                        raw.replace(b'<field name="Footprint" />',b'<field name="Footprint">model</field>',1),
                        raw.replace(b'name="Footprint"',b'name="Description"',1)]:
            with self.assertRaises(IsolationError):review_divider_export(altered)

    def test_simulation_exclusions_extra_properties_and_unit_remapping_refused(self):
        raw=synthetic_export()
        for altered in [raw.replace(b'</comp>',b'<property name="exclude_from_sim" value="true"/></comp>',1),
                        raw.replace(b'<pin num="2" />',b'<pin num="3" />',1),
                        raw.replace(b'lib="Build8"',b'lib="Unknown"',1),
                        raw.replace(b'type="passive"',b'type="output"',1)]:
            with self.assertRaises(IsolationError):review_divider_export(altered)

    def test_wrong_exporter_external_libraries_and_entities_refused(self):
        raw=synthetic_export()
        for altered in [raw.replace(b'10.0.8',b'9.0.0'),
                        raw.replace(b'<libraries />',b'<libraries><library/></libraries>'),
                        b'<!DOCTYPE export>'+raw,raw.replace(b'</export>',b'<unreviewed/></export>')]:
            with self.assertRaises(IsolationError):review_divider_export(altered)

    def test_disconnected_r2_and_unsafe_net_names_are_not_filtered_or_repaired(self):
        raw=synthetic_export()
        for altered in [raw.replace(b'ref="R2" pin="1"',b'ref="R2" pin="2"'),
                        raw.replace(b'name="out"',b'name="unconnected-(R2-Pad1)"')]:
            with self.assertRaises(IsolationError):review_divider_export(altered)

    def test_polarity_still_rejected_after_metadata_review(self):
        root=ET.fromstring(synthetic_export())
        for node in root.findall('./nets/net/node'):
            if node.get('ref')=='V1':
                pin='2' if node.get('pin')=='1' else '1';node.set('pin',pin)
                node.set('pinfunction','+_1' if pin=='1' else '-_2')
        raw=ET.tostring(root)
        with tempfile.TemporaryDirectory() as scratch,self.assertRaises(IsolationError):
            prepare_reviewed_divider(raw,scratch)


if __name__=='__main__':unittest.main()
