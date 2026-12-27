"""Small explicit analysis fixtures/oracles for the next bounded runtime batch.

Only the base divider XML came from qualified KiCad output. RC/RLC derivatives
are synthetic, not claims of KiCad support. No native execution or authorization.
"""
from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import xml.etree.ElementTree as ET
from ..circuit_candidate.analyses import (OperatingPoint,DCSweep,Transient,
    RLCTransient,ACSweep,parse_result)
from ..circuit_candidate.ac import ComplexTrace
from ..project_candidate.runtime_paths import IsolationError


@dataclass(frozen=True)
class CircuitCase:
    name: str
    xml: bytes
    analysis: object
    origin: str


def divider_xml():
    p=Path(__file__).parent/'fixtures/qualified-divider/Divider.xml'
    data=p.read_bytes()
    if p.is_symlink() or hashlib.sha256(data).hexdigest()!='9b231367fdef293fccb78683891658f4f7b1697b0f536ec4dc3487497b4e5e22':
        raise IsolationError('Qualified primitive divider identity changed')
    return data


def _derivative(kind):
    root=ET.fromstring(divider_xml())
    if kind=='ratio':
        root.find("./components/comp[@ref='R1']/value").text='2k'
    else:
        comp=root.find("./components/comp[@ref='R2']");comp.set('ref','C1');comp.find('value').text='1u'
        for node in root.findall('./nets/net/node'):
            if node.get('ref')=='R2':node.set('ref','C1')
        if kind=='rlc':
            root.find("./components/comp[@ref='R1']/value").text='100'
            comp=ET.SubElement(root.find('components'),'comp',{'ref':'L1'})
            ET.SubElement(comp,'value').text='10m'
            out=root.find("./nets/net[@name='out']")
            r1=out.find("node[@ref='R1']");out.remove(r1)
            mid=ET.SubElement(root.find('nets'),'net',{'code':'4','name':'mid','class':'Default'})
            mid.append(r1);ET.SubElement(mid,'node',{'ref':'L1','pin':'1','pintype':'passive'})
            ET.SubElement(out,'node',{'ref':'L1','pin':'2','pintype':'passive'})
    return ET.tostring(root,encoding='utf-8')


def cases():
    return (
        CircuitCase('divider-op',divider_xml(),OperatingPoint(),'Qualified divider XML; OP execution pending'),
        CircuitCase('ratio-dc',_derivative('ratio'),DCSweep(stop='6'),'Synthetic 2k/1k derivative; native execution pending'),
        CircuitCase('rc-transient',_derivative('rc'),Transient(step='1u'),'Synthetic 1k/1u derivative; native execution pending'),
        CircuitCase('rc-ac',_derivative('rc'),ACSweep(),'Synthetic 1k/1u derivative; native execution pending'),
        CircuitCase('rlc-transient',_derivative('rlc'),RLCTransient(),'Synthetic 100 ohm/10mH/1uF derivative; native execution pending'),
        CircuitCase('rlc-ac',_derivative('rlc'),ACSweep(),'Synthetic 100 ohm/10mH/1uF derivative; native execution pending'),
    )


def expected_voltages(case,scale):
    if case.name=='divider-op':return {'v(in)':5.,'v(out)':2.5}
    if case.name=='ratio-dc':return {'v(in)':scale,'v(out)':scale/3}
    if case.name=='rc-transient':return {'v(in)':5.,'v(out)':5*(-math.expm1(-scale/.001))}
    if case.name=='rc-ac':return {'v(in)':1+0j,'v(out)':1/(1+2j*math.pi*scale*.001)}
    if case.name=='rlc-ac':
        w=2*math.pi*scale;den=1-w*w*1e-8+1j*w*1e-4
        return {'v(in)':1+0j,'v(out)':1/den,'v(mid)':(1-w*w*1e-8)/den}
    if case.name=='rlc-transient':
        alpha=5000.;wd=math.sqrt(1e8-alpha*alpha);decay=math.exp(-alpha*scale)
        out=5*(1-decay*(math.cos(wd*scale)+alpha/wd*math.sin(wd*scale)))
        derivative=5*decay*1e8/wd*math.sin(wd*scale)
        return {'v(in)':5.,'v(out)':out,'v(mid)':5-1e-4*derivative}
    raise IsolationError('Unknown reviewed circuit case')


def check_result(case,raw):
    known={c.name:c for c in cases()}
    if case.name not in known or case!=known[case.name]:
        raise IsolationError('Circuit case differs from its explicit reviewed definition')
    trace=parse_result(raw,case.analysis)
    names=tuple(n for n in trace.names if not n.endswith(' [scale]'))
    if type(case.analysis) is not OperatingPoint:names=names[1:]
    expected_names=set(expected_voltages(case,0))
    if set(names)!=expected_names or len(names)!=len(expected_names):
        raise IsolationError('Circuit result signals differ from the reviewed topology')
    maximum=0.
    for row in trace.rows:
        scale=row[0].real if type(trace) is ComplexTrace else row[0]
        expected=expected_voltages(case,scale)
        for name,wanted in expected.items():
            actual=row[trace.names.index(name)];maximum=max(maximum,abs(actual-wanted))
    # Analytic absolute voltage tolerance; native batch must report actual error.
    tolerance=.01 if type(case.analysis) in (Transient,RLCTransient) else 1e-6
    if maximum>tolerance:raise IsolationError('Circuit result disagrees with analytic voltage oracle')
    return trace,maximum,tolerance
