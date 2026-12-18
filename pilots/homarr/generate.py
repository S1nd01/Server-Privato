#!/usr/bin/env python3
"""Private admin-only Homarr catalogue, no legacy panel links or credentials."""
import argparse
import ast
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
GROUPS = {
    'Streaming': ['jellyfin', 'plex', 'seerr', 'maintainerr'],
    'Foto': ['immich', 'immich-ml'],
    'Downloader': ['download'],
    'Utility': ['scambio', 'syncthing', 'compressione', 'convertx'],
    'Security': ['vaultwarden', 'pihole'],
    'Altro': ['uptime-kuma', 'beszel', 'ntfy', 'telegram', 'portainer', 'manutenzione', 'tailscale'],
}
DOWNLOAD = {8080: 'qBittorrent', 7878: 'Radarr', 8989: 'Sonarr', 9696: 'Prowlarr', 6767: 'Bazarr'}

def catalog(path):
    tree = ast.parse(path.read_text(encoding='utf-8'))
    assign = next(n for n in tree.body if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == 'SERVICES' for t in n.targets))
    return ast.literal_eval(assign.value)

def proxy_ports(path=ROOT / 'tailscale/serve.json'):
    cfg = json.loads(path.read_text())
    return {int(k.rsplit(':', 1)[1]) for k in cfg['Web'] if k.startswith('${TS_CERT_DOMAIN}:')}

def generate(origin, services, audience, allowed_ports=None):
    parsed = urlsplit(origin)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.path not in ('', '/') or parsed.query or parsed.fragment or parsed.port is not None
            or not re.fullmatch(r'[a-zA-Z0-9.-]+\.ts\.net', parsed.netloc)):
        raise ValueError('Usare solo origine HTTPS privata Tailscale, senza porta o credenziali')
    if audience != 'admin':
        raise ValueError('Il catalogo diretto resta solo admin finché le autorizzazioni per servizio non sono state migrate e provate')
    ports = proxy_ports() if allowed_ports is None else allowed_ports
    ids = [sid for group in GROUPS.values() for sid in group]
    if len(ids) != len(set(ids)) or set(ids) != set(services):
        raise ValueError(f'Catalogo divergente: mancanti={set(services)-set(ids)}; obsoleti={set(ids)-set(services)}')
    def app(name, port, description, path=''):
        if port not in ports or port == 443 or port == 8085:
            raise ValueError(f'Porta non presente nel proxy privato o non consentita: {port}')
        if path and (not path.startswith('/') or path.startswith('//')):
            raise ValueError('Percorso non valido')
        return {'name': name, 'description': description or '', 'iconUrl': '/favicon.ico',
                'href': f'https://{parsed.hostname}:{port}{path or "/"}', 'pingUrl': ''}
    sections, requirements = [], []
    for group, members in GROUPS.items():
        apps = []
        for sid in members:
            meta = services[sid]
            if sid == 'download':
                apps.extend(app(name, port, 'Download e automazione media') for port,name in DOWNLOAD.items())
            elif meta.get('url_port'):
                apps.append(app(meta['name'], meta['url_port'], meta.get('description'), meta.get('path','')))
            else:
                requirements.append({'service': sid, 'section': group, 'reason': 'Nessuna interfaccia web diretta; richiede widget o controllo autorizzato'})
        sections.append({'title': group, 'apps': apps})
    return {'audience': 'admin', 'sections': sections, 'unmapped_controls': requirements,
            'pending_widgets': ['Uptime Kuma', 'Beszel', 'Jellyfin', 'Immich', 'Download Client', 'Pi-hole'],
            'migration_complete': False}

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--panel-origin', required=True)
    p.add_argument('--audience', choices=['admin','standard'], default='admin')
    a = p.parse_args()
    print(json.dumps(generate(a.panel_origin, catalog(ROOT/'src/backend/app/services.py'), a.audience), ensure_ascii=False, indent=2))
