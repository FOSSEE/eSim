"""Join owned projects, real KiCad export, conversion and typed simulation.

Both native launch capabilities default to absent. This controller is for the
next candidate, not an authorization to launch anything or alter build 6.
"""
from dataclasses import dataclass,asdict
import hashlib
import json
from pathlib import Path
import tempfile
import uuid
from .analyses import AnalysisSession,parse_result,build_deck
from ..project_candidate.runtime_paths import IsolationError


@dataclass(frozen=True)
class PreparedAnalysis:
    project: Path
    xml: Path
    deck: Path
    xml_sha256: str
    deck_sha256: str
    analysis: object
    vectors: tuple


@dataclass(frozen=True)
class SimulationRequest:
    prepared: PreparedAnalysis
    directory: Path
    output: Path
    timeout_seconds: int=20


class BasicCircuitWorkflow:
    def __init__(self,project,schematics,simulator=None,xml_transform=None):
        if schematics.project is not project:raise IsolationError('One project-state owner required')
        self.project=project;self.schematics=schematics;self.xml_transform=xml_transform
        self.analyses=AnalysisSession(project,xml_transform)
        self.simulator=simulator;self.last_job=None

    def prepare(self,analysis,xml_leaf='netlist.xml',deck_leaf='analysis.cir'):
        xml=self.schematics.export(xml_leaf)
        deck,vectors=self.analyses.prepare(xml_leaf,deck_leaf,analysis)
        return PreparedAnalysis(self.project.current,xml,deck,
            hashlib.sha256(self.project.store.read(xml)).hexdigest(),
            hashlib.sha256(self.project.store.read(deck)).hexdigest(),analysis,vectors)

    def run(self,prepared,result_leaf='analysis.raw'):
        p=self.project;p.check()
        if self.simulator is None:raise IsolationError('No separately authorized simulation capability')
        if type(prepared) is not PreparedAnalysis or p.current!=prepared.project or p.dirty:
            raise IsolationError('Prepared analysis no longer matches the active clean project')
        for path,sha in [(prepared.xml,prepared.xml_sha256),(prepared.deck,prepared.deck_sha256)]:
            allowed=p.store.project_file(p.current,path.name)
            if allowed!=path or hashlib.sha256(p.store.read(allowed)).hexdigest()!=sha:
                raise IsolationError('Source/deck changed; regenerate and review before simulation')
        # Do not trust even a fabricated PreparedAnalysis carrying self-consistent
        # hashes. Rebuild from validated XML/typed analysis and require exact bytes.
        tmp=p.store.target('tmp');tmp.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='review-analysis-',dir=tmp) as scratch:
            xml=p.store.read(prepared.xml)
            if self.xml_transform is not None:xml=self.xml_transform(xml)
            expected,vectors=build_deck(xml,scratch,prepared.analysis)
        if expected!=p.store.read(prepared.deck) or vectors!=prepared.vectors:
            raise IsolationError('Deck is not the reviewed conversion of this XML/analysis')
        destination=p.store.project_file(p.current,result_leaf)
        if destination.suffix!='.raw' or destination.exists():raise IsolationError('New managed RAW result required')
        job=p.store.target('outputs','analysis-'+uuid.uuid4().hex);job.mkdir(mode=0o700);self.last_job=job
        record={'status':'PREPARING','analysis_type':type(prepared.analysis).__name__,
                'analysis_parameters':asdict(prepared.analysis),'xml_sha256':prepared.xml_sha256,
                'deck_sha256':prepared.deck_sha256,'maximum_seconds':20}
        p.busy=True
        try:
            response=self.simulator(SimulationRequest(prepared,job,job/'result.raw'))
            if response.returncode!=0:raise IsolationError('Simulation failed; preserve diagnostics')
            result=p.store.check(job/'result.raw')
            if result.stat().st_size>8*1024*1024:raise IsolationError('Result exceeds size limit')
            raw=p.store.read(result);trace=parse_result(raw,prepared.analysis)
            names=tuple(n for n in trace.names if not n.endswith(' [scale]'))
            if record['analysis_type']!='OperatingPoint':names=names[1:]
            if names!=prepared.vectors:raise IsolationError('Saved result signals do not match converted circuit')
            # Native tools cannot silently replace the inputs while running.
            if hashlib.sha256(p.store.read(prepared.deck)).hexdigest()!=prepared.deck_sha256:
                raise IsolationError('Deck changed during simulation')
            if hashlib.sha256(p.store.read(prepared.xml)).hexdigest()!=prepared.xml_sha256:
                raise IsolationError('XML changed during simulation')
            p.store.write(destination,raw)
            record.update(status='PASS',os_exit_code=response.returncode,samples=len(trace.rows),
                          result_sha256=hashlib.sha256(raw).hexdigest())
            return trace
        except BaseException as exc:
            p.stop_with_draft();record.update(status='FAIL_STOPPED',error=repr(exc));raise
        finally:
            p.busy=False
            try:p.store.write(job/'workflow.json',json.dumps(record,sort_keys=True).encode())
            except BaseException:
                p.stop_with_draft()
                raise
