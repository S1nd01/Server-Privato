import unittest
from board_payload import build_content

class TestNativeBoard(unittest.TestCase):
    def setUp(self):
        self.board = {"isPublic": False, "name": "homeserver-pilot-test", "items": [],
                      "sections": [{"id":"canvas", "kind":"empty", "xOffset":0, "yOffset":0}],
                      "layouts": [{"id":"mobile", "columnCount":2,"breakpoint":0},
                                  {"id":"base", "columnCount":8,"breakpoint":700}]}
        self.plan = {"sections": [{"title":"Sicurezza","apps":[{"href":"a"},{"href":"b"},{"href":"c"}]},
                                  {"title":"Media","apps":[{"href":"d"}]}]}
        self.app_ids = dict(zip("abcd", ("app-1","app-2","app-3","app-4")))

    def test_native_groups_fit_real_layouts(self):
        result = build_content(self.board, self.plan, self.app_ids)
        root, security, media = result["sections"]
        self.assertEqual(root["id"], "canvas")
        self.assertEqual(security["options"]["title"], "Sicurezza")
        self.assertEqual(security["layouts"][0]["height"], 2)
        self.assertEqual(media["layouts"][0]["yOffset"], 2)
        self.assertEqual(result["items"][2]["layouts"][0]["yOffset"], 1)
        self.assertEqual(result["items"][2]["options"]["appId"], "app-3")
        self.assertTrue(all(not item["integrationIds"] for item in result["items"]))

    def test_reject_public_nonempty_or_nonpilot(self):
        for state in ({"isPublic":True}, {"items":[{}]}, {"name":"live"}):
            with self.assertRaises(ValueError):
                build_content({**self.board, **state}, self.plan, self.app_ids)
