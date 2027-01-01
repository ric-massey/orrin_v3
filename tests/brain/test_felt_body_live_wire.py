# docs/BUGS.md #1: Run 14 read "clear" 14,879 times out of 14,879 because the live
# read_vitals() never supplied latency_ms, while the band tests fed it by hand. These
# go through the real reader, so a vital that stops arriving fails here.
import pytest

import brain.cognition.resource_self_monitor as rsm


@pytest.fixture
def fresh_bands(tmp_path, monkeypatch):
    monkeypatch.setattr(rsm, "DATA_DIR", tmp_path)
    monkeypatch.setattr(rsm, "_bands", None)
    monkeypatch.setattr(rsm, "_dream_bands", None)
    monkeypatch.setattr(rsm, "_is_consolidating", lambda: False)


def test_the_live_reader_supplies_every_vital_the_body_waits_for():
    vitals = rsm.read_vitals({"last_cycle_duration": 1.4})
    assert set(rsm._BAND_SPECS) <= set(vitals)
    assert vitals["latency_ms"] == pytest.approx(1400.0)


@pytest.mark.parametrize("context", [None, {}, {"last_cycle_duration": None},
                                     {"last_cycle_duration": "garbled"}])
def test_an_unknown_cycle_time_is_left_out_not_invented(context):
    assert "latency_ms" not in rsm.read_vitals(context)


def test_he_grows_out_of_infancy_and_feels_a_slow_cycle(fresh_bands, monkeypatch):
    import psutil

    class Steady:
        def __init__(self, *_): pass
        def memory_info(self): return type("M", (), {"rss": 900 * 1024 * 1024})()
        def cpu_percent(self, interval=None): return 20.0
        def num_fds(self): return 40

    monkeypatch.setattr(psutil, "Process", Steady)
    context = {"last_cycle_duration": 1.4}
    for _ in range(400):
        rsm.compute_body_states(rsm.read_vitals(context))
        if not rsm._get_bands().in_infancy():
            break
    assert not rsm._get_bands().in_infancy()
    assert rsm._get_bands().converged_fraction() == 1.0
    assert rsm.compute_body_states(rsm.read_vitals(context)) == ["clear"]
    assert "sluggish" in rsm.compute_body_states(rsm.read_vitals({"last_cycle_duration": 30.0}))


def test_update_body_sense_passes_the_cycle_time_through(fresh_bands):
    context = {"last_cycle_duration": 2.0}
    sense = rsm.update_body_sense(context)
    assert sense["vitals"]["latency_ms"] == pytest.approx(2000.0)
    assert "latency_ms" in rsm._get_bands().bands


def test_a_strained_body_reaches_the_overwhelm_reading(fresh_bands):
    from brain.control_signals.introspection import _environment_bias
    sense = rsm.update_body_sense({})
    assert _environment_bias({"body_sense": {**sense, "body_states": ["strained"]}})["overwhelm"] > 0
    assert "overwhelm" not in _environment_bias({"body_sense": {**sense, "body_states": ["clear"]}})
