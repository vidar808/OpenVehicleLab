"""B04: raw session recording format.

A session file is JSON Lines (optionally gzip-compressed with a fixed
mtime so identical sessions produce identical bytes):

    header        session identity, provenance, privacy declaration
    exchange*     every transport transaction, success or failure
    measurement*  normalized values derived from those exchanges
    battery_sweep*
    event*        connection, epoch and freshness transitions
    footer        record count and SHA-256 of every preceding line

A missing footer means the recorder did not close cleanly (crash, power
loss, disk full). The reader still returns the complete lines it can read
and reports the file as unterminated rather than failing. Such a file has
no hash to check its lines against. Damage that neither zlib nor the line
parser notices can therefore read as unterminated, with wrong records.

What reaches the file while a session is still open:

- A writer that owns its file hands its output to the operating system
  after the header, after every ``FLUSH_LINES`` further lines and after
  every event record. For a compressed file a flush ends a deflate block,
  so the lines can be read back. A killed process therefore loses fewer
  than ``FLUSH_LINES`` lines, and nothing up to the latest event.
- The flush after the header and every ``SYNC_FLUSHES``-th regular flush
  after it also ask the operating system to put the file on the disk. That
  can take seconds on a slow or busy drive, so a thread of its own waits for
  it and the caller, which reads the vehicle, does not. A request that comes
  due while one is still running starts with the first flush after that.
  A power loss can therefore cost ``FLUSH_LINES * SYNC_FLUSHES`` lines plus
  those written while a request runs. If a request had to wait, it can cost
  the lines written during both requests plus up to ``FLUSH_LINES`` more.
  When no thread can be started, the request stays due. A request that
  failed makes the next write, flush or close fail. Closing and
  ``flush(sync=True)`` do wait for the disk, abandoning a file does not.
  What the end of the file looks like then is up to the file system. The
  reader takes a file that stops early as cut short, also when only zero
  bytes follow the place where it stops. It calls damage that it notices
  corrupt. The folder entry of a new file is not synced.
- The bounds count lines, not seconds, so identical sessions still produce
  identical bytes. While no record arrives, the lines since the last flush
  stay in memory. A caller that knows a session is idle can call ``flush``
  from the thread that writes. The writer has no lock of its own.
- A writer on a caller's stream (``to_stream``) never flushes between
  records and never syncs. The caller owns the stream.
- A writer reports a failure when it cannot confirm that the file is whole
  and on the disk. The reader judges a file by its bytes alone. So a file
  whose close failed at the last step can still read as verified.
- A file whose first write fails is kept, as every recording is. It reads
  as an unterminated session without records, or not at all.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import threading
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from toyotascan.contracts import (
    BatterySweep,
    DtcReport,
    Exchange,
    Finding,
    IdentityReport,
    Measurement,
    MonitorStatusReport,
    SessionEvent,
    SourceMode,
    SupportedPidReport,
)

FORMAT_NAME = "toyotascan.session"


class RecordingFailed(Exception):
    """The session file could not be written (e.g. disk full)."""

FORMAT_VERSION = 1

FLUSH_LINES = 32  # lines between flushes of a writer that owns its file
SYNC_FLUSHES = 8  # flushes between requests to put the file on the disk


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AdapterInfo(_Frozen):
    kind: str
    identity: str | None = None
    firmware: str | None = None
    firmware_hash: str | None = None


class SimulatorInfo(_Frozen):
    scenario: str
    seed: int
    version: str


class VehicleInfo(_Frozen):
    pseudonym: str
    vin: str | None = Field(default=None, description="Full VIN; private local records only")
    synthetic: bool


class PrivacyInfo(_Frozen):
    contains_vin: bool
    contains_location: bool = False
    redacted: bool = False


class SessionHeader(_Frozen):
    record: Literal["header"] = "header"
    format: Literal["toyotascan.session"] = FORMAT_NAME
    format_version: Literal[1] = FORMAT_VERSION
    session_id: str
    source_mode: SourceMode
    created_utc: str
    wall_clock_origin_utc: str
    profile_id: str
    profile_version: str
    profile_hash: str
    decoder_version: str
    adapter: AdapterInfo
    simulator: SimulatorInfo | None = None
    vehicle: VehicleInfo
    privacy: PrivacyInfo

    @model_validator(mode="after")
    def _privacy_consistent(self) -> SessionHeader:
        if (self.vehicle.vin is not None) != self.privacy.contains_vin:
            raise ValueError("privacy.contains_vin must match whether vehicle.vin is present")
        if self.privacy.redacted and self.privacy.contains_vin:
            raise ValueError("a redacted session cannot contain a VIN")
        if self.source_mode is SourceMode.SIMULATION and (self.simulator is None or not self.vehicle.synthetic):
            raise ValueError("simulation sessions need simulator info and a synthetic vehicle")
        if self.source_mode is SourceMode.REPLAY:
            raise ValueError("a recording stores the acquiring mode; replay does not record new sessions")
        return self


class SessionFooter(_Frozen):
    record: Literal["footer"] = "footer"
    records: int = Field(ge=1, description="Lines before the footer, header included")
    sha256: str
    ended_cleanly: bool
    end_reason: str
    identifiers_recorded: tuple[Literal["vin"], ...] = Field(
        default=(), description="Private identifiers that appeared in records after the header was written"
    )


BodyRecord = Union[
    Exchange,
    Measurement,
    BatterySweep,
    SessionEvent,
    DtcReport,
    SupportedPidReport,
    IdentityReport,
    MonitorStatusReport,
    Finding,
]
_body_adapter: TypeAdapter[BodyRecord] = TypeAdapter(
    Annotated[BodyRecord, Field(discriminator="record")]
)


def _dump(model: BaseModel) -> bytes:
    return (model.model_dump_json() + "\n").encode("utf-8")




REDACTED = "[redacted]"


class SessionWriter:
    """Append-only writer. Use as a context manager.

    ``flush_lines`` is the number of lines between flushes (see the module
    text). ``None`` turns periodic flushing off. Then nothing is promised to
    reach the file before it is closed, and a compressed file is written as
    one deflate stream, as it was before periodic flushing existed.
    """

    def __init__(self, path: str | os.PathLike, header: SessionHeader, *, flush_lines: int | None = FLUSH_LINES):
        if flush_lines is not None and (isinstance(flush_lines, bool) or not isinstance(flush_lines, int)
                                        or flush_lines < 1):
            raise ValueError("flush_lines must be a positive whole number or None")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._raw: IO[bytes] = open(self.path, "xb")  # never overwrite an existing session
        self._fh: IO[bytes] = (
            gzip.GzipFile(filename="", mode="wb", fileobj=self._raw, mtime=0)  # type: ignore[assignment]
            if self.path.suffix == ".gz"
            else self._raw
        )
        self._hash = hashlib.sha256()
        self._count = 0
        self._closed = False
        self._identifiers: set[str] = set()
        self.failed: str | None = None
        self._flush_lines = flush_lines
        self._flushes = 0
        self._sync_due = False
        self._syncing: threading.Thread | None = None
        self._sync_errors: list[OSError] = []
        try:
            self._write_line(_dump(header))
        except OSError:
            self.abandon()  # release the new file when its first write fails; the file itself is kept
            raise

    @classmethod
    def to_stream(cls, fh: IO[bytes], header: SessionHeader) -> SessionWriter:
        """Write an uncompressed session to an open binary stream (exports)."""
        self = cls.__new__(cls)
        self.path = None
        self._raw = fh
        self._fh = fh
        self._hash = hashlib.sha256()
        self._count = 0
        self._closed = False
        self._identifiers = set()
        self.failed = None
        self._flush_lines = None  # the caller owns the stream and its flushing
        self._flushes = 0
        self._sync_due = False
        self._syncing = None
        self._sync_errors = []
        self._write_line(_dump(header))
        return self

    def _write_line(self, line: bytes) -> None:
        self._fh.write(line)
        self._hash.update(line)
        self._count += 1
        if self._flush_due():  # after the header, then after every flush_lines lines
            self._sync_due |= self._flushes % SYNC_FLUSHES == 0
            self._flushes += 1
            self._flush(sync=False)

    def _flush_due(self) -> bool:
        """Whether the line just written is one that gets a regular flush."""
        return self._flush_lines is not None and (self._count - 1) % self._flush_lines == 0

    def _sync_in_background(self) -> None:
        """Start the due request to put the file on the disk, unless one is still running."""
        if not self._sync_due or (self._syncing is not None and self._syncing.is_alive()):
            return
        # The thread gets a descriptor of its own. So it never keeps the file of this
        # writer open, and nothing it does depends on when the writer closes the file.
        try:
            own = os.dup(self._raw.fileno())
        except OSError:  # no descriptor left: still due, and closing syncs in any case
            return
        thread = threading.Thread(target=self._sync, args=(own, self._sync_errors), name="recording-sync", daemon=True)
        try:
            thread.start()
        except RuntimeError:  # the same for a system that has no thread left
            os.close(own)
            return
        self._syncing, self._sync_due = thread, False

    @staticmethod
    def _sync(own: int, errors: list[OSError]) -> None:
        try:
            os.fsync(own)
        except OSError as e:
            errors.append(e)
        except Exception as e:  # nobody sees an error that ends a thread
            errors.append(OSError(f"{type(e).__name__}: {e}"))
        finally:
            os.close(own)

    def _wait_for_sync(self) -> None:
        if self._syncing is not None:
            self._syncing.join()
            self._syncing = None

    def _require_open(self) -> None:
        if self._closed:
            raise RuntimeError("session already closed")
        if self._sync_errors and not self.failed:  # the system reports a lost write once, so it is kept here
            self.failed = f"{type(self._sync_errors[0]).__name__}: {self._sync_errors[0]}"
        if self.failed:
            raise RecordingFailed(self.failed)

    def write(self, record: BodyRecord) -> None:
        self._require_open()
        if isinstance(record, IdentityReport) and record.kind == "vin" and any(
                v != REDACTED for v in record.values):
            self._identifiers.add("vin")
        line = _dump(record)
        try:
            self._write_line(line)
            # An event marks a change such as a lost connection. No record may follow it for a long time.
            if isinstance(record, SessionEvent) and self._flush_lines is not None and not self._flush_due():
                self._flush(sync=False)
        except OSError as e:
            self.failed = f"{type(e).__name__}: {e}"
            raise RecordingFailed(self.failed) from e

    def flush(self, *, sync: bool = False) -> None:
        """Hand everything written so far to the operating system, in a form
        the reader can read back. With ``sync``, also ask for it to be put on
        the disk; a writer on a caller's stream leaves that to the caller.

        A flush changes the compressed bytes, not the lines. A flush that
        fails is a failed recording, as a failed write is. Call it from the
        thread that writes, or under the lock that guards the writes."""
        self._require_open()
        try:
            self._flush(sync)
        except OSError as e:
            self.failed = f"{type(e).__name__}: {e}"
            raise RecordingFailed(self.failed) from e

    def _flush(self, sync: bool) -> None:
        self._fh.flush()  # gzip: ends the deflate block, then flushes the file under it
        if not sync or self.path is None:
            self._sync_in_background()
            return
        self._wait_for_sync()
        if self._sync_errors:
            raise self._sync_errors[0]
        os.fsync(self._raw.fileno())
        self._sync_due = False

    def close(self, end_reason: str = "stopped", ended_cleanly: bool = True) -> SessionFooter:
        if self._closed:
            raise RuntimeError("session already closed")
        reported = self.failed
        self._wait_for_sync()
        try:
            self._require_open()
        except RecordingFailed:
            # Never claim a clean end for a file whose writes failed.
            self.abandon()
            if not reported:  # first seen here: an OSError, as for the other failures of a close
                raise self._sync_errors[0] from None
            raise
        footer = SessionFooter(records=self._count, sha256=self._hash.hexdigest(), ended_cleanly=ended_cleanly,
                               end_reason=end_reason, identifiers_recorded=tuple(sorted(self._identifiers)))
        try:
            self._fh.write(_dump(footer))
            self._finish(sync=True)
        except OSError as e:
            # The writer cannot confirm the footer is on the disk. Release the file and
            # pass the error on unchanged, as callers of close() expect an OSError.
            self.failed = f"{type(e).__name__}: {e}"
            self.abandon()
            raise
        return footer

    def _finish(self, sync: bool) -> None:
        if self._fh is not self._raw:
            self._fh.close()  # writes the gzip trailer; leaves the raw file open
        self._raw.flush()
        if self.path is None:  # caller owns the stream
            self._closed = True
            return
        if sync:
            os.fsync(self._raw.fileno())
        self._raw.close()
        self._closed = True

    def abandon(self) -> None:
        """Stop without adding a footer (crash simulation, or after a failed write).

        Never raises, and always releases a file this writer opened, also when
        a close stopped halfway. It still hands buffered lines to the file, so
        a footer that a failed close had already written can reach it."""
        if self._closed:
            return
        for step in (self._fh.flush, lambda: self._finish(sync=False)):
            try:
                step()
            except (OSError, ValueError):  # ValueError: already closed by a failed close
                pass
        if self.path is not None:
            try:
                self._raw.close()
            except (OSError, ValueError):
                pass
        self._closed = True

    def __enter__(self) -> SessionWriter:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._closed:
            return
        if self.failed:
            self.abandon()
        elif exc_type is None:
            self.close()
        else:
            self.close(end_reason=f"error: {exc_type.__name__}", ended_cleanly=False)


Integrity = Literal["verified", "unterminated", "hash_mismatch", "corrupt"]


@dataclass
class SessionRecording:
    header: SessionHeader
    records: list[BodyRecord] = field(default_factory=list)
    footer: SessionFooter | None = None
    integrity: Integrity = "unterminated"
    notes: list[str] = field(default_factory=list)

    def of_type(self, cls: type) -> list:
        return [r for r in self.records if isinstance(r, cls)]

    @property
    def contains_vin(self) -> bool:
        footer_vin = self.footer is not None and "vin" in self.footer.identifiers_recorded
        recorded_vin = any(isinstance(r, IdentityReport) and r.kind == "vin" and any(v != REDACTED for v in r.values)
                           for r in self.records)
        return self.header.privacy.contains_vin or footer_vin or recorded_vin


_GZIP_NOTES = {
    "damaged": "compressed data is damaged: records near the damage may be missing or wrong",
    "trailing": "bytes follow the end of the compressed stream",
}
_GzipFault = Literal["cut", "zero_tail", "damaged", "trailing"]


def _inflate(data: bytes) -> tuple[bytes, _GzipFault | None]:
    """All text zlib yields from one gzip stream, and how the stream ends."""
    step = 8192
    out = io.BytesIO()
    inflater = zlib.decompressobj(wbits=31)  # 31: expect a gzip header and trailer
    fed = 0
    while fed < len(data) and not inflater.eof:
        piece = data[fed:fed + step]
        before = inflater.copy()
        try:
            text, pending = [], piece
            while pending and not inflater.eof:
                text.append(inflater.decompress(pending, step))
                pending = inflater.unconsumed_tail
        except zlib.error:
            # zlib discards the output of a call that fails. Take the piece again
            # one byte at a time, to keep all text that precedes the failure.
            for at in range(len(piece)):
                try:
                    out.write(before.decompress(piece[at:at + 1]))
                except zlib.error:
                    break
            return out.getvalue(), "damaged"
        out.write(b"".join(text))
        fed += len(piece)
    if not inflater.eof:
        try:
            out.write(inflater.flush())  # text zlib decoded and still holds, as the steps limit its output
        except zlib.error:
            return out.getvalue(), "damaged"
        return out.getvalue(), "cut"
    # A whole stream. This is reached only for a file that gzip.decompress refused.
    return out.getvalue(), "trailing" if inflater.unused_data or fed < len(data) else None


def _recover_gzip(data: bytes) -> tuple[bytes, _GzipFault | None]:
    """Everything that decompresses from a gzip stream ``gzip.decompress`` refused,
    and what is wrong with the stream.

    ``gzip.GzipFile.read`` drops the text of its last read when a stream ends
    early, up to all of a short file, so zlib is used directly.

    - ``"cut"``: the stream stops early and nothing wrong was found before
      that. A crashed recorder leaves its file like this.
    - ``"zero_tail"``: the same, with the zero bytes at the end left out. Some
      file systems leave such an end after a power loss, and zlib would read
      the zeros as text. A stream can end in a zero byte of its own. Leaving
      that out costs at most the end of a flush that did not reach the file
      whole. So this is also reported for a plain cut that happens to end
      in a zero byte, and for a whole stream whose last bytes, the length
      field, are wrong and end in zero bytes.
    - ``"damaged"``: zlib met bytes that cannot be a stream. It notices damage
      at or after the place where it is, so the last text may be wrong.
    - ``"trailing"``: a whole stream followed by bytes that ``gzip.decompress``
      refuses. It accepts zero bytes and further whole streams there.
    """
    kept = data.rstrip(b"\x00")
    text, fault = _inflate(kept)
    if fault == "cut" and len(kept) < len(data):
        fault = "zero_tail"
    return text, fault


def read_session(path: str | os.PathLike) -> SessionRecording:
    path = Path(path)
    return read_session_bytes(path.read_bytes(), compressed=path.suffix == ".gz", source=str(path))


def read_session_bytes(data: bytes, *, compressed: bool = False, source: str = "<bytes>") -> SessionRecording:
    """Parse one captured byte snapshot, so its external hash and records agree."""
    fault = None
    if compressed:
        try:
            data = gzip.decompress(data)
        except (EOFError, gzip.BadGzipFile, OSError, zlib.error):
            data, fault = _recover_gzip(data)

    lines = data.split(b"\n")
    trailing = lines.pop()  # b"" when the file ended with a newline
    if not lines:
        raise ValueError(f"{source}: no complete header line")

    digest = hashlib.sha256()
    header = SessionHeader.model_validate_json(lines[0])
    digest.update(lines[0] + b"\n")
    rec = SessionRecording(header=header)
    corrupt_lines = 0
    after_footer = False
    for i, line in enumerate(lines[1:], start=2):
        try:
            obj = json.loads(line)
            if obj.get("record") == "footer":
                rec.footer = SessionFooter.model_validate(obj)
                if i != len(lines):
                    rec.notes.append("records found after footer")
                    after_footer = True
                break
            rec.records.append(_body_adapter.validate_python(obj))
        except (ValueError, ValidationError) as exc:
            corrupt_lines += 1
            if corrupt_lines <= 5:
                rec.notes.append(f"line {i}: unreadable record skipped ({type(exc).__name__})")
        digest.update(line + b"\n")

    if trailing:
        rec.notes.append(f"discarded partial final line ({len(trailing)} bytes)")
        after_footer = after_footer or rec.footer is not None
    if corrupt_lines or after_footer:
        # Bytes after a footer mean the file was modified after it was closed.
        rec.integrity = "corrupt"
        rec.notes.append(f"{corrupt_lines} unreadable record(s)")
    elif rec.footer is None:
        rec.integrity = "unterminated"
        rec.notes.append("no footer: recorder did not close cleanly")
    elif rec.footer.sha256 != digest.hexdigest() or rec.footer.records != 1 + len(rec.records):
        rec.integrity = "hash_mismatch"
    elif not rec.footer.ended_cleanly:
        # Hash intact (nothing altered), but the recorder stopped on an error.
        rec.integrity = "unterminated"
        rec.notes.append(f"recorder ended on an error: {rec.footer.end_reason}")
    else:
        rec.integrity = "verified"
    if fault in _GZIP_NOTES:
        # The compressed bytes themselves are wrong, whatever the lines inside say.
        rec.integrity = "corrupt"
        rec.notes.append(_GZIP_NOTES[fault])
    elif fault is not None:
        if fault == "zero_tail":
            rec.notes.append("zero bytes at the end of the file were ignored")
        if rec.integrity == "verified":
            # Every line and the footer are there, but the file stops inside its last few bytes.
            rec.integrity = "unterminated"
            rec.notes.append("compressed stream stops before its end marker: recorder did not close cleanly")
    return rec
