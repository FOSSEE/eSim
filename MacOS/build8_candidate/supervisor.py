"""External 300-second supervisor for one separately authorized source GUI run."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import re
from .bootstrap import load_json,verify_sources,digest,claim,SCOPE
from ..mentor_candidate.control import private_directory,write_new


def run(config_path,authorization_path):
    config_path=Path(config_path);authorization_path=Path(authorization_path)
    config,grant,_,control=claim(config_path,authorization_path,consume=False)
    write_new(control/'supervisor-consumed.json',{'maximum_seconds':300,'automatic_retry':False,
        'parent_pid':os.getpid(),'configuration_sha256':digest(config_path)})
    argv=[sys.executable,'-B','-s','-m','MacOS.build8_candidate.bootstrap',str(config_path),str(authorization_path)]
    env={k:v for k,v in os.environ.items() if not k.startswith(('PYTHON','QT_','QML_','ESIM','DYLD_'))}
    env.update(PYTHONPATH=config['code_root'],PYTHONNOUSERSITE='1',PYTHONDONTWRITEBYTECODE='1')
    crash_directory=Path.home()/'Library/Logs/DiagnosticReports'
    crash_before={p.name for p in crash_directory.iterdir()} if crash_directory.exists() else set()
    write_new(control/'crashes-before.json',sorted(crash_before))
    start=time.monotonic();timed=False
    with (control/'stdout.log').open('xb') as out,(control/'stderr.log').open('xb') as err:
        process=subprocess.Popen(argv,cwd=config['code_root'],env=env,stdin=subprocess.DEVNULL,
            stdout=out,stderr=err,start_new_session=True)
        try:code=process.wait(timeout=300)
        except subprocess.TimeoutExpired:
            timed=True;os.killpg(process.pid,signal.SIGTERM)
            try:code=process.wait(timeout=3)
            except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);code=process.wait(timeout=3)
    record={'os_exit_code':code,'seconds':round(time.monotonic()-start,3),'backstop':timed,
            'data':config['data'],'configuration_sha256':digest(config_path),'status':'FAIL'}
    record['new_matching_crashes']=[p.name for p in crash_directory.iterdir()
        if p.name not in crash_before and any(n in p.name.lower() for n in ('python','esim','kicad','ngspice','eeschema'))] if crash_directory.exists() else []
    write_new(control/'process-result.json',record)
    if code==0 and not timed and not record['new_matching_crashes']:
        try:
            scenario=load_json(control/'scenario.json');qt=load_json(control/'qt-exit.json');cleanup=load_json(control/'qt-cleanup.json')
            verify_sources(config)
            critical=[m for m in cleanup.get('messages',[]) if m.get('kind') in ('QtFatalMsg','QtCriticalMsg')]
            stderr=(control/'stderr.log').read_text(errors='replace')
            app_error=Path(config['data'])/'home/.esim/error.log'
            errors=app_error.read_text(errors='replace') if app_error.exists() else ''
            consumed=load_json(control/'consumed.json')
            source_claimed=consumed.get('scope')==SCOPE and consumed.get('nonce')==grant['nonce']
            roles={role:(control/(role+'-consumed.json')).exists() for role in ('xml-export','divider-simulation')}
            roles_match=all(roles.values()) if grant['mode']=='first' else not any(roles.values())
            record.update(qt_critical_messages=critical,stderr=stderr,application_error_log=errors,
                          source_claimed=source_claimed,native_roles=roles)
            if (scenario['status']=='PASS' and scenario['checks'] and all(scenario['checks'].values())
                    and not scenario['errors'] and qt['event_loop_exit_code']==0 and cleanup['handler_unregistered']
                    and not critical and not errors.strip() and source_claimed and roles_match
                    and not re.search(r'Traceback|Segmentation|SIGTRAP|\bException\b',stderr,re.I)):
                record.update(status='PASS',checks=len(scenario['checks']))
        except Exception as error:record['verification_error']=str(error)
    write_new(control/'qualification.json',record)
    return 0 if record['status']=='PASS' else 1


if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('Refused: exact configuration and fresh GUI grant required')
    raise SystemExit(run(sys.argv[1],sys.argv[2]))
