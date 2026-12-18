#!/usr/bin/env python3
"""Import synthetic fixture data into a localhost-only, empty, private test board."""
import argparse
import json
import os
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path
from generate import generate, catalog
from board_payload import build_content

BASE='http://127.0.0.1:17575'
FIXTURE_ORIGIN='https://panel.example.ts.net'

def run(board_name, token):
    if not board_name.startswith('homeserver-pilot-'):
        raise ValueError('Solo board di prova')
    if not token:
        raise ValueError('Token di prova obbligatorio')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def request(path, method='GET', value=None, auth=True):
        h = {'Content-Type':'application/json'}
        if auth: h['ApiKey']=token
        body=None if value is None else json.dumps(value).encode()
        try:
            with opener.open(urllib.request.Request(BASE+path, data=body,headers=h,method=method),timeout=10) as response:
                raw=response.read()
                return response.status,json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            return error.code,None
    def ok(path,*args):
        status,data=request(path,*args)
        if status != 200: raise RuntimeError(f'{path}: HTTP {status}')
        return data
    query=urllib.parse.urlencode({'input':json.dumps({'json':{'name':board_name}})})
    board_path='/api/trpc/board.getBoardByName?'+query
    def board(): return ok(board_path)['result']['data']['json']
    b=board()
    if b['name']!=board_name or b['isPublic'] is not False or b['items']!=[]:
        raise ValueError('La board deve essere privata e vuota')
    root=Path(__file__).resolve().parents[2]
    plan=generate(FIXTURE_ORIGIN,catalog(root/'src/backend/app/services.py'),'admin')
    apps=[a for group in plan['sections'] for a in group['apps']]
    existing={a['href']:a for a in ok('/api/apps') if a.get('href')}
    ids={}
    for a in apps:
        if not a['href'].startswith(FIXTURE_ORIGIN+':'):
            raise ValueError('È consentito esclusivamente un indirizzo fittizio di test')
        other=existing.get(a['href'])
        if other and other['name']!=a['name']:
            raise ValueError('App fittizia in conflitto con dati già presenti')
        ids[a['href']]=other['id'] if other else ok('/api/apps','POST',a)['id']
    b=board()
    content=build_content(b,plan,ids)
    ok('/api/boards/'+b['id']+'/content','PUT',content)
    new=board()
    if new['isPublic'] is not False or len(new['items'])!=len(apps):
        raise RuntimeError('Board non verificata')
    for path in [board_path, '/api/apps/'+next(iter(ids.values()))]:
        if request(path,auth=False)[0] not in {401,403,404}:
            raise RuntimeError('Accesso anonimo non negato')
    return {'items':len(new['items']),'categories':[s['options']['title'] for s in new['sections'] if s['kind']=='container'],'anonymous':'denied'}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board', required=True)
    ass=parser.parse_args()
    print(json.dumps(run(ass.board,os.environ.get('HOMARR_PILOT_TOKEN','')),ensure_ascii=False))
