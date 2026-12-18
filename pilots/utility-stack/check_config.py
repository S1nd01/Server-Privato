#!/usr/bin/env python3
"""Fail closed if the five-service test becomes reachable from production."""
import json, os, subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent
SERVICES={'it-tools','excalidraw','vikunja','changedetection','n8n'}

def check():
    env={**os.environ,'IT_TOOLS_IMAGE':'example/it-tools:fixture','EXCALIDRAW_IMAGE':'example/excalidraw:fixture','VIKUNJA_IMAGE':'example/vikunja:fixture','CHANGEDETECTION_IMAGE':'example/changedetection:fixture','N8N_IMAGE':'example/n8n:fixture','PILOT_VIKUNJA_JWT':'fixture-only','PILOT_N8N_KEY_FILE':'/tmp/fixture'}
    d=json.loads(subprocess.check_output(['docker','compose','-f',str(HERE/'compose.yaml'),'config','--format','json'],env=env,text=True))
    assert d['name']=='homeserver-utility-pilot'
    assert set(d['services'])==SERVICES
    assert set(d['networks'])==SERVICES
    for name in SERVICES:
        s=d['services'][name]
        assert set(s['networks'])=={name} and d['networks'][name]['internal'] is True
        assert not s.get('ports') and not s.get('privileged') and not s.get('network_mode')
        assert s['mem_limit'] and s['cpus'] and s['pids_limit'] and s.get('restart')=='no'
        assert 'no-new-privileges:true' in s['security_opt']
        for mount in s.get('volumes',[]):
            assert mount['type']=='volume' and '/docker.sock' not in mount['target']
    assert d['services']['n8n']['environment']['N8N_PUBLIC_API_DISABLED']=='true'
    assert d['services']['vikunja']['environment']['VIKUNJA_SERVICE_ENABLEREGISTRATION']=='false'
    print('OK: 5 isolated services, no published ports, resource and access checks')
if __name__=='__main__': check()
