import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock

spec = importlib.util.spec_from_file_location("jd_report", Path(__file__).resolve().parents[1] / "jd-report.py")
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)


class ReportTests(unittest.TestCase):
    def test_read_only_projection_and_limit(self):
        device = Mock()
        item = {"name": "/private/demo.part01.rar", "host": "example.org",
                "availability": "ONLINE", "bytesTotal": 20, "url": "private-url",
                "downloadPassword": "private-value", "comment": "private-comment"}
        device.linkgrabber.query_links.return_value = [item] * 51
        device.downloads.query_links.return_value = [{"name": "demo.zip", "running": True,
                                                     "bytesLoaded": 10, "bytesTotal": 20, "speed": 5}]
        out = report.collect(device)
        self.assertEqual(len(out["linkgrabber"]), 50)
        self.assertTrue(out["linkgrabber_truncated"])
        self.assertEqual(out["linkgrabber"][0], {"name": "demo.part01.rar", "host": "example.org",
                                                "availability": "ONLINE", "total": 20})
        self.assertEqual(out["downloads"][0]["state"], "running")
        self.assertEqual(out["downloads"][0]["loaded"], 10)
        self.assertNotIn("private", str(out))
        for call in (device.linkgrabber.query_links, device.downloads.query_links):
            call.assert_called_once()
            self.assertFalse(call.call_args.args[0][0]["url"])
            self.assertFalse(call.call_args.args[0][0]["password"])

    def test_unknown_and_malformed(self):
        self.assertIsNone(report.number(-1))
        self.assertIsNone(report.number(True))
        self.assertIsNone(report.number(2**53))
        self.assertEqual(report.availability([]), "UNKNOWN")
        self.assertEqual(report.host("https://example.org/private"), "")
        self.assertEqual(report.filename("https://example.org/private"), "")
        with self.assertRaises(ValueError):
            report.read_rows({"bad": True})

    def test_explicit_unique_device(self):
        client = Mock()
        client.list_devices.return_value = [{"name": "Test", "type": "jd", "id": "test-id"}]
        device = report.select_device(client, "Test")
        client.get_device.assert_called_once_with(device_id="test-id")
        device.disable_direct_connection.assert_called_once()
        with self.assertRaises(ValueError):
            report.select_device(client, "Other")
        client.list_devices.return_value *= 2
        with self.assertRaises(ValueError):
            report.select_device(client, "Test")
