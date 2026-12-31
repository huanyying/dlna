"""RuntimeController orchestration tests: adapters and service are injected fakes."""
from __future__ import annotations

import os
import sys

import pytest
from PySide6.QtCore import QCoreApplication

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.netutil import Adapter  # noqa: E402
from app.runtime import RuntimeController  # noqa: E402
from app.settings import Settings  # noqa: E402
from app.upnp.engine import RendererEngine  # noqa: E402
from app.upnp.state import RendererState  # noqa: E402

_APP = QCoreApplication.instance() or QCoreApplication([])


class FakeBackend:
    def __init__(self):
        self.calls = []
        self.closed = False

    def open(self, url, autoplay=False):
        self.calls.append(("open", url, autoplay))

    def play(self): self.calls.append(("play",))
    def pause(self): self.calls.append(("pause",))
    def stop(self): self.calls.append(("stop",))
    def seek(self, position): self.calls.append(("seek", position))
    def set_volume(self, value): self.calls.append(("volume", value))
    def set_mute(self, value): self.calls.append(("mute", value))
    def set_next(self, value): self.calls.append(("next", value))

    def shutdown(self):
        self.closed = True
        self.calls.append(("shutdown",))


class FakeService:
    def __init__(self, settings, engine, *, start_ok=True):
        self.settings = settings
        self.engine = engine
        self.start_ok = start_ok
        self.running = False
        self.last_error = "simulated bind failure" if not start_ok else ""
        self.on_log = None
        self.stops = 0

    def start(self):
        self.running = self.start_ok
        return self.start_ok

    def stop(self):
        self.stops += 1
        # A host owns network listeners only. Playback lifetime is separate.
        self.running = False


@pytest.fixture()
def runtime_factory():
    created_backends = []
    created_services = []
    start_results = []
    writes = []

    def engine_factory():
        state = RendererState()
        engine = RendererEngine(state)
        backend = FakeBackend()
        engine.attach_backend(backend)
        created_backends.append(backend)
        return engine, backend

    def service_factory(settings, engine):
        start_ok = start_results.pop(0) if start_results else True
        service = FakeService(settings, engine, start_ok=start_ok)
        created_services.append(service)
        return service

    def writer(settings):
        writes.append(settings)
        return True

    def make(settings=None, adapters=None):
        return RuntimeController(
            settings or Settings(bind_ip="127.0.0.1"),
            engine_factory=engine_factory,
            service_factory=service_factory,
            adapter_provider=lambda: list(adapters or []),
            settings_writer=writer,
        )

    make.backends = created_backends
    make.services = created_services
    make.start_results = start_results
    make.writes = writes
    return make


def test_start_stop_owns_network_not_backend(runtime_factory):
    runtime = runtime_factory()
    assert runtime.start() is True
    assert runtime.running is True
    backend = runtime.backend
    service = runtime.service

    runtime.stop()

    assert runtime.running is False
    assert service.stops == 1
    assert backend.closed is False
    runtime.close()
    assert backend.closed is True


def test_playing_snapshot_timer_starts_and_stops_with_runtime(runtime_factory):
    runtime = runtime_factory()
    snapshots = []
    runtime.snapshot_changed.connect(snapshots.append)
    runtime.start()

    runtime.engine.state.set_uri("http://127.0.0.1/song.mp3")
    runtime.engine.state.set_transport_state("PLAYING")
    runtime._publish_snapshot()

    assert runtime._snapshot_timer.isActive()
    assert snapshots[-1]["transport_state"] == "PLAYING"

    runtime.engine.state.set_position(7.5)
    runtime._snapshot_timer.timeout.emit()
    assert snapshots[-1]["position"] == 7.5

    runtime.stop()
    assert not runtime._snapshot_timer.isActive()
    runtime.close()


def test_close_ignores_late_adapter_result_and_is_idempotent(runtime_factory):
    runtime = runtime_factory()
    received = []
    runtime.adapters_ready.connect(received.append)
    runtime.close()

    runtime._adapter_results.emit([Adapter("Late", "10.0.0.9")])
    _APP.processEvents()

    assert received == []
    assert runtime.start() is False
    runtime.close()


def test_start_failure_is_visible_and_can_retry(runtime_factory):
    runtime_factory.start_results[:] = [False, True]
    runtime = runtime_factory()
    errors = []
    runtime.error.connect(errors.append)

    assert runtime.start() is False
    assert runtime.running is False
    assert runtime.snapshot()["error"] == "simulated bind failure"
    assert errors == ["simulated bind failure"]
    failed_service = runtime.service
    runtime.stop()
    assert failed_service.stops == 1

    assert runtime.start() is True
    assert runtime.snapshot()["error"] == ""
    assert runtime.running is True
    runtime.close()


def test_restart_reuses_engine_backend_without_shutdown(runtime_factory):
    runtime = runtime_factory()
    assert runtime.start()
    backend = runtime.backend
    engine = runtime.engine
    runtime.settings.volume = 61

    assert runtime.restart()

    assert runtime.engine is engine
    assert runtime.backend is backend
    assert backend.closed is False
    assert backend.calls[-2:] == [("volume", 61), ("mute", False)]
    assert len(runtime_factory.services) == 2
    runtime.close()


def test_apply_settings_write_failure_is_atomic(runtime_factory):
    runtime = runtime_factory()
    old = runtime.settings
    errors = []
    runtime.error.connect(errors.append)
    runtime._settings_writer = lambda _settings: False
    new = Settings(friendly_name="New", bind_ip="127.0.0.1", port=9090)

    assert runtime.apply_settings(new) is False
    assert runtime.settings is old
    assert runtime.service is None
    assert errors


def test_apply_endpoint_settings_restarts_and_reports_restart_failure(runtime_factory):
    runtime_factory.start_results[:] = [True, False]
    runtime = runtime_factory()
    assert runtime.start()
    changes = []
    runtime.service_changed.connect(lambda running, message: changes.append((running, message)))
    new = Settings(friendly_name="Renamed", bind_ip="127.0.0.1", port=9091)

    assert runtime.apply_settings(new) is False
    assert runtime.settings is new
    assert runtime.running is False
    assert changes[-1] == (False, "simulated bind failure")
    assert runtime.engine is not None
    assert runtime.backend.closed is False
    runtime.close()


def test_auto_network_scan_reports_without_mutating_worker_thread(runtime_factory):
    adapters = [Adapter("Ethernet", "192.168.1.7", gateway="192.168.1.1")]
    runtime = runtime_factory(Settings(bind_ip=""), adapters)
    ready = []
    bind_ip_at_delivery = []
    runtime.adapters_ready.connect(lambda items: (ready.append(items), bind_ip_at_delivery.append(runtime.settings.bind_ip)))
    runtime.refresh_adapters()
    # Wait for the injected provider's quick worker and queued Qt signal.
    import time
    deadline = time.time() + 2
    while not ready and time.time() < deadline:
        _APP.processEvents()
        time.sleep(0.01)
    _APP.processEvents()
    assert ready and ready[0][0].ip == "192.168.1.7"
    # The worker only reports results; main-thread handling chooses and persists the IP.
    assert bind_ip_at_delivery == [""]
    assert runtime.settings.bind_ip == "192.168.1.7"
    runtime.close()
