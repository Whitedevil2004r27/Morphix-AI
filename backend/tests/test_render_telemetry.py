from types import SimpleNamespace

from app.engine import device


def test_optional_laptop_power_source(monkeypatch):
    for plugged, expected in [(None, None), (True, False), (False, True)]:
        battery = SimpleNamespace(power_plugged=plugged)
        monkeypatch.setattr(
            device.psutil, "sensors_battery", lambda status=battery: status, raising=False
        )
        assert device.on_battery() is expected
    monkeypatch.setattr(device.psutil, "sensors_battery", lambda: None)
    assert device.on_battery() is None


def test_unsupported_clock_preserves_gpu_memory_reading(monkeypatch):
    monkeypatch.setattr(device.shutil, "which", lambda name: name)
    monkeypatch.setattr(
        device.subprocess,
        "check_output",
        lambda *args, **kwargs: (
            "GPU A, 1, 4096, 3096, 1000, 8.6, 1627, 81\n"
            "GPU B, 1, 4096, 4096, 0, 8.6, [N/A], [N/A]\n"
        ),
    )
    active, unknown = device.nvidia_telemetry()
    assert (active["clock_mhz"], active["utilization_pct"]) == (1627, 81)
    assert unknown["clock_mhz"] is unknown["utilization_pct"] is None
    assert unknown["free_mib"] == 4096
