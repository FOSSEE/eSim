"""One-use GUI export/divider ports for a separately claimed Build 8 session.

Not a general tool launcher. No editor capability and no default authorization.
The enclosing profile denies every other subprocess/network audit event.
"""
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import threading
import traceback
import time
from types import SimpleNamespace
from ..circuit_candidate.kicad import Executable,Request
from ..circuit_candidate.workflow import SimulationRequest
from ..circuit_candidate.analyses import DCSweep,build_deck
from ..project_candidate.runtime_paths import IsolationError
from .integration import FIXTURE_SHA256
from .kicad_xml import prepare_reviewed_divider
from .divider import verify_divider_result


class GuiNativePorts:
    def __init__(self,store,tools,ngspice,control,*,claimed=False):
        if claimed is not True:raise IsolationError('Claimed Build8 GUI authorization required')
        self.store=store;self.tools=tools;self.ngspice=ngspice;self.control=Path(control)
        self.used=set();self.armed=None

    def admit(self,event,args):
        if event!='subprocess.Popen' or self.armed is None:return False
        thread,argv,cwd,env=self.armed
        executable,command,actual_cwd,actual_env=args
        if (thread!=threading.get_ident() or executable!=argv[0] or list(command)!=argv
                or str(actual_cwd)!=str(cwd) or actual_env!=env):return False
        self.armed=None;return True

    def _launch(self,role,binary,argv,cwd,env,limit):
        allowed={'xml-export':(self.tools.cli,60),'divider-simulation':(self.ngspice,20)}
        if role not in allowed or binary is not allowed[role][0] or limit!=allowed[role][1]:
            raise IsolationError('Unknown native role/budget/binary')
        if role in self.used or self.armed is not None:raise IsolationError('One-use native role consumed')
        cwd=self.store.check(cwd)
        if not cwd.is_relative_to(self.store.target('outputs')):raise IsolationError('Native cwd outside outputs')
        binary.check()
        # Consume before Popen, including failures; never recreate the role.
        fd=os.open(self.control/(role+'-consumed.json'),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as f:json.dump({'argv':argv,'cwd':str(cwd),'maximum_seconds':limit},f)
        self.used.add(role);self.armed=(threading.get_ident(),list(argv),cwd,dict(env));start=time.monotonic()
        record={'role':role,'maximum_seconds':limit,'automatic_retry':False}
        try:
            # Popen(DEVNULL) internally opens /dev/null O_RDWR, which violates
            # the state-only write guard before its audited spawn. Supply an
            # already-open READ-ONLY EOF stream; no policy exception is needed.
            record['phase']='prepare_stdio'
            with open(os.devnull,'rb') as empty_input,(cwd/'native-stdout.log').open('xb') as out,(cwd/'native-stderr.log').open('xb') as err:
                record['phase']='spawn'
                process=subprocess.Popen(argv,cwd=str(cwd),env=env,stdin=empty_input,
                    stdout=out,stderr=err,start_new_session=False)
                # In the actual profile the audit hook consumes the arm here.
                self.armed=None;record['pid']=process.pid;record['phase']='wait'
                try:code=process.wait(timeout=limit)
                except subprocess.TimeoutExpired:
                    # Share the outer GUI process group so its 300-second
                    # supervisor also covers an active CLI child. Per-tool
                    # timeout terminates only this child, never the GUI group.
                    process.terminate()
                    try:process.wait(timeout=3)
                    except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
                    raise IsolationError('Native backstop reached; no retry')
            binary.check();record['os_exit_code']=code
            if code!=0:raise IsolationError('Native child failed; stop and preserve diagnostics')
            return SimpleNamespace(returncode=code)
        except BaseException as error:
            record['error']=repr(error);record['traceback']=traceback.format_exc()
            raise
        finally:
            self.armed=None;record['seconds']=round(time.monotonic()-start,3)
            self.store.write(cwd/'native-execution.json',json.dumps(record,sort_keys=True).encode())

    def export(self,request):
        if type(request) is not Request or request.role!='xml-export' or request.timeout_seconds!=60:
            raise IsolationError('Only the approved XML export role is available')
        output=self.store.check(request.expected_output);source=self.store.check(Path(request.argv[-1]))
        expected=(str(self.tools.cli.path),'sch','export','netlist','--format','kicadxml','-o',str(output),str(source))
        if (request.argv!=expected or output.exists() or output.parent!=request.cwd
                or source.name!='Divider.kicad_sch'
                or hashlib.sha256(self.store.read(source)).hexdigest()!=FIXTURE_SHA256
                or request.executable_sha256!=self.tools.cli.sha256):
            raise IsolationError('Export differs from reviewed schematic/command')
        return self._launch('xml-export',self.tools.cli,list(expected),request.cwd,request.environment(),60)

    def simulate(self,request):
        if type(request) is not SimulationRequest or request.timeout_seconds!=20:
            raise IsolationError('Only approved bounded simulation requests are available')
        prepared=request.prepared
        if prepared.analysis!=DCSweep() or type(prepared.analysis) is not DCSweep:
            raise IsolationError('GUI grant permits only the qualified divider DC sweep')
        job=self.store.check(request.directory);output=self.store.check(request.output)
        if output!=job/'result.raw' or output.exists():raise IsolationError('Fresh fixed RAW output required')
        scratch=job/'conversion';scratch.mkdir(mode=0o700)
        reviewed,_=prepare_reviewed_divider(self.store.read(prepared.xml),scratch)
        # Recreate using the same typed analysis path used by the GUI controller.
        deck,vectors=build_deck(reviewed.primitive_xml,scratch,DCSweep())
        if (deck!=self.store.read(prepared.deck) or vectors!=prepared.vectors
                or hashlib.sha256(deck).hexdigest()!=prepared.deck_sha256):
            raise IsolationError('GUI deck is not the exact reviewed divider conversion')
        self.store.write(job/'divider.cir',deck)
        for leaf in ('home','tmp','init'):(job/leaf).mkdir(mode=0o700)
        self.store.write(job/'init/spinit',b'')
        env={'PATH':'/usr/bin:/bin','HOME':str(job/'home'),'CFFIXED_USER_HOME':str(job/'home'),
             'TMPDIR':str(job/'tmp'),'LANG':'C','LC_ALL':'C','SPICE_SCRIPTS':str(job/'init'),
             'SPICE_LIB_DIR':str(job/'init'),'NGSPICE_INPUT_DIR':str(job)}
        result=self._launch('divider-simulation',self.ngspice,[str(self.ngspice.path),'-n','-b','divider.cir'],job,env,20)
        if output.stat().st_size>8*1024*1024:raise IsolationError('Oversized RAW output')
        verify_divider_result(self.store.read(output))
        return result
