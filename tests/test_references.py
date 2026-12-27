"""Unit tests for hardcoded deterministic engineering reference tables."""

from mep_agent.models import RoomType
from mep_agent.references import ashrae_hvac, is_fire, is_plumbing, nec_electrical


def test_huebscher_duct_sizer_enforces_void_and_velocity():
    res = ashrae_hvac.size_rectangular_duct(
        airflow_cfm=6500.0,
        service="supply",
        available_void_mm=550.0,
        is_main=True,
    )
    assert res["void_compliant"] is True
    assert res["velocity_ms"] <= ashrae_hvac.MAX_MAIN_DUCT_VELOCITY_MS
    assert res["required_void_mm"] <= 550.0
    assert res["aspect_ratio"] <= ashrae_hvac.MAX_ASPECT_RATIO
    assert "6500 CFM" in str(res["tag"])


def test_duct_sizer_flags_impossible_shallow_void():
    res = ashrae_hvac.size_rectangular_duct(
        airflow_cfm=6500.0,
        service="supply",
        available_void_mm=120.0,
        is_main=True,
    )
    assert res["void_compliant"] is False


def test_is_fire_tables():
    assert is_fire.get_sprinkler_hazard(RoomType.BASEMENT).hazard_class.startswith("Ordinary Hazard Group 2")
    assert is_fire.get_sprinkler_hazard(RoomType.SERVER_ROOM) is None
    det_type, spacing, _, _ = is_fire.get_detector_type(RoomType.DOUBLE_HEIGHT_LOBBY, 6.8)
    assert det_type == "BEAM_DETECTOR"
    assert spacing == 12.0


def test_nec_cable_and_breaker_selection():
    breaker, mm2, awg, ampacity = nec_electrical.select_breaker_and_cable(current_a=42.0, continuous=True)
    assert breaker >= 42.0 * 1.25
    assert ampacity >= breaker
    assert float(mm2) > 0
    assert "AWG" in awg or "kcmil" in awg


def test_plumbing_pipe_sizing_and_exhaust_requirements():
    dn, vel = is_plumbing.size_water_pipe_dn(1.2)
    assert dn == 40
    assert vel <= is_plumbing.WATER_PIPE_MAX_VELOCITY_MS
    dr_dn, slope = is_plumbing.size_drainage_pipe_dn(40)
    assert dr_dn == 100
    assert slope == "1:60"
    assert RoomType.STP in is_plumbing.MANDATORY_LOCAL_EXHAUSTS
    assert RoomType.EV_CHARGING in is_plumbing.MANDATORY_LOCAL_EXHAUSTS
    assert RoomType.PUMP_ROOM in is_plumbing.MANDATORY_LOCAL_EXHAUSTS
