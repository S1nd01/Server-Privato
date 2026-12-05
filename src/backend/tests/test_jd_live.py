from unittest.mock import Mock, patch
from fastapi import HTTPException
import pytest
from app.core import jd_live as jd


def test_url_policy():
    allowed = ["releases.ubuntu.com"]
    u = "https://releases.ubuntu.com/24.04/SHA256SUMS"
    assert jd.validated_links([u, u], allowed) == [u]
    for bad in ["http://releases.ubuntu.com/a", "https://127.0.0.1/a",
                "https://releases.ubuntu.com.evil.example/a",
                "https://x@releases.ubuntu.com/a", "https://releases.ubuntu.com:80/a",
                "https://releases.ubuntu.com/a\nhttps://example.org/a",
                "https://releases.ubuntu.com\\evil.example/a"]:
        with pytest.raises(HTTPException):
            jd.validated_links([bad], allowed)
    with pytest.raises(HTTPException):
        jd.validated_links([u]*11, allowed)


def test_submission_uses_only_linkgrabber():
    device = Mock()
    device.linkgrabber.add_links.return_value = {"id": 123}
    assert jd.add_to_grabber(device, ["https://releases.ubuntu.com/example"]) == "123"
    query = device.linkgrabber.add_links.call_args.args[0][0]
    assert query["autostart"] is False
    assert query["autoExtract"] is False
    assert query["deepDecrypt"] is False
    assert query["destinationFolder"] == "/output"
    device.downloads.assert_not_called()
    device.downloadcontroller.assert_not_called()
    device.linkgrabber.add_links.return_value = {}
    with pytest.raises(ValueError):
        jd.add_to_grabber(device, ["https://releases.ubuntu.com/example"])


def test_rejects_without_authorization():
    with pytest.raises(HTTPException) as e:
        jd.add(jd.AddRequest(links=["https://releases.ubuntu.com/example"], authorized=False))
    assert e.value.status_code == 409


def test_module_and_vpn_gate():
    with patch.object(jd.orchestrator, "enabled", return_value=True), patch.object(jd.vpn, "required", return_value=True):
        with pytest.raises(HTTPException):
            jd.require_module()
    with patch.object(jd.orchestrator,"enabled",return_value=True), patch.object(jd.vpn,"required",return_value=False), patch.object(jd.orchestrator,"current_inventory",return_value={}), patch.object(jd.orchestrator,"describe",return_value=[{"id":"download_http","active":True,"running":False}]):
        with pytest.raises(HTTPException):
            jd.require_module()


def test_projection_only():
    device = Mock()
    device.linkgrabber.query_links.return_value = [{"name":"demo.zip","host":"example.org","availability":"ONLINE","url":"not-returned"}]
    device.downloads.query_links.return_value = [{"name":"demo.zip","running":True,"bytesLoaded":12,"bytesTotal":24,"password":"not-returned"}]
    data = jd.collect(device)
    assert data["linkgrabber"][0]["availability"] == "ONLINE"
    assert data["downloads"][0]["loaded"] == 12
    assert "not-returned" not in str(data)
