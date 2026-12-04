from app import host_status, accounts
from app.main import app
from fastapi.testclient import TestClient


def put(root, path, value):
    p = root / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(str(value))


def test_dell_charge_based_battery(tmp_path):
    for k, v in {"type": "Battery", "present": 1, "capacity": 100,
                 "charge_full": 2311000, "charge_full_design": 3684000,
                 "status": "Full"}.items():
        put(tmp_path, "BAT0/" + k, v)
    put(tmp_path, "AC/type", "Mains")
    put(tmp_path, "AC/online", 1)
    data = host_status.power(tmp_path)
    assert data["ac_online"] is True
    b = data["batteries"][0]
    assert b["health_percent"] == 62.7
    assert b["charge_percent"] == 100
    assert b["remaining_seconds"] is None
    assert b["charge_stop_percent"] is None


def test_missing_sensors(tmp_path):
    assert host_status.power(tmp_path) == {"ac_online": None, "batteries": []}
    assert host_status.temperatures(tmp_path) == []
    assert host_status.memory(tmp_path)["total"] is None


def test_discharge_and_multiple_adapters(tmp_path):
    for k, v in {"type": "Battery", "status": "Discharging", "capacity": 50,
                 "energy_now": 12000000, "power_now": 6000000,
                 "energy_full": 24000000, "energy_full_design": 40000000}.items():
        put(tmp_path, "BAT0/" + k, v)
    for n, value in [("AC", 0), ("USB", 1)]:
        put(tmp_path, n + "/type", "Mains")
        put(tmp_path, n + "/online", value)
    result = host_status.power(tmp_path)
    assert result["ac_online"] is True
    assert result["batteries"][0]["remaining_seconds"] == 7200


def test_temperature_types(tmp_path):
    for i, driver, val in [(0, "coretemp", 67000), (1, "nvme", 39900), (2, "dell_smm", 72000)]:
        put(tmp_path, f"hwmon/hwmon{i}/name", driver)
        put(tmp_path, f"hwmon/hwmon{i}/temp1_input", val)
    temps = host_status.temperatures(tmp_path)
    assert [(t["kind"], t["celsius"]) for t in temps] == [("cpu", 67), ("storage", 39.9), ("other", 72)]


def test_cpu_delta_and_mem(tmp_path):
    assert host_status.cpu_percent((100, 50), (200, 140)) == 10
    assert host_status.cpu_percent((100, 50), (90, 40)) is None
    put(tmp_path, "meminfo", "MemTotal: 1000 kB\nMemAvailable: 400 kB\nSwapTotal: 500 kB\nSwapFree: 100 kB")
    assert host_status.memory(tmp_path)["swap_free"] == 102400


def test_endpoint_admin_only(monkeypatch):
    monkeypatch.setattr(accounts, "admin_exists", lambda: True)
    monkeypatch.setattr(accounts, "current", lambda token: None)
    client = TestClient(app)
    assert client.get("/api/host/status").status_code == 401
    monkeypatch.setattr(accounts, "current", lambda token: {"id": 1, "role": "standard", "username": "standard"})
    assert client.get("/api/host/status").status_code == 403
    monkeypatch.setattr(accounts, "current", lambda token: {"id": 1, "role": "admin", "username": "admin"})
    monkeypatch.setattr(host_status, "snapshot", lambda: {"power": {"ac_online": True}})
    assert client.get("/api/host/status").json() == {"power": {"ac_online": True}}
