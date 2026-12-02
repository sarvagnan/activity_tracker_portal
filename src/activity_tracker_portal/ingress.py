"""Thin HTTP adapters over the published Portal modules.

All writers, including future CLI intents and accept-* routes, must use
PortalWriter.run for the entire governed call. Its store is exposed for
independent read snapshots only; writing directly bypasses serialization.
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import secrets
import threading
import time
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from os import PathLike
from pathlib import Path
from typing import TypeVar

import uvicorn
from fastapi import FastAPI, Request, Response

from activity_tracker_portal import (
    accept_capability_acknowledgement,
    accept_ingest_batch,
    accept_sync_checkpoint,
    accept_sync_completion,
    ingest_protocol,
    operational_store,
    sender_installation,
)
from activity_tracker_portal.operational_store import OperationalStore

T = TypeVar("T")
ENROLLMENT_BODY_LIMIT = 4096
# Control messages are not bound by max_message_bytes. Oversized Ingest
# Batches should reach accept-ingest-batch for a visible
# uncompressed-byte-limit-exceeded Delivery Block instead of an empty 413.
DELIVERY_BODY_FLOOR = 1_048_576
RETRYABLE_BODY = ingest_protocol.encode_message(
    {
        "wire_version": 1,
        "kind": "retryable-failure",
        "reason": "temporarily-unavailable",
    }
)


@dataclass(frozen=True)
class PortalSettings:
    """Required JSON settings, with capability fields under ``capabilities``.

    Paths are interpreted relative to the process working directory. No
    policy value (reserve, versions, or limits) has an implicit default.
    """

    store_path: Path
    reserve_bytes: int
    portal_url: str
    host: str
    port: int
    capabilities: sender_installation.Capabilities

    @classmethod
    def from_file(cls, path: str | PathLike[str]) -> PortalSettings:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if type(data) is not dict or set(data) != {
                "store_path",
                "reserve_bytes",
                "portal_url",
                "host",
                "port",
                "capabilities",
            }:
                raise ValueError
            if (
                type(data["store_path"]) is not str
                or not data["store_path"]
                or "\x00" in data["store_path"]
            ):
                raise ValueError
            if type(data["reserve_bytes"]) is not int or data["reserve_bytes"] < 0:
                raise ValueError
            if (
                type(data["host"]) is not str
                or not data["host"]
                or any(char.isspace() or char == "\x00" for char in data["host"])
            ):
                raise ValueError
            if type(data["port"]) is not int or not 1 <= data["port"] <= 65535:
                raise ValueError
            content = data["capabilities"]
            if type(content) is not dict or set(content) != {
                "wire_versions",
                "projection_schemas",
                "max_record_count",
                "max_message_bytes",
            }:
                raise ValueError
            # The published protocol owns URL, schema, version, and limit validity.
            ingest_protocol.encode_message(
                {
                    "wire_version": 1,
                    "kind": "enrollment-offer",
                    "enrollment_code": "AAAAAAAAAAAAAAAA",
                    "portal_url": data["portal_url"],
                    "expires_at": "2000-01-01T00:00:00.000Z",
                }
            )
            ingest_protocol.encode_message(
                {
                    "wire_version": 1,
                    "kind": "capability-advertisement",
                    "generation": 1,
                    **content,
                }
            )
            capabilities = sender_installation.Capabilities(
                wire_versions=tuple(content["wire_versions"]),
                projection_schemas=tuple(
                    (schema["record_type"], tuple(schema["versions"]))
                    for schema in content["projection_schemas"]
                ),
                max_record_count=content["max_record_count"],
                max_message_bytes=content["max_message_bytes"],
            )
            return cls(
                Path(data["store_path"]),
                data["reserve_bytes"],
                data["portal_url"],
                data["host"],
                data["port"],
                capabilities,
            )
        except (
            OSError,
            UnicodeError,
            ValueError,
            TypeError,
            KeyError,
            ingest_protocol.ProtocolRefusal,
        ):
            # Never echo config values, paths, parser excerpts, or exception text.
            raise ValueError("invalid Portal configuration") from None


class PortalWriterBusy(RuntimeError):
    """Another process already owns this store's ingress or worker role."""

    failure = "portal-writer-already-running"

    def __init__(self) -> None:
        super().__init__(self.failure)


@contextmanager
def _store_write_lock(lock_file, timeout: float = 5.0):
    """Bound cooperative process-lock waits by SQLite's default busy timeout."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise operational_store.StoreRetryable("store-busy") from None
            time.sleep(min(0.01, remaining))
    try:
        yield
    finally:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


class _SerializedStore:
    """Serialize individual store mutations, leaving governed computation unlocked."""

    def __init__(self, store: OperationalStore, lock_file) -> None:
        self._store = store
        self._lock_file = lock_file

    def __getattr__(self, name):
        attribute = getattr(self._store, name)
        if name in {"read", "settings"} or not callable(attribute):
            return attribute

        def call(*args, **kwargs):
            with _store_write_lock(self._lock_file):
                return attribute(*args, **kwargs)

        return call


class PortalWriter:
    """One serialized role with process exclusion and a thread-owned store.

    SQLite connections are thread-affine. A dedicated thread opens, writes,
    and closes the store. A thread lock encloses each complete governed call
    within this process. Ingress and worker have separate lifetime singleton
    locks and share a bounded process lock around each individual store
    mutation, never around computation or a batch. Readers can use store.read()
    on other threads. Lock files stay on disk: unlinking them would split
    ownership between different inodes. Every writing entry point cooperates.
    """

    def __init__(
        self, store_path: str | PathLike[str], *, reserve_bytes: int, role: str = "ingress"
    ) -> None:
        if role not in {"ingress", "worker"}:
            raise ValueError("invalid writer role")
        self._lock = threading.Lock()
        self._closed = False
        path = Path(store_path).resolve()
        suffix = "writer-lock" if role == "ingress" else "worker-lock"
        self._lock_file = Path(f"{path}.{suffix}").open("a+b")  # noqa: SIM115  # The writer owns this lock file until teardown or initialization cleanup.
        self._write_lock_file = None
        try:
            try:
                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise PortalWriterBusy() from None
            self._write_lock_file = Path(f"{path}.store-write-lock").open("a+b")  # noqa: SIM115  # The writer owns this lock file until teardown or initialization cleanup.
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="portal-writer")
            try:

                def open_serialized():
                    with _store_write_lock(self._write_lock_file):
                        return operational_store.open_store(path, reserve_bytes=reserve_bytes)

                self.store = self._executor.submit(open_serialized).result()
                self._serialized_store = _SerializedStore(self.store, self._write_lock_file)
            except BaseException:
                self._executor.shutdown(wait=True)
                raise
        except BaseException:
            if self._write_lock_file is not None:
                self._write_lock_file.close()
            self._lock_file.close()
            raise

    def run(self, operation: Callable[[OperationalStore], T]) -> T:
        """Run a whole governed operation, including its checks, without interleaving."""
        with self._lock:
            if self._closed:
                raise RuntimeError("portal-writer-closed")
            return self._executor.submit(operation, self._serialized_store).result()  # ty: ignore[invalid-argument-type]  # The serialized proxy delegates the OperationalStore interface without changing ownership.

    def close(self) -> None:
        """Wait for any active operation, close on its owning thread, and release flock."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._executor.submit(self.store.close).result()
            finally:
                try:
                    self._executor.shutdown(wait=True)
                finally:
                    self._write_lock_file.close()  # ty: ignore[missing-union-attribute]  # Successful writer initialization owns both lock files until teardown.
                    self._lock_file.close()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)  # noqa: UP017  # Preserve the published timezone binding and attribute lookup.


def create_app(
    settings: PortalSettings,
    *,
    clock: Callable[[], datetime] = _utc_now,
    random_bytes: Callable[[int], bytes] = secrets.token_bytes,
) -> FastAPI:
    """Create the one-process ingress; future mutation routes share state.writer."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        writer = PortalWriter(settings.store_path, reserve_bytes=settings.reserve_bytes)
        try:
            app.state.writer = writer
            await asyncio.to_thread(
                writer.run,
                lambda store: sender_installation.honor_capabilities(
                    store, settings.capabilities, clock()
                ),
            )
            yield
        finally:
            writer.close()

    app = FastAPI(lifespan=lifespan)
    app.state.settings = settings
    app.state.clock = clock
    app.state.random_bytes = random_bytes

    @app.post("/v1/enrollment-confirmation")
    async def enrollment_confirmation(request: Request) -> Response:
        # Bound the streamed body before looking up or using the writer.
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > ENROLLMENT_BODY_LIMIT:
                return Response(content=b"", status_code=413)
            body.extend(chunk)
        data = bytes(body)
        result = await asyncio.to_thread(
            request.app.state.writer.run,
            lambda store: sender_installation.answer_enrollment_confirmation(store, data, clock()),
        )
        if result.outcome == "refused":
            return Response(content=b"", status_code=409)
        return Response(
            content=result.body,
            status_code=200 if result.outcome == "pending" else 503,
            media_type="application/json",
        )

    @app.post("/v1/outbox-messages")
    async def outbox_messages(request: Request) -> Response:
        # Older generations remain usable until acknowledged past. Bound the
        # transport before entering the writer, using an independent snapshot.
        def body_limit() -> int:
            with request.app.state.writer.store.read() as view:
                return max(
                    [DELIVERY_BODY_FLOOR, settings.capabilities.max_message_bytes]
                    + [
                        ingest_protocol.decode_message(item.advertisement)["max_message_bytes"]
                        for item in view.honored_generations()
                    ]
                )

        try:
            limit = await asyncio.to_thread(body_limit)
        except operational_store.StoreRetryable:
            return Response(content=RETRYABLE_BODY, status_code=503, media_type="application/json")

        encodings = request.headers.getlist("content-encoding")
        encoding = encodings[0].strip().lower() if len(encodings) == 1 else "identity"
        if len(encodings) > 1 or encoding not in ("identity", "gzip"):
            return Response(content=b"", status_code=415)
        # Deflate stored blocks need five framing bytes per 65535 input
        # bytes; gzip adds an 18-byte header/trailer. Reserve another 1 KiB
        # for optional header fields, including level-0 encoder overhead.
        transport_limit = (
            limit + 5 * ((limit + 65534) // 65535) + 18 + 1024 if encoding == "gzip" else limit
        )
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > transport_limit:
                return Response(content=b"", status_code=413)
            body.extend(chunk)
        data = bytes(body)
        if encoding == "gzip":

            def decompress() -> bytes | Response:
                decoder = zlib.decompressobj(wbits=31)
                try:
                    output = decoder.decompress(data, max_length=limit + 1)
                except zlib.error:
                    return Response(content=b"", status_code=400)
                if len(output) > limit:
                    return Response(content=b"", status_code=413)
                # eof excludes truncation; unused_data excludes both another
                # member and arbitrary trailing bytes. Preserve exact bytes.
                if not decoder.eof or decoder.unused_data:
                    return Response(content=b"", status_code=400)
                return output

            decompressed = await asyncio.to_thread(decompress)
            if isinstance(decompressed, Response):
                return decompressed
            data = decompressed

        def deliver(store: OperationalStore) -> accept_ingest_batch.DeliveryResponse:
            try:
                kind = ingest_protocol.decode_message(data)["kind"]
            except ingest_protocol.ProtocolRefusal:
                kind = None
            if kind in ("snapshot-completion", "change-completion"):
                accept = accept_sync_completion.accept_sync_completion
            elif kind == "sync-checkpoint":
                accept = accept_sync_checkpoint.accept_sync_checkpoint
            elif kind == "capability-acknowledgement":
                accept = accept_capability_acknowledgement.accept_capability_acknowledgement
            else:
                accept = accept_ingest_batch.accept_ingest_batch
            return accept(store, data, clock())

        result = await asyncio.to_thread(request.app.state.writer.run, deliver)
        return Response(
            content=result.body,
            status_code={"receipt": 200, "retryable": 503, "block": 409}[result.outcome],
            media_type="application/json",
        )

    @app.get("/v1/capabilities")
    def capabilities(request: Request) -> Response:
        try:
            body = sender_installation.current_advertisement(request.app.state.writer.store)
        except sender_installation.InstallationRefusal as refusal:
            if refusal.failure != "no-capability-generation":
                raise
            return Response(content=RETRYABLE_BODY, status_code=503, media_type="application/json")
        return Response(content=body, status_code=200, media_type="application/json")

    return app


def create_server_config(settings: PortalSettings) -> uvicorn.Config:
    """Build the single-process server without logging private request targets."""
    return uvicorn.Config(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        workers=1,
        reload=False,
        access_log=False,
    )
