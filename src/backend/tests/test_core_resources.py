from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.core import resources as r


def measured(**changes):
    return {"memory_available": 4 * r.GIB, "memory_total": 8 * r.GIB,
            "disk_available": 100 * r.GIB, "cpu_temperature": 60,
            "ac_online": True, **changes}


def test_budget_and_reserve(monkeypatch):
    monkeypatch.setenv("CORE_RESERVE_RAM_MIB", "512")
    p = r.policy()
    assert r.evaluate("photos", measured(), p)["allowed"]
    result = r.evaluate("photos", measured(memory_available=3*r.GIB), p)
    assert not result["allowed"]
    assert result["required_memory_mib"] == r.BUDGET_MIB["photos"] + 512


@pytest.mark.parametrize("changes", [
    {"memory_available": None}, {"disk_available": None},
    {"disk_available": r.GIB}, {"cpu_temperature": 85},
])
def test_missing_or_unsafe_resources(changes):
    assert not r.evaluate("files", measured(**changes), r.policy())["allowed"]


def test_optional_temperature_and_ac(monkeypatch):
    p = r.policy()
    assert r.evaluate("files", measured(cpu_temperature=None), p)["warnings"]
    monkeypatch.setenv("CORE_REQUIRE_AC", "1")
    assert not r.evaluate("files", measured(ac_online=None), r.policy())["allowed"]


def test_eco_and_disabled_guard(monkeypatch):
    monkeypatch.setenv("CORE_RESOURCE_GUARD", "0")
    sample = Mock(side_effect=RuntimeError("must not read"))
    monkeypatch.setattr(r, "sample", sample)
    r.admit("files")
    monkeypatch.setenv("CORE_RESOURCE_GUARD", "1")
    r.admit("eco")
    sample.assert_not_called()


def test_admission_refusal(monkeypatch):
    monkeypatch.setenv("CORE_RESOURCE_GUARD", "1")
    monkeypatch.setattr(r, "sample", lambda: measured(memory_available=0))
    with pytest.raises(HTTPException) as exc:
        r.admit("files")
    assert exc.value.status_code == 409


def test_invalid_config(monkeypatch):
    monkeypatch.setenv("CORE_MAX_CPU_TEMP_C", "bad")
    with pytest.raises(HTTPException):
        r.policy()
