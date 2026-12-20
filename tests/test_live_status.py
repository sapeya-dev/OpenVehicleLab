"""Status publication must not stall the event loop behind acquisition work."""

import asyncio
from contextlib import suppress
import gzip
import hashlib
import threading
import time

from toyotascan.api.live import Hub
from toyotascan.diagnostics.scheduler import QueryScheduler
from toyotascan.recording import SessionWriter, read_session
from toyotascan.simulator import SimulatedTransport


def test_status_and_stream_flush_complete_while_transaction_holds_lock(profile, tmp_path, monkeypatch):
    entered, release, read_done = threading.Event(), threading.Event(), threading.Event()
    original = SimulatedTransport.execute

    def held_transaction(transport, request):
        if not entered.is_set():
            entered.set()
            assert release.wait(5), "test did not release the held acquisition transaction"
        return original(transport, request)

    monkeypatch.setattr(SimulatedTransport, "execute", held_transaction)
    hub = Hub(profile, tmp_path)
    client = hub.add_client()
    observed, errors = [], []
    rs = hub.start_simulation("normal", speed=50, duration_s=2)

    async def read_and_flush():
        observed.append(hub.status()["session"])
        task = asyncio.create_task(hub.flush_loop())
        try:
            batch = await asyncio.wait_for(client.next_message(), timeout=1)
            status = await asyncio.wait_for(client.next_message(), timeout=1)
            observed.extend([batch, status])
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    def reader():
        try:
            asyncio.run(read_and_flush())
        except BaseException as exc:
            errors.append(exc)
        finally:
            read_done.set()

    worker = None
    try:
        assert entered.wait(2)
        # The real owner is inside an identity transaction with its RLock held.
        assert not rs.session._lock.acquire(blocking=False)
        worker = threading.Thread(target=reader, daemon=True)
        worker.start()
        assert read_done.wait(1), "status or flush waited for the acquisition lock"
        assert not errors
        snapshot, batch, streamed = observed
        assert snapshot["state"] == "running"
        assert (snapshot["epoch"], snapshot["connected"], snapshot["virtual_time_s"]) == (0, False, 0)
        assert snapshot["capture_plan"] is None and snapshot["scheduler"]["queries"]
        assert batch["type"] == "batch" and batch["session_id"] == rs.id
        assert any(r.get("kind") == "session_started" for r in batch["records"])
        assert streamed["type"] == "status" and streamed["session"] == snapshot
        # Neither API callers nor queued messages can mutate the published copy.
        snapshot["scheduler"]["queries"][0]["planned_hz"] = -1
        streamed["session"]["scheduler"]["queries"].clear()
        intact = hub.status()["session"]
        assert intact["scheduler"]["queries"][0]["planned_hz"] >= 0
    finally:
        release.set()
        if worker is not None:
            worker.join(3)
        hub.stop(rs.id)
        hub.shutdown()


def test_starting_snapshot_is_complete_before_acquisition_thread_runs(profile, tmp_path, monkeypatch):
    hub = Hub(profile, tmp_path)
    monkeypatch.setattr(threading.Thread, "start", lambda _: None)
    rs = hub.start_simulation("normal", record=False)
    snapshot = hub.status()["session"]
    assert snapshot["id"] == rs.id and snapshot["state"] == "starting"
    assert (snapshot["epoch"], snapshot["connected"], snapshot["virtual_time_s"]) == (0, False, 0)
    assert snapshot["transport"] and snapshot["scheduler"]["queries"]
    assert snapshot["recording"] is None and snapshot["capture_plan"] is None


def test_stopping_snapshot_remains_readable_until_recording_footer_closes(profile, tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = SessionWriter.close

    def held_close(writer, **kwargs):
        entered.set()
        assert release.wait(5), "test did not release the recording close"
        return original(writer, **kwargs)

    monkeypatch.setattr(SessionWriter, "close", held_close)
    hub = Hub(profile, tmp_path)
    rs = hub.start_simulation("normal", speed=100, duration_s=1)
    observed, done = [], threading.Event()

    def reader():
        observed.append(hub.status()["session"])
        done.set()

    worker = None
    try:
        assert entered.wait(2)
        worker = threading.Thread(target=reader, daemon=True)
        worker.start()
        assert done.wait(1), "status waited for recording close"
        assert observed[0]["state"] == "stopping" and observed[0]["connected"] is False
        assert rs.state == "stopping" and rs.thread.is_alive()
    finally:
        release.set()
        if worker is not None:
            worker.join(3)
        rs.thread.join(3)
        hub.shutdown()
    assert hub.status()["session"]["state"] == "finished"
    assert read_session(rs.path).integrity == "verified"


def test_real_disconnect_and_recovery_publish_coherent_epoch_snapshots(profile, tmp_path):
    hub = Hub(profile, tmp_path)
    rs = hub.start_simulation("disconnect", speed=20, duration_s=30)
    seen = []
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status = hub.status()["session"]
            seen.append(status)
            if status["state"] == "finished":
                break
            time.sleep(0.005)
        assert seen[-1]["state"] == "finished"
        outage = [s for s in seen if s["state"] == "running" and s["epoch"] == 1 and not s["connected"]]
        recovered = [s for s in seen if s["state"] == "running" and s["epoch"] == 2 and s["connected"]]
        assert outage and recovered
        assert all(20 <= s["virtual_time_s"] < 27.1 for s in outage)
        assert all(s["virtual_time_s"] >= 27 for s in recovered)
        assert [s["virtual_time_s"] for s in seen] == sorted(s["virtual_time_s"] for s in seen)
        assert all(s["scheduler"]["queries"] for s in outage + recovered)
        assert read_session(rs.path).integrity == "verified"
    finally:
        hub.stop(rs.id)
        hub.shutdown()


def test_reporting_failure_still_closes_recording_and_publishes_error(profile, tmp_path, monkeypatch):
    original = QueryScheduler.stats
    calls = 0

    def broken_report(scheduler, now_ns):
        nonlocal calls
        calls += 1
        if calls >= 3:  # initial and running snapshots succeed; owner reporting then fails
            raise RuntimeError("injected status report failure")
        return original(scheduler, now_ns)

    monkeypatch.setattr(QueryScheduler, "stats", broken_report)
    hub = Hub(profile, tmp_path)
    rs = hub.start_simulation("normal", speed=100, duration_s=2)
    try:
        rs.thread.join(3)
        assert not rs.thread.is_alive()
        status = hub.status()["session"]
        assert status["state"] == "error" and status["connected"] is False
        assert "injected status report failure" in status["error"]
        assert "scheduler" not in status and "capture_plan" not in status
        recording = read_session(rs.path)
        # An error-ended recording is intentionally not classified as verified;
        # it still needs its real footer and an intact content hash.
        assert recording.integrity == "unterminated" and recording.footer is not None
        assert recording.footer.end_reason == "error" and not recording.footer.ended_cleanly
        with gzip.open(rs.path, "rb") as stream:
            lines = stream.readlines()
        assert recording.footer.records == len(lines) - 1
        assert recording.footer.sha256 == hashlib.sha256(b"".join(lines[:-1])).hexdigest()
    finally:
        hub.shutdown()
