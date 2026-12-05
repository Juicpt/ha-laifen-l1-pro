"""An exclusive transaction over one FL71 GATT connection."""
import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from . import protocol as p

if TYPE_CHECKING:
    from bleak import BleakClient
    from bleak.backends.characteristic import BleakGATTCharacteristic

_LOGGER = logging.getLogger(__name__)
_SHORT_SESSION_TIMEOUT = 18
_MAX_SHORT_SESSIONS = 2
type Connect = Callable[[Callable[["BleakClient"], None]], Awaitable["BleakClient"]]


class LampError(Exception):
    """Base error suitable for reporting to Home Assistant."""


class LampUnavailable(LampError):
    """The lamp or its transport is unavailable."""


class LampSessionChanged(LampUnavailable):
    """The transaction's connection ended before the next request."""


class LampTimeout(LampUnavailable):
    """A transport write or application reply timed out."""


class _ReplyTimeout(LampTimeout):
    """The write completed but the expected notification did not arrive."""


class _LinkUnavailable(LampUnavailable):
    """An acquired link lost its transport or a known FL71 characteristic."""


class _ShortSessionBudgetExhausted(LampTimeout):
    """The transaction has no time or allowance to prepare another connection."""


class LampReleaseError(LampError):
    """The adapter still owns a connection after bounded cleanup."""


class UnsupportedLamp(LampError):
    """The device does not identify as an FL71."""


def _transport_error(client: BleakClient | None, err: Exception, operation: str) -> LampUnavailable:
    message = f"{operation} failed ({err})"
    if client is not None:
        name = getattr(err, "dbus_error", None)
        if not client.is_connected or name == "org.bluez.Error.NotConnected" or (
            name == "org.bluez.Error.Failed" and getattr(err, "dbus_error_details", None) == "Not connected"
        ):
            return _LinkUnavailable(message)
    if isinstance(err, TimeoutError):
        return LampTimeout(f"{operation} timed out")
    return LampUnavailable(message)


@dataclass(frozen=True, slots=True)
class LampIdentity:
    name: str
    firmware: str | None


class LampClient:
    def __init__(
        self,
        address: str,
        connect: Connect,
        *,
        on_state: Callable[[p.LampState | None], None] | None = None,
        reply_timeout: float = 2.5,
        disconnect_on_idle: bool = False,
        known_lamp: bool = False,
    ) -> None:
        self.address = address.upper()
        self.state: p.LampState | None = None
        self.on_state = on_state
        self._connect = connect
        self._reply_timeout = reply_timeout
        self._disconnect_on_idle = disconnect_on_idle
        self._known_lamp = known_lamp
        self._closed = False
        self._lock = asyncio.Lock()
        self._transactions = 0
        self._client = None
        self._characteristic = None
        self._subscribed = False
        self._generation = 0
        self._transaction_generation: int | None = None
        self._short_session_deadline: float | None = None
        self._short_sessions = 0
        self._pending: tuple[int, asyncio.Future[p.Frame | None]] | None = None

    @property
    def disconnect_on_idle(self) -> bool:
        return self._disconnect_on_idle

    def _publish(self, state: p.LampState | None) -> None:
        if self.state == state:
            return
        self.state = state
        if self.on_state is not None:
            self.on_state(state)

    def _receive(self, generation: int, data: bytearray) -> None:
        if generation != self._generation:
            return
        try:
            frame = p.decode_notification(bytes(data))
            if frame.wire == p.STATUS_REPLY:
                state = p.parse_status(frame)
                if state.address != self.address:
                    return
                self._publish(state)
        except ValueError:
            _LOGGER.debug("Ignoring malformed FL71 notification")
            return
        if self._pending is not None:
            expected, future = self._pending
            if frame.wire == expected and not future.done():
                future.set_result(frame)

    def _lost(self, generation: int) -> None:
        if generation != self._generation:
            return
        self._generation += 1
        self._client = self._characteristic = None
        self._subscribed = False
        if self._pending is not None:
            future = self._pending[1]
            if not future.done():
                future.set_result(None)
        if not self.disconnect_on_idle:
            self._publish(None)

    @staticmethod
    async def _disconnect(client: BleakClient, characteristic: BleakGATTCharacteristic | None) -> None:
        if characteristic is not None and client.is_connected:
            try:
                async with asyncio.timeout(2):
                    await client.stop_notify(characteristic)
            except Exception:
                _LOGGER.debug("Stopping FL71 notifications failed", exc_info=True)
        for _ in range(2):
            if not client.is_connected:
                return
            try:
                async with asyncio.timeout(5):
                    await client.disconnect()
            except Exception:
                _LOGGER.debug("Closing FL71 connection failed", exc_info=True)

    async def _drop(self) -> None:
        client = self._client
        if client is None:
            return
        characteristic = self._characteristic if self._subscribed else None
        self._lost(self._generation)
        if not client.is_connected:
            return

        # Finish disconnecting before handing the request lock to another caller.
        cleanup = asyncio.create_task(self._disconnect(client, characteristic))
        cancelled = False
        try:
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    cancelled = True
            cleanup.result()
        finally:
            if client.is_connected:
                self._client = client

        if cancelled:
            raise asyncio.CancelledError
        if client.is_connected:
            raise LampReleaseError("could not release the previous FL71 Bluetooth connection")

    async def _open(self) -> None:
        if self._client is not None and self._characteristic is not None and self._client.is_connected:
            return
        if self._closed:
            raise LampUnavailable("the FL71 integration is no longer active")
        await self._drop()
        generation = self._generation

        def disconnected(connection):
            if self._client is connection and not connection.is_connected:
                self._lost(generation)

        client = None
        try:
            async with asyncio.timeout(18):
                client = await self._connect(disconnected)
                self._client = client
                if not client.is_connected:
                    raise _LinkUnavailable("lamp disconnected before subscription")
                char = client.services.get_characteristic(p.CHARACTERISTIC_UUID)
                if char is None and self._known_lamp:
                    raise _LinkUnavailable("FF02 characteristic unavailable on the registered FL71")
                if (
                    char is None or char.service_uuid.lower() != p.SERVICE_UUID
                    or not {"write", "notify"}.issubset(char.properties)
                ):
                    raise UnsupportedLamp("missing FF01/FF02 write/notify characteristic")
                self._characteristic = char
                # Allow the FL71 GATT server to settle on a newly opened link.
                await asyncio.sleep(0.25)
                await client.start_notify(char, lambda _, data: self._receive(generation, data))
                self._subscribed = self._client is client
        except LampError:
            await self._drop()
            raise
        except Exception as err:
            failure = _transport_error(client, err, "FL71 connection or subscription")
            await self._drop()
            raise failure from err

    async def _start_short_session(self) -> p.Frame:
        loop = asyncio.get_running_loop()
        if self._short_session_deadline is None:
            self._short_session_deadline = loop.time() + _SHORT_SESSION_TIMEOUT
        deadline = self._short_session_deadline
        if self._short_sessions >= _MAX_SHORT_SESSIONS:
            raise _ShortSessionBudgetExhausted("FL71 short-session connection allowance exhausted")

        while True:
            if loop.time() >= deadline:
                raise _ShortSessionBudgetExhausted("FL71 short-session preparation timed out")
            self._short_sessions += 1
            try:
                async with asyncio.timeout_at(deadline):
                    await self._open()
                    model = await self._exchange(p.READ_MODEL, b"", p.MODEL_REPLY)
                    self._check_model(model)
                    return model
            except (_LinkUnavailable, _ReplyTimeout):
                await self._drop()
                if self._short_sessions >= _MAX_SHORT_SESSIONS:
                    raise
            except TimeoutError as err:
                await self._drop()
                raise _ShortSessionBudgetExhausted("FL71 short-session preparation timed out") from err
            except UnsupportedLamp:
                await self._drop()
                raise

    @asynccontextmanager
    async def transaction(self, *, skip_if_busy: bool = False) -> AsyncIterator[LampClient | None]:
        # A waiter still owns its place even during the lock handoff.
        if skip_if_busy and self._transactions:
            yield None
            return
        self._transactions += 1
        try:
            async with self._lock:
                if self._closed:
                    raise LampUnavailable("the FL71 integration is no longer active")
                release = self.disconnect_on_idle
                try:
                    yield self
                except LampReleaseError:
                    release = False
                    raise
                except asyncio.CancelledError:
                    release = False
                    if self._characteristic is not None:
                        try:
                            await self._drop()
                        except LampReleaseError:
                            _LOGGER.warning("Could not release FL71 Bluetooth after cancellation")
                    raise
                finally:
                    self._transaction_generation = None
                    self._short_session_deadline = None
                    self._short_sessions = 0
                    if release:
                        await self._drop()
        finally:
            self._transactions -= 1

    async def request(
        self, wire: int, payload: bytes, expected: int, *, reconcile: bool = False,
    ) -> p.Frame:
        """Write once. Only readback of an ambiguous result can reconnect in a transaction."""
        session_changed = (
            self._transaction_generation != self._generation
            or self._client is None or not self._client.is_connected
        )
        if self._transaction_generation is not None and not reconcile and session_changed:
            raise LampSessionChanged("lamp disconnected before the next request")
        if self.disconnect_on_idle:
            if session_changed:
                try:
                    model = await self._start_short_session()
                except _ShortSessionBudgetExhausted as err:
                    if reconcile:
                        raise LampUnavailable("the schedule change could not be confirmed by the lamp") from err
                    raise
                if (wire, payload, expected) == (p.READ_MODEL, b"", p.MODEL_REPLY):
                    return model
        else:
            await self._open()
        return await self._exchange(wire, payload, expected)

    async def _exchange(self, wire: int, payload: bytes, expected: int) -> p.Frame:
        client, char = self._client, self._characteristic
        if client is None or char is None or not client.is_connected:
            raise _LinkUnavailable("lamp disconnected while subscribing")
        self._transaction_generation = self._generation
        future = asyncio.get_running_loop().create_future()
        self._pending = expected, future
        waiting_for_reply = False
        try:
            async with asyncio.timeout(6):
                await client.write_gatt_char(char, p.encode_request(wire, payload), response=True)
            waiting_for_reply = True
            async with asyncio.timeout(self._reply_timeout):
                result = await future
            if result is None:
                raise _LinkUnavailable("lamp disconnected before its reply")
            return result
        except LampError:
            raise
        except Exception as err:
            if waiting_for_reply and isinstance(err, TimeoutError):
                failure = _ReplyTimeout(f"no reply for {wire:04X}")
            else:
                failure = _transport_error(client, err, f"FL71 write {wire:04X}")
            await self._drop()
            raise failure from err
        finally:
            self._pending = None
            future.cancel()

    @staticmethod
    def _check_model(frame: p.Frame) -> None:
        if frame.payload != p.MODEL:
            raise UnsupportedLamp("device did not identify as FL71")

    async def identify(self) -> LampIdentity:
        async with self.transaction():
            self._check_model(await self.request(p.READ_MODEL, b"", p.MODEL_REPLY))
            status = p.parse_status(await self.request(p.READ_STATUS, b"", p.STATUS_REPLY))
            version = await self.request(p.READ_VERSION, b"", p.VERSION_REPLY)
            try:
                firmware = version.payload.rstrip(b"\x00").decode("utf-8")
            except UnicodeDecodeError as err:
                raise UnsupportedLamp("invalid firmware reply") from err
            if not firmware:
                raise UnsupportedLamp("empty firmware reply")
            return LampIdentity(status.name, firmware)

    async def close(self) -> None:
        self._closed = True
        async with self._lock:
            await self._drop()
