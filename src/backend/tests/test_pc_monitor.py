import importlib.util
from pathlib import Path
import pytest

SPEC = importlib.util.spec_from_file_location("pc_monitor", Path(__file__).resolve().parents[2] / "scripts/pc-monitor.py")
monitor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(monitor)


def test_two_samples_and_no_duplicates():
    state, sent = {}, []
    def tick(v):
        monitor.transition(state, "ac", v, "out", "back", sent.append)
    for v in [False, False, True, None, True, True, True, False, False]:
        tick(v)
    assert sent == ["out", "back"]


def test_failed_notification_retried():
    state, sent = {}, []
    def fail(_):
        raise OSError("offline")
    monitor.transition(state, "ac", True, "out", "back", fail)
    with pytest.raises(OSError):
        monitor.transition(state, "ac", True, "out", "back", fail)
    monitor.transition(state, "ac", True, "out", "back", sent.append)
    assert sent == ["out"]


def test_smart_summary_omits_serial():
    report = monitor.smart_summary({"serial_number": "private", "model_name": "NVMe", "smart_status": {"passed": True},
                                    "nvme_smart_health_information_log": {"percentage_used": 13, "unsafe_shutdowns": 1664}}, "/dev/nvme0n1")
    assert report["percentage_used"] == 13
    assert report["unsafe_shutdowns"] == 1664
    assert "serial_number" not in report


def test_report_expiry(tmp_path):
    p = tmp_path / "report.json"
    monitor.save(p, {"timestamp": monitor.time.time() - 600})
    assert monitor.host.read_report(p, 300) is None
    monitor.save(p, {"timestamp": monitor.time.time(), "notifications_enabled": True})
    assert monitor.host.read_report(p, 300)["notifications_enabled"] is True


def test_monitor_without_writing_panel(tmp_path, monkeypatch):
    from types import SimpleNamespace
    panel = tmp_path / "panel"
    panel.mkdir(mode=0o500)
    try:
        args = SimpleNamespace(smart_device=[], sudo_smart=False, notify=False)
        monkeypatch.setattr(monitor.host, "power", lambda: {"ac_online": True, "batteries": []})
        monkeypatch.setattr(monitor.host, "temperatures", lambda: [])
        monkeypatch.setattr(monitor.host, "fans", lambda: [])
        assert monitor.run_monitor(tmp_path, {}, args) == 0
        assert list(panel.iterdir()) == []
        report = tmp_path / "pc-monitor/report.json"
        assert monitor.host.read_report(report, 300)["power"]["ac_online"] is True
        assert (report.parent.stat().st_mode & 0o777) == 0o700
    finally:
        panel.chmod(0o700)
