import unittest
from pathlib import Path
from generate import catalog, generate, proxy_ports
SOURCE = Path(__file__).resolve().parents[2] / 'src/backend/app/services.py'
ORIGIN = 'https://panel.example.ts.net'
class TestCatalog(unittest.TestCase):
    def setUp(self): self.services = catalog(SOURCE)
    def test_admin_categories_and_direct_private_routes(self):
        plan = generate(ORIGIN, self.services, 'admin')
        sections = plan['sections']
        self.assertEqual([x['title'] for x in sections], ['Streaming','Foto','Downloader','Utility','Security','Altro'])
        self.assertEqual([x['name'] for x in sections[4]['apps']], ['Vaultwarden','Pi-hole'])
        apps = [a for s in sections for a in s['apps']]
        self.assertEqual(len(apps), 20)
        self.assertEqual(len({a['href'] for a in apps}), 20)
        self.assertTrue(all(a['href'].startswith(ORIGIN+':') and '/pannello/' not in a['href'] and not a['pingUrl'] for a in apps))
        self.assertFalse(any('RomM' in a['name'] for a in apps))
        self.assertFalse(plan['migration_complete'])
        self.assertEqual({x['service'] for x in plan['unmapped_controls']}, {'immich-ml','manutenzione','telegram','tailscale'})
    def test_standard_denied(self):
        with self.assertRaises(ValueError): generate(ORIGIN,self.services,'standard')
    def test_reject_unsafe_origin_unknown_service_or_port(self):
        for addr in ['http://panel.example.ts.net', ORIGIN+'/path', 'https://operator:secret@panel.example.ts.net', ORIGIN+'?x=y', 'https://public.example.org',ORIGIN+':8443']:
            with self.assertRaises(ValueError): generate(addr,self.services,'admin')
        with self.assertRaises(ValueError): generate(ORIGIN,{**self.services,'unexpected':{}},'admin')
        with self.assertRaises(ValueError): generate(ORIGIN,self.services,'admin',proxy_ports()-{8443})
