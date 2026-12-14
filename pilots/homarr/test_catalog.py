import unittest
from pathlib import Path
from generate import catalog, generate

SOURCE = Path(__file__).resolve().parents[2] / "src/backend/app/services.py"
ORIGIN = "https://panel.example.test"

class TestCatalog(unittest.TestCase):
    def setUp(self):
        self.services = catalog(SOURCE)

    def test_admin_categories_cover_every_service_once(self):
        plan = generate(ORIGIN, self.services, "admin")
        sections = plan["sections"]
        cards = [card for section in sections[1:] for card in section["apps"]]
        self.assertEqual(len(cards), len(self.services))
        self.assertEqual({c["href"].rsplit("/", 1)[-1] for c in cards}, set(self.services))
        self.assertEqual(sections[1]["title"], "Sicurezza e rete")
        self.assertTrue(cards[0]["href"].endswith("/vaultwarden"))
        self.assertTrue(all(c["href"].startswith(ORIGIN + "/pannello/#/services/") for c in cards))
        self.assertTrue(all(not c["pingUrl"] for c in cards))

    def test_standard_contains_no_service_details(self):
        plan = generate(ORIGIN, self.services, "standard")
        self.assertEqual(len(plan["sections"]), 1)
        self.assertEqual([app["href"] for app in plan["sections"][0]["apps"]],
                         [ORIGIN + "/pannello/"])

    def test_reject_unsafe_origin_or_unknown_service(self):
        for addr in ["http://panel.example.test", ORIGIN + "/path",
                     "https://operator:secret@panel.example.test", ORIGIN + "?x=y"]:
            with self.assertRaises(ValueError):
                generate(addr, self.services, "standard")
        with self.assertRaises(ValueError):
            generate(ORIGIN, {**self.services, "unexpected": {}}, "admin")
