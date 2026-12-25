"""A recording reaches its file while it is being written.

The bounds are counted in lines, so every expectation here is exact and none
depends on a clock.
"""
import gzip
import io
import os
import subprocess
import sys
import threading
import weakref
import zlib
from pathlib import Path

import pytest

from toyotascan.contracts import SessionEvent
from toyotascan.recording import RecordingFailed, SessionWriter, read_session
from toyotascan.recording import session_file
from toyotascan.recording.session_file import FLUSH_LINES, SYNC_FLUSHES, _inflate, read_session_bytes
from toyotascan.session import SimulationSession
from toyotascan.simulator import get_scenario

SIM_PROFILE = Path(__file__).resolve().parents[1] / "profiles/simulation/camry-hybrid-2010-topology.sim.json"
F = FLUSH_LINES

# The child builds the same deterministic records as the test, writes the first
# COUNT of them, says so and then waits to be killed. It never closes the file.
CHILD = """
import sys, time
from toyotascan.contracts import load_profile
from toyotascan.recording import SessionWriter
from toyotascan.session import SimulationSession
from toyotascan.simulator import get_scenario

profile_path, out, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
session = SimulationSession(load_profile(profile_path), get_scenario("normal"))
records = []
session.sinks.append(records.append)
session.start("durability")
session.run_until(int(40e9))
writer = SessionWriter(out, session.header())
for record in records[:count]:
    writer.write(record)
print("READY", len(records), flush=True)
time.sleep(120)
"""


def _session(profile):
    """A started simulation and the records of its first 40 virtual seconds."""
    session = SimulationSession(profile, get_scenario("normal"))
    records = []
    session.sinks.append(records.append)
    session.start("durability")
    session.run_until(int(40e9))
    return session, records


def _write(path, session, records, **options):
    with SessionWriter(path, session.header(), **options) as writer:
        for record in records:
            writer.write(record)


def _safe(records, written):
    """How many of the first ``written`` records the writer has handed to the operating system."""
    events = [index + 1 for index, record in enumerate(records[:written]) if isinstance(record, SessionEvent)]
    return max(F * (written // F), max(events, default=0))


def _no_room(*args):
    raise OSError(28, "No space left on device")


def _lines(path):
    data = path.read_bytes()
    return (gzip.decompress(data) if path.suffix == ".gz" else data).splitlines(keepends=True)


@pytest.fixture
def fsyncs(monkeypatch):
    """Count the requests to put a file on the disk, and let a test make them fail."""
    state = {"calls": 0, "fail": False}
    real = session_file.os.fsync

    def fsync(fd):
        state["calls"] += 1
        if state["fail"]:
            raise OSError(28, "No space left on device")
        real(fd)

    monkeypatch.setattr(session_file.os, "fsync", fsync)
    return state


@pytest.mark.parametrize("suffix", [".jsonl.gz", ".jsonl"])
@pytest.mark.parametrize("count", [0, 5, F - 1, F, F + 1, 3 * F + 7])
def test_a_killed_recorder_loses_fewer_than_one_flush_interval(profile, tmp_path, suffix, count):
    _, expected = _session(profile)
    assert len(expected) > 3 * F + 7, "the scenario must outlast the largest case"
    path = tmp_path / f"killed{suffix}"
    child = subprocess.Popen([sys.executable, "-IB", "-c", CHILD, str(SIM_PROFILE), str(path), str(count)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        said = child.stdout.readline().split()
        assert said == ["READY", str(len(expected))], child.stderr.read()
    finally:
        child.kill()  # no chance to flush, close or write a footer
        child.communicate()

    recording = read_session(path)
    assert recording.integrity == "unterminated" and recording.footer is None
    kept = len(recording.records)
    # Flushes follow the header, every F further lines and every event.
    assert F * (count // F) <= _safe(expected, count) <= kept <= count
    assert recording.records == expected[:kept], "what survives is an unbroken prefix"


def test_a_file_can_be_read_while_it_is_still_being_written(profile, tmp_path):
    session, records = _session(profile)
    path = tmp_path / "open.jsonl.gz"
    writer = SessionWriter(path, session.header())
    try:
        assert read_session(path).records == []  # the header alone is already there
        for record in records[:2 * F + 3]:
            writer.write(record)
        seen = read_session(path).records
        assert 2 * F <= len(seen) <= 2 * F + 3 and seen == records[:len(seen)]
    finally:
        writer.abandon()


@pytest.mark.parametrize("suffix", [".jsonl.gz", ".jsonl"])
def test_an_event_reaches_the_file_at_once(profile, tmp_path, suffix):
    """No record may follow an event such as a lost connection for a long time."""
    session, records = _session(profile)
    event = next(record for record in records if isinstance(record, SessionEvent))
    plain = [record for record in records if not isinstance(record, SessionEvent)]
    path = tmp_path / f"event{suffix}"
    writer = SessionWriter(path, session.header())
    try:
        body = [*plain[:F + 5], event]  # the event is not on a regular flush
        for record in body:
            writer.write(record)
        assert read_session(path).records == body
    finally:
        writer.abandon()


@pytest.mark.parametrize("suffix", [".jsonl.gz", ".jsonl"])
def test_flushing_changes_no_line_and_no_footer(profile, tmp_path, suffix):
    session, records = _session(profile)
    flushed, single = tmp_path / f"flushed{suffix}", tmp_path / f"single{suffix}"
    _write(flushed, session, records)
    _write(single, session, records, flush_lines=None)
    stream = io.BytesIO()
    with SessionWriter.to_stream(stream, session.header()) as writer:
        for record in records:
            writer.write(record)

    assert _lines(flushed) == _lines(single) == stream.getvalue().splitlines(keepends=True)
    for path in (flushed, single):
        recording = read_session(path)
        assert recording.integrity == "verified" and recording.records == records
    assert read_session(flushed).footer == read_session(single).footer
    if suffix == ".jsonl":
        assert flushed.read_bytes() == single.read_bytes() == stream.getvalue()
    else:
        # Only the compressed layout differs: each flush ends a deflate block.
        assert flushed.read_bytes() != single.read_bytes()
        assert len(flushed.read_bytes()) < 1.25 * len(single.read_bytes())


def test_identical_sessions_still_produce_identical_bytes(profile, tmp_path):
    for name in ("a", "b"):
        session, records = _session(profile)
        assert len(records) > 2 * F * SYNC_FLUSHES, "the files must span several flushes and syncs"
        _write(tmp_path / f"{name}.jsonl.gz", session, records)
    assert (tmp_path / "a.jsonl.gz").read_bytes() == (tmp_path / "b.jsonl.gz").read_bytes()


@pytest.mark.parametrize("body, during", [
    (0, 1),                              # the header alone is synced
    (F * SYNC_FLUSHES - 1, 1),           # one line short of the second sync
    (F * SYNC_FLUSHES, 2),
    (3 * F * SYNC_FLUSHES + 5, 4),
])
def test_the_file_is_synced_at_a_fixed_number_of_lines(profile, tmp_path, fsyncs, body, during):
    session, records = _session(profile)
    assert len(records) >= body
    writer = SessionWriter(tmp_path / "s.jsonl.gz", session.header())
    for record in records[:body]:
        writer._wait_for_sync()  # without this a slow disk may join two requests into one
        writer.write(record)
    writer._wait_for_sync()
    assert fsyncs["calls"] == during
    writer.close()
    assert fsyncs["calls"] == during + 1  # closing always syncs


@pytest.fixture
def slow_disk(monkeypatch):
    """A disk that answers no request before the test says so."""
    disk = {"started": threading.Event(), "answer": threading.Event(), "calls": 0, "errors": [], "open": [], "sizes": []}

    def fsync(fd):
        disk["calls"] += 1
        disk["sizes"].append(os.fstat(fd).st_size)
        disk["started"].set()
        disk["answer"].wait(5)
        os.fstat(fd)  # raises when the file was closed under the request
        disk["open"].append(fd)
        if disk["errors"]:
            raise disk["errors"].pop(0)

    monkeypatch.setattr(session_file.os, "fsync", fsync)
    yield disk
    disk["answer"].set()


@pytest.mark.parametrize("suffix", [".jsonl.gz", ".jsonl"])
def test_a_slow_disk_stops_neither_the_start_nor_the_records(profile, tmp_path, slow_disk, suffix):
    """The recorder runs in the thread that reads the vehicle, so no write may wait for the disk."""
    session, records = _session(profile)
    path = tmp_path / f"s{suffix}"
    writer = SessionWriter(path, session.header())
    header_size = path.stat().st_size
    body = records[:3 * F * SYNC_FLUSHES]
    for record in body:
        writer.write(record)
    assert slow_disk["started"].wait(5) and slow_disk["calls"] == 1, "a second request waits for the first"
    assert not slow_disk["open"], "no write waited for an answer"
    assert slow_disk["sizes"][0] >= header_size > 0, "a request comes after the flush it belongs to"
    assert writer._syncing.daemon, "a stalled disk does not keep the program from ending"
    assert len(read_session(path).records) >= len(body) - F, "a stopped process still loses less than one interval"
    slow_disk["answer"].set()
    writer._syncing.join()
    for record in records[len(body):len(body) + F]:
        writer.write(record)
    writer._syncing.join()
    assert slow_disk["calls"] == 2, "the request that had to wait follows at the next flush"
    writer.close()
    assert slow_disk["calls"] == 3 == len(slow_disk["open"]) and read_session(path).integrity == "verified"


@pytest.mark.parametrize("flush", ["event", "plain"])
def test_a_request_that_had_to_wait_starts_with_any_later_flush(profile, tmp_path, slow_disk, flush):
    session, records = _session(profile)
    path = tmp_path / "s.jsonl"
    writer = SessionWriter(path, session.header())
    for record in records[:F * SYNC_FLUSHES]:
        writer.write(record)
    slow_disk["answer"].set()
    writer._syncing.join()
    assert slow_disk["calls"] == 1
    if flush == "event":
        writer.write(next(record for record in records if isinstance(record, SessionEvent)))
    else:
        writer.flush()
    writer._syncing.join()
    assert slow_disk["calls"] == 2 and slow_disk["sizes"][1] == path.stat().st_size
    writer.close()


def test_a_system_without_a_free_thread_does_not_stop_the_recording(profile, tmp_path, fsyncs, monkeypatch):
    session, records = _session(profile)
    path = tmp_path / "s.jsonl.gz"
    real = threading.Thread.start

    def no_thread(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", no_thread)
    writer = SessionWriter(path, session.header())
    for record in records[:F]:
        writer.write(record)
    assert fsyncs["calls"] == 0 and not writer.failed
    monkeypatch.setattr(threading.Thread, "start", real)
    writer.flush()
    writer._wait_for_sync()
    assert fsyncs["calls"] == 1, "the request stayed due"
    monkeypatch.setattr(threading.Thread, "start", no_thread)
    for record in records[F:F * SYNC_FLUSHES]:
        writer.write(record)
    writer.close()
    assert fsyncs["calls"] == 2 and read_session(path).records == records[:F * SYNC_FLUSHES]


@pytest.mark.parametrize("end", ["abandon", "drop"])
def test_a_running_request_does_not_keep_the_file_of_a_writer_that_is_gone(profile, tmp_path, slow_disk, end):
    """What was buffered reaches the file when the writer goes, not later when a slow disk answers."""
    session, records = _session(profile)
    path = tmp_path / "s.jsonl"
    writer = SessionWriter(path, session.header())
    for record in records[:3]:
        writer.write(record)
    assert slow_disk["started"].wait(5)
    raw, request = weakref.ref(writer._raw), writer._syncing
    if end == "abandon":
        writer.abandon()
        assert writer._raw.closed
    else:
        del writer
        assert raw() is None
    left = path.read_bytes()
    assert not slow_disk["open"] and read_session(path).records == records[:3]
    slow_disk["answer"].set()
    request.join()
    assert len(slow_disk["open"]) == 1 and path.read_bytes() == left


def test_each_request_releases_its_own_descriptor(profile, tmp_path, fsyncs, monkeypatch):
    session, records = _session(profile)

    def held():
        """Only this test's files, because others may be released meanwhile."""
        links = [Path("/proc/self/fd", name) for name in os.listdir("/proc/self/fd")]
        return [link for link in links if link.is_symlink() and str(tmp_path) in os.readlink(link)]

    writer = SessionWriter(tmp_path / "a.jsonl", session.header())
    writer._wait_for_sync()
    assert len(held()) == 1
    fsyncs["fail"] = True
    writer._sync_due = True
    writer.flush()
    writer._wait_for_sync()
    with pytest.raises(OSError):
        writer.close()
    fsyncs["fail"] = False
    with monkeypatch.context() as patched:
        patched.setattr(threading.Thread, "start", lambda self: (_ for _ in ()).throw(RuntimeError("no thread")))
        writer = SessionWriter(tmp_path / "b.jsonl", session.header())
        assert writer._sync_due
    writer.close()
    with monkeypatch.context() as patched:
        patched.setattr(session_file.os, "dup", _no_room)
        writer = SessionWriter(tmp_path / "c.jsonl", session.header())
        assert writer._sync_due and not writer.failed
    writer.close()
    assert not held()


@pytest.mark.parametrize("end", ["close", "flush"])
def test_closing_waits_for_a_running_request(profile, tmp_path, slow_disk, end):
    session, records = _session(profile)
    writer = SessionWriter(tmp_path / "s.jsonl.gz", session.header())
    writer.write(records[0])
    assert slow_disk["started"].wait(5)
    ending = threading.Thread(target={"flush": lambda: writer.flush(sync=True)}.get(end, getattr(writer, end)))
    ending.start()
    ending.join(0.2)
    assert ending.is_alive() and not writer._raw.closed
    slow_disk["answer"].set()
    ending.join(5)
    assert not ending.is_alive() and len(slow_disk["open"]) == slow_disk["calls"] == 2


@pytest.mark.parametrize("error, text", [
    (OSError(5, "Input/output error"), "Input/output error"),
    (MemoryError("no room"), "MemoryError: no room"),  # an error nobody expects is not lost with its thread
])
@pytest.mark.parametrize("step", ["write", "flush", "sync", "close"])
def test_a_request_that_fails_late_is_reported_by_the_next_step(profile, tmp_path, slow_disk, step, error, text):
    """Linux reports a lost write once. A later request succeeds, and must not hide it."""
    session, records = _session(profile)
    path = tmp_path / "s.jsonl.gz"
    writer = SessionWriter(path, session.header())
    writer.write(records[0])
    slow_disk["errors"].append(error)
    call = {"write": lambda: writer.write(records[1]), "flush": writer.flush,
            "sync": lambda: writer.flush(sync=True), "close": writer.close}[step]
    if step in ("write", "flush"):  # the other two wait for the request themselves
        slow_disk["answer"].set()
        writer._syncing.join()
    else:
        threading.Timer(0.1, slow_disk["answer"].set).start()
    with pytest.raises(OSError if step == "close" else RecordingFailed, match=text):
        call()
    assert text in writer.failed
    writer.abandon()
    assert writer._raw.closed and read_session(path).integrity == "unterminated"


def test_without_periodic_flushing_only_closing_syncs(profile, tmp_path, fsyncs):
    session, records = _session(profile)
    path = tmp_path / "s.jsonl.gz"
    writer = SessionWriter(path, session.header(), flush_lines=None)
    for record in records:
        writer.write(record)
    assert fsyncs["calls"] == 0
    writer.close()
    assert fsyncs["calls"] == 1 and read_session(path).integrity == "verified"


class _Stream(io.BytesIO):
    def __init__(self):
        super().__init__()
        self.flushes = 0

    def flush(self):
        self.flushes += 1
        super().flush()


def test_a_writer_on_a_callers_stream_leaves_the_stream_to_the_caller(profile, fsyncs):
    session, records = _session(profile)
    assert any(isinstance(record, SessionEvent) for record in records)
    stream = _Stream()
    with SessionWriter.to_stream(stream, session.header()) as writer:
        for record in records:
            writer.write(record)
        assert stream.flushes == 0  # not at regular lines and not at events
    assert fsyncs["calls"] == 0 and not stream.closed
    whole = read_session_bytes(stream.getvalue())
    assert whole.integrity == "verified" and whole.records == records

    stream = _Stream()
    writer = SessionWriter.to_stream(stream, session.header())
    writer.write(records[0])
    writer.abandon()
    writer.abandon()  # harmless when repeated
    assert fsyncs["calls"] == 0 and not stream.closed
    cut = read_session_bytes(stream.getvalue())
    assert cut.integrity == "unterminated" and cut.footer is None and cut.records == records[:1]
    with pytest.raises(RuntimeError, match="already closed"):
        writer.close()


@pytest.mark.parametrize("flush_lines", [0, -1, True, 1.5, "32"])
def test_an_impossible_flush_interval_is_refused_before_a_file_exists(profile, tmp_path, flush_lines):
    session, _ = _session(profile)
    path = tmp_path / "s.jsonl.gz"
    with pytest.raises(ValueError, match="flush_lines"):
        SessionWriter(path, session.header(), flush_lines=flush_lines)
    assert not path.exists()


def test_flushing_after_every_line_works(profile, tmp_path):
    session, records = _session(profile)
    path = tmp_path / "s.jsonl.gz"
    writer = SessionWriter(path, session.header(), flush_lines=1)
    for index, record in enumerate(records[:40], start=1):
        writer.write(record)
        assert len(read_session(path).records) == index
    writer.close()
    assert read_session(path).integrity == "verified"


@pytest.mark.parametrize("suffix", [".jsonl.gz", ".jsonl"])
def test_a_failed_sync_during_recording_is_a_failed_recording(profile, tmp_path, fsyncs, suffix):
    session, records = _session(profile)
    path = tmp_path / f"s{suffix}"
    writer = SessionWriter(path, session.header())
    writer._wait_for_sync()
    fsyncs["fail"] = True
    with pytest.raises(RecordingFailed, match="No space left"):
        for record in records:  # the second sync fails and the next record is refused, never silently
            writer.write(record)
            writer._wait_for_sync()
    assert writer.failed and "No space left" in writer.failed
    with pytest.raises(RecordingFailed):
        writer.write(records[0])
    with pytest.raises(RecordingFailed):
        writer.close()
    assert writer._raw.closed
    recording = read_session(path)
    assert recording.integrity == "unterminated" and recording.footer is None
    assert recording.records == records[:len(recording.records)] and len(recording.records) >= F * SYNC_FLUSHES


@pytest.mark.parametrize("suffix", [".jsonl.gz", ".jsonl"])
def test_a_file_that_refuses_a_write_is_a_failed_recording(profile, tmp_path, monkeypatch, suffix):
    session, records = _session(profile)
    path = tmp_path / f"s{suffix}"
    writer = SessionWriter(path, session.header())
    for record in records[:F + 3]:
        writer.write(record)
    before = read_session(path).records
    monkeypatch.setattr(writer, "_raw", _Refusing(writer._raw))
    if writer._fh is not writer._raw.inner:
        monkeypatch.setattr(writer._fh, "fileobj", writer._raw)
    else:
        monkeypatch.setattr(writer, "_fh", writer._raw)
    with pytest.raises(RecordingFailed, match="No space left"):
        for record in records[F + 3:]:  # a compressed file meets the refusal at its next flush
            writer.write(record)
    with pytest.raises(RecordingFailed):
        writer.close()
    assert writer._raw.inner.closed
    recording = read_session(path)
    assert recording.integrity == "unterminated" and recording.footer is None
    # Nothing accepted before the refusal is lost from the file, and nothing after it is added.
    kept = len(recording.records)
    assert len(before) <= kept <= F + 3 and recording.records == records[:kept]


class _Refusing:
    """A file that accepts no more bytes. Everything else goes to the real file."""

    def __init__(self, inner):
        self.inner = inner

    write = staticmethod(_no_room)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_a_new_file_is_released_and_kept_when_its_first_write_fails(profile, tmp_path, monkeypatch):
    opened = []
    real_open = open

    def tracking_open(*args, **kwargs):
        handle = real_open(*args, **kwargs)
        opened.append(handle)
        return handle

    monkeypatch.setattr(session_file, "open", tracking_open, raising=False)
    session, _ = _session(profile)
    path = tmp_path / "s.jsonl.gz"
    monkeypatch.setattr(session_file.gzip.GzipFile, "flush", _no_room)
    with pytest.raises(OSError, match="No space left"):
        SessionWriter(path, session.header())
    assert len(opened) == 1 and opened[0].closed
    kept = read_session(path)  # a recording is never deleted
    assert kept.integrity == "unterminated" and kept.records == []


@pytest.mark.parametrize("suffix", [".jsonl.gz", ".jsonl"])
def test_a_footer_that_cannot_be_written_releases_the_file(profile, tmp_path, monkeypatch, suffix):
    session, records = _session(profile)
    path = tmp_path / f"s{suffix}"
    writer = SessionWriter(path, session.header())
    for record in records[:F + 3]:
        writer.write(record)
    real = writer._raw
    monkeypatch.setattr(writer, "_raw", _Refusing(real))
    if writer._fh is not real:
        monkeypatch.setattr(writer._fh, "fileobj", writer._raw)
    else:
        monkeypatch.setattr(writer, "_fh", writer._raw)
    with pytest.raises(OSError, match="No space left") as raised:
        writer.close()
    assert not isinstance(raised.value, RecordingFailed), "callers of close() handle OSError"
    assert writer.failed and real.closed
    with pytest.raises(RuntimeError, match="already closed"):
        writer.close()
    recording = read_session(path)
    assert recording.integrity == "unterminated" and recording.footer is None
    assert recording.records == records[:len(recording.records)] and len(recording.records) >= F


@pytest.mark.parametrize("suffix", [".jsonl.gz", ".jsonl"])
def test_a_close_that_fails_at_its_last_step_reports_it_and_releases_the_file(profile, tmp_path, fsyncs, suffix):
    session, records = _session(profile)
    path = tmp_path / f"s{suffix}"
    writer = SessionWriter(path, session.header())
    for record in records[:F + 3]:
        writer.write(record)
    writer._wait_for_sync()
    fsyncs["fail"] = True  # the footer and the gzip trailer are written, the final sync fails
    with pytest.raises(OSError, match="No space left"):
        writer.close()
    assert writer.failed and writer._raw.closed
    writer.abandon()  # harmless when repeated
    # The writer could not confirm the file is on the disk, and said so. The bytes
    # are whole all the same, and the reader judges by the bytes alone.
    recording = read_session(path)
    assert recording.integrity == "verified" and recording.records == records[:F + 3]


def test_leaving_the_block_after_a_failed_close_does_not_hide_the_failure(profile, tmp_path, fsyncs):
    session, records = _session(profile)
    with pytest.raises(OSError, match="No space left"):
        with SessionWriter(tmp_path / "s.jsonl.gz", session.header()) as writer:
            writer.write(records[0])
            writer._wait_for_sync()
            fsyncs["fail"] = True
    assert writer.failed and writer._raw.closed


@pytest.fixture
def closed(profile, tmp_path):
    """The bytes of a cleanly closed compressed session, and its records."""
    session, records = _session(profile)
    path = tmp_path / "closed.jsonl.gz"
    _write(path, session, records[:150])
    assert read_session(path).integrity == "verified"
    return path.read_bytes(), records[:150]


def test_a_compressed_file_cut_anywhere_gives_an_unbroken_prefix(closed):
    data, records = closed
    cuts = sorted({*range(0, len(data), 7), *range(len(data) - 80, len(data))})
    kept_before = 0
    for cut in cuts:
        try:
            recording = read_session_bytes(data[:cut], compressed=True)
        except ValueError as error:  # the header itself did not survive
            assert "no complete header line" in str(error) and kept_before == 0
            continue
        kept = len(recording.records)
        assert recording.records == records[:kept] and kept >= kept_before, cut
        assert recording.integrity == "unterminated", cut  # never verified, never called damaged
        kept_before = kept
    assert kept_before == len(records), "a file missing only its last byte keeps every record"
    whole = read_session_bytes(data, compressed=True)
    assert whole.integrity == "verified" and not whole.notes


def test_a_file_cut_inside_its_last_bytes_is_not_called_verified(closed):
    data, records = closed
    recording = read_session_bytes(data[:-1], compressed=True)
    assert recording.footer is not None and recording.records == records
    assert recording.integrity == "unterminated"
    assert any("stops before its end marker" in note for note in recording.notes)


def test_a_large_cut_file_loses_only_what_was_cut(profile, tmp_path):
    """The reader used to drop its last read, up to 64 KiB of text, when a stream ended early."""
    session, records = _session(profile)
    path = tmp_path / "large.jsonl.gz"
    writer = SessionWriter(path, session.header())
    for record in records:
        writer.write(record)
    writer.flush()
    data = path.read_bytes()  # ends at a flush, as a killed recorder leaves it
    writer.abandon()
    recording = read_session_bytes(data, compressed=True)
    assert sum(len(record.model_dump_json()) for record in records) > 5 * 65536
    assert recording.records == records and recording.footer is None and recording.integrity == "unterminated"


def _one_byte_at_a_time(data):
    """What zlib yields from the start of a stream: the plain way, to compare the reader's way with."""
    inflater, text = zlib.decompressobj(wbits=31), []
    for at in range(len(data)):
        text.append(inflater.decompress(data[at:at + 1]))
    return b"".join(text)


def test_every_cut_of_a_stream_gives_all_the_text_zlib_can_give():
    """Long repeats pack tightly, so the reader's limited steps often end with text still inside zlib."""
    packer = zlib.compressobj(wbits=31)
    data = packer.compress(b"line\n" * 40000) + packer.flush(zlib.Z_SYNC_FLUSH) + packer.compress(b"x" * 90000)
    data += packer.flush()
    assert len(data) < 2000
    held_back = 0
    for cut in range(len(data) + 1):
        text, fault = _inflate(data[:cut])
        assert text == _one_byte_at_a_time(data[:cut]), cut
        assert fault == ("cut" if cut < len(data) else None), cut
        # The reader's own way, up to its last step: does zlib still hold text then?
        inflater, pending = zlib.decompressobj(wbits=31), data[:cut]
        while pending and not inflater.eof:
            inflater.decompress(pending, 8192)
            pending = inflater.unconsumed_tail
        held_back += bool(not inflater.eof and inflater.flush())
    assert held_back > 10, "the cuts must include some that leave text inside zlib after the last step"


@pytest.fixture
def flushed(profile, tmp_path):
    """The bytes of a compressed session up to a flush, as a crash leaves them, and their records."""
    session, records = _session(profile)
    path = tmp_path / "flushed.jsonl.gz"
    writer = SessionWriter(path, session.header())
    for record in records[:2 * F]:
        writer.write(record)
    data = path.read_bytes()
    writer.abandon()
    assert read_session_bytes(data, compressed=True).records == records[:2 * F]
    return data, records[:2 * F]


@pytest.mark.parametrize("zeros", [1, 7, 4096, 70000])
def test_zero_bytes_at_the_end_are_a_cut_file_not_a_damaged_one(flushed, closed, zeros):
    """Some file systems leave a file that ends in zero bytes after a power loss."""
    data, records = flushed
    recording = read_session_bytes(data + bytes(zeros), compressed=True)
    assert recording.integrity == "unterminated" and recording.records == records
    assert any("zero bytes" in note for note in recording.notes)

    data, records = closed
    start = len(data) // 3
    after_a_zero = {at + 1 for at in range(start, len(data) - 1) if data[at] == 0}
    assert after_a_zero, "every flush marker starts with zero bytes"
    for cut in sorted({*range(start, len(data), 53), *after_a_zero}):  # most of these cuts are inside a block
        if not any(data[cut:]):
            continue  # only zero bytes were cut off: with zeros back on, this is the whole file
        padded = read_session_bytes(data[:cut] + bytes(zeros), compressed=True)
        assert padded.integrity == "unterminated", cut
        kept = len(padded.records)
        assert padded.records == records[:kept], cut
        # Compare with the complete record lines zlib yields from the cut file itself.
        lines = _one_byte_at_a_time(data[:cut]).split(b"\n")[1:-1]
        complete = len(lines) - bool(lines and lines[-1].startswith(b'{"record":"footer"'))
        if data[cut - 1]:
            assert kept == complete, cut
        else:  # zero bytes of the stream itself go with the padding: the end of an unfinished flush
            assert complete - 3 <= kept <= complete, cut


def test_zero_bytes_at_the_end_of_an_uncompressed_file_are_a_cut_file(profile, tmp_path):
    session, records = _session(profile)
    path = tmp_path / "s.jsonl"
    writer = SessionWriter(path, session.header())
    for record in records[:F]:
        writer.write(record)
    data = path.read_bytes()
    writer.abandon()
    recording = read_session_bytes(data + bytes(4096))
    assert recording.integrity == "unterminated" and recording.records == records[:F]


def test_a_header_followed_by_zero_bytes_is_still_a_session(profile, tmp_path):
    session, _ = _session(profile)
    path = tmp_path / "s.jsonl.gz"
    writer = SessionWriter(path, session.header())
    data = path.read_bytes()
    writer.abandon()
    recording = read_session_bytes(data + bytes(4096), compressed=True)
    assert recording.header == session.header() and recording.records == []
    assert recording.integrity == "unterminated"


def test_damage_after_good_text_keeps_all_of_the_good_text(flushed):
    data, records = flushed
    # After a flush the stream is on a byte boundary, where these bytes cannot start a block.
    recording = read_session_bytes(data + bytes(64) + b"\xff" * 16, compressed=True)
    assert recording.integrity == "corrupt" and recording.records == records
    assert any("damaged" in note for note in recording.notes)


def test_damaged_compressed_data_is_corrupt_and_never_an_error(closed):
    data, records = closed
    outcomes = []
    for at in range(20, len(data) - 8, 97):
        damaged = data[:at] + bytes(b ^ 0xFF for b in data[at:at + 8]) + data[at + 8:]
        try:
            outcomes.append(read_session_bytes(damaged, compressed=True).integrity)
        except ValueError as error:  # the damage is in or before the header
            assert "no complete header line" in str(error) or "header" in str(error).lower(), at
            outcomes.append("no header")
    assert "verified" not in outcomes
    assert outcomes.count("corrupt") > len(outcomes) // 2

    wrong_checksum = data[:-8] + bytes(b ^ 0xFF for b in data[-8:-4]) + data[-4:]
    recording = read_session_bytes(wrong_checksum, compressed=True)
    assert recording.integrity == "corrupt" and recording.records == records and recording.footer is not None
    assert any("damaged" in note for note in recording.notes)


def test_bytes_after_the_compressed_stream_are_corrupt(closed):
    data, records = closed
    recording = read_session_bytes(data + b"extra", compressed=True)
    assert recording.integrity == "corrupt" and recording.records == records
    assert any("bytes follow" in note for note in recording.notes)


def test_bytes_that_are_not_gzip_are_still_refused(tmp_path):
    with pytest.raises(ValueError, match="no complete header line"):
        read_session_bytes(b"this is not a session", compressed=True)
    with pytest.raises(ValueError, match="no complete header line"):
        read_session_bytes(b"", compressed=True)


def test_a_flush_on_request_reaches_the_file_and_a_failed_one_is_a_failed_recording(profile, tmp_path, fsyncs):
    session, records = _session(profile)
    path = tmp_path / "s.jsonl.gz"
    writer = SessionWriter(path, session.header())
    plain = [record for record in records if not isinstance(record, SessionEvent)]
    for record in plain[:5]:
        writer.write(record)
    assert read_session(path).records == []
    writer._wait_for_sync()
    before = fsyncs["calls"]
    writer.flush()
    assert read_session(path).records == plain[:5] and fsyncs["calls"] == before
    writer.flush(sync=True)
    assert fsyncs["calls"] == before + 1

    fsyncs["fail"] = True
    with pytest.raises(RecordingFailed, match="No space left"):
        writer.flush(sync=True)
    assert writer.failed
    for call in (writer.flush, lambda: writer.write(plain[5]), writer.close):
        with pytest.raises(RecordingFailed):
            call()
    assert writer._raw.closed
    with pytest.raises(RuntimeError, match="already closed"):
        writer.flush()


def test_a_flush_on_a_callers_stream_never_syncs(profile, fsyncs):
    session, records = _session(profile)
    stream = _Stream()
    writer = SessionWriter.to_stream(stream, session.header())
    writer.write(records[0])
    writer.flush(sync=True)
    assert stream.flushes == 1 and fsyncs["calls"] == 0
    writer.close()
    assert read_session_bytes(stream.getvalue()).integrity == "verified"
