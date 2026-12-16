"""Exercise connection ownership over simulated FL71 GATT links."""
import asyncio
from datetime import time
from functools import reduce
from operator import xor
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from custom_components.laifen_l1_pro import client as transport, protocol as p
from custom_components.laifen_l1_pro.coordinator import LampCoordinator, Setting, Zone
from test_bluetooth_startup import (
    ConfigEntryError, ConfigEntryNotReady, completed_background_task, load_component, load_runtime,
)


ADDRESS = "12:34:56:78:9A:BC"


class DBusError(Exception):
    """Expose the structured error fields provided by Bleak."""

    def __init__(self, name, details):
        super().__init__(details)
        self.dbus_error = "org.bluez.Error." + name
        self.dbus_error_details = details


class SimulatedLamp:
    def __init__(self):
        self.power = False
        self.kelvin = 4000
        self.upper_on = True
        self.lower_on = True
        self.upper_pct = 40
        self.lower_pct = 30
        self.scene = 0
        self.restore_zones = None
        self.ignore_scene = False
        self.key_sound = True
        self.occupied = False
        self.reject_release = False
        self.disconnect_gate = None
        self.write_gate = None
        self.unadopted_disconnect = False
        self.links = []
        self.link_options = []
        self.connection_attempts = 0
        self.omit_replies = set()
        self.require_model_first = False
        self.require_clean_subscription = False
        self.stale_subscription = False
        self.schedule_replies = []
        self.lose_schedule_reply_at = None
        self.wrote = asyncio.Event()
        self.disconnecting = asyncio.Event()

    async def connect(self, disconnected):
        self.connection_attempts += 1
        if self.occupied:
            raise OSError("lamp is busy")
        if any(link.is_connected for link in self.links):
            raise AssertionError("another link still owns the lamp")
        options = self.link_options.pop(0) if self.link_options else {}
        link = SimulatedLink(self, disconnected, **options)
        self.links.append(link)
        if self.unadopted_disconnect:
            disconnected(SimpleNamespace(is_connected=False))
        return link

    def status(self):
        payload = bytearray(43)
        payload[:15] = b"LFFL01-P-TEST".ljust(15, b"\0")
        payload[15:21] = bytes.fromhex("123456789ABC")
        payload[21:26] = bytes((self.power, self.upper_on, self.upper_pct, self.lower_on, self.lower_pct))
        payload[26:28] = self.kelvin.to_bytes(2, "big")
        payload[41] = self.scene
        payload[42] = self.key_sound
        return bytes(payload)


class SimulatedLink:
    characteristic = SimpleNamespace(service_uuid=p.SERVICE_UUID, properties=["write", "notify"])

    def __init__(
        self, lamp, disconnected, *, characteristic=characteristic, model_reply=p.MODEL,
        write_errors=None, notify_error=None,
    ):
        self.lamp = lamp
        self.disconnected = disconnected
        self.characteristic = characteristic
        self.model_reply = model_reply
        self.write_errors = write_errors or {}
        self.notify_error = notify_error
        self.is_connected = True
        self.services = self
        self.disconnects = 0
        self.requests = []
        self.receive = None
        self.stopped_notifications = 0

    def get_characteristic(self, uuid):
        return self.characteristic if uuid == p.CHARACTERISTIC_UUID else None

    async def start_notify(self, characteristic, receive):
        if self.notify_error:
            raise self.notify_error
        self.receive = receive

    async def stop_notify(self, characteristic):
        assert characteristic is self.characteristic and self.is_connected
        self.stopped_notifications += 1

    def notify(self, wire, payload):
        frame = b"\x5a" + wire.to_bytes(2, "big") + b"\0" + len(payload).to_bytes(2, "big") + payload
        self.receive(self.characteristic, frame + bytes((reduce(xor, frame),)))

    async def write_gatt_char(self, characteristic, packet, *, response):
        assert characteristic is self.characteristic and response and self.is_connected
        wire = int.from_bytes(packet[1:3], "big")
        payload = packet[6:-1]
        self.requests.append((wire, payload))
        self.lamp.wrote.set()
        if wire in self.write_errors:
            raise self.write_errors[wire]
        if self.lamp.write_gate is not None:
            await self.lamp.write_gate.wait()
        if self.lamp.stale_subscription:
            self.lose_link()
            return
        lose_schedule_reply = self is self.lamp.links[0] and len(self.requests) == self.lamp.lose_schedule_reply_at
        if lose_schedule_reply and wire == p.READ_SCHEDULES:
            self.lose_link()
            return

        reply = wire | 0xC000
        data = b"\0"
        match wire:
            case p.READ_STATUS:
                if self.lamp.require_model_first and self.requests[0][0] != p.READ_MODEL:
                    self.lose_link()
                    return
                reply, data = p.STATUS_REPLY, self.lamp.status()
            case p.MASTER:
                self.lamp.power = bool(payload[0])
                if self.lamp.power and self.lamp.restore_zones is not None:
                    self.lamp.upper_on, self.lamp.lower_on = self.lamp.restore_zones
            case p.SET_SCENE:
                if not self.lamp.ignore_scene:
                    scene, upper, up, lower, down, high, low = payload
                    self.lamp.scene = scene
                    self.lamp.upper_on, self.lamp.upper_pct = bool(upper), up
                    self.lamp.lower_on, self.lamp.lower_pct = bool(lower), down
                    self.lamp.kelvin = high * 256 + low
            case p.UPPER_POWER:
                self.lamp.upper_on = bool(payload[0])
            case p.LOWER_POWER:
                self.lamp.lower_on = bool(payload[0])
            case p.KEY_SOUND:
                self.lamp.key_sound = bool(payload[0])
            case p.READ_SCHEDULES:
                reply, data = p.SCHEDULES_REPLY, self.lamp.schedule_replies.pop(0)
            case p.READ_FAULTS:
                reply, data = p.FAULTS_REPLY, b"\x00\x00\x01"
            case p.READ_MODEL:
                if self.model_reply is None:
                    return
                reply, data = p.MODEL_REPLY, self.model_reply
            case p.READ_VERSION:
                reply, data = p.VERSION_REPLY, b"V2005.TEST"
            case p.SYNC_CLOCK | p.WRITE_SCHEDULE:
                pass
            case _:
                raise AssertionError(f"unexpected FL71 request {wire:04X}")
        if wire not in self.lamp.omit_replies:
            self.notify(reply, data)
        if lose_schedule_reply:
            self.lose_link()

    def lose_link(self):
        self.is_connected = False
        self.disconnected(self)

    async def disconnect(self):
        self.disconnects += 1
        self.lamp.disconnecting.set()
        if self.lamp.disconnect_gate is not None:
            await self.lamp.disconnect_gate.wait()
        if self.lamp.reject_release:
            raise OSError("adapter still connected")
        if self.lamp.require_clean_subscription and self.receive and not self.stopped_notifications:
            self.lamp.stale_subscription = True
        self.lose_link()


class ConnectionModesTest(unittest.IsolatedAsyncioTestCase):
    def make_controller(self, lamp, *, short=False):
        try:
            options = {"disconnect_on_idle": True} if short else {}
            client = transport.LampClient(ADDRESS, lamp.connect, reply_timeout=0.02, **options)
        except TypeError as err:
            self.fail(f"cannot construct a short GATT session: {err}")

        async def cleanup():
            lamp.reject_release = False
            if lamp.disconnect_gate is not None:
                lamp.disconnect_gate.set()
            await client.close()

        self.addAsyncCleanup(cleanup)
        return LampCoordinator(client)

    async def test_short_transaction_confirms_and_releases(self):
        lamp = SimulatedLamp()
        controller = self.make_controller(lamp, short=True)
        await controller.async_set_master(True)

        first, = lamp.links
        self.assertEqual([0x4102, 0x4103, 0x0108, 0x4103], [wire for wire, _ in first.requests])
        self.assertEqual(1, first.disconnects)
        self.assertFalse(first.is_connected)
        self.assertTrue(controller.state.power)

        lamp.kelvin = 4300
        self.assertEqual(4300, (await controller.async_refresh()).kelvin)
        self.assertEqual(2, len(lamp.links))
        self.assertFalse(lamp.links[-1].is_connected)

        lamp.occupied = True
        with self.assertRaises(transport.LampUnavailable):
            await controller.async_refresh()
        self.assertEqual(4300, controller.state.kelvin)

    async def test_continuous_transaction_keeps_link_until_lost(self):
        lamp = SimulatedLamp()
        controller = self.make_controller(lamp)
        await controller.async_refresh()
        await controller.async_refresh()

        link, = lamp.links
        self.assertEqual(0, link.disconnects)
        self.assertTrue(link.is_connected)
        link.lose_link()
        self.assertIsNone(controller.state)

    async def test_short_connections_identify_before_the_first_status_read(self):
        lamp = SimulatedLamp()
        lamp.require_model_first = True
        controller = self.make_controller(lamp, short=True)
        for _ in range(2):
            try:
                actual = await controller.async_refresh()
            except transport.LampUnavailable as err:
                self.fail(f"fresh short session did not complete the lamp's initial exchange: {err}")
            self.assertEqual(4000, actual.kelvin)
        self.assertEqual([[0x4102, 0x4103], [0x4102, 0x4103]], [
            [wire for wire, _ in link.requests] for link in lamp.links
        ])
        self.assertFalse(any(link.is_connected for link in lamp.links))

        identity = await controller.client.identify()
        self.assertEqual("V2005.TEST", identity.firmware)
        self.assertEqual(
            [(p.READ_MODEL, b""), (p.READ_STATUS, b""), (p.READ_VERSION, b"")],
            lamp.links[-1].requests,
        )
        self.assertFalse(lamp.links[-1].is_connected)

    async def test_short_start_budget_includes_first_model_reply(self):
        lamp = SimulatedLamp()
        lamp.write_gate = asyncio.Event()
        controller = self.make_controller(lamp, short=True)

        with patch.object(transport, "_SHORT_SESSION_TIMEOUT", 1, create=True):
            try:
                with self.assertRaises(transport.LampTimeout):
                    await asyncio.wait_for(controller.async_refresh(), 3)
            except TimeoutError:
                self.fail("the model query outlasted the short-session deadline")

        link, = lamp.links
        self.assertEqual([(p.READ_MODEL, b"")], link.requests)
        self.assertFalse(link.is_connected)

    async def test_expired_short_handshake_stops_before_the_next_write(self):
        for boundary, expected in (("subscribed", []), ("model reply", [(p.READ_MODEL, b"")])):
            with self.subTest(boundary=boundary):
                lamp = SimulatedLamp()
                controller = self.make_controller(lamp, short=True)
                loop = asyncio.get_running_loop()
                read_time = loop.time
                elapsed = 0
                subscribe = SimulatedLink.start_notify
                write = SimulatedLink.write_gatt_char

                async def start_notify(link, characteristic, receive):
                    nonlocal elapsed
                    await subscribe(link, characteristic, receive)
                    if boundary == "subscribed":
                        elapsed = 19

                async def write_gatt_char(link, characteristic, packet, *, response):
                    nonlocal elapsed
                    await write(link, characteristic, packet, response=response)
                    if boundary == "model reply" and link.requests[-1][0] == p.READ_MODEL:
                        # C102 is already buffered. No suspension delivers the timeout callback.
                        elapsed = 19

                with (
                    patch.object(loop, "time", lambda: read_time() + elapsed),
                    patch.object(loop, "slow_callback_duration", float("inf")),
                    patch.object(SimulatedLink, "start_notify", start_notify),
                    patch.object(SimulatedLink, "write_gatt_char", write_gatt_char),
                    self.assertRaises(transport.LampTimeout),
                ):
                    await controller.async_refresh()
                link, = lamp.links
                self.assertEqual(expected, link.requests)
                self.assertFalse(link.is_connected)
                self.assertIsNone(controller.state)

    async def test_short_model_write_not_connected_recovers_once(self):
        lamp = SimulatedLamp()
        lamp.link_options = [{"write_errors": {p.READ_MODEL: DBusError("Failed", "Not connected")}}]
        controller = self.make_controller(lamp, short=True)
        updates = []
        controller.subscribe(lambda: updates.append(controller.state.kelvin))
        stale = lamp.status()
        lamp.kelvin = 4600
        start_notify = SimulatedLink.start_notify

        async def subscribe(link, characteristic, receive):
            await start_notify(link, characteristic, receive)
            if len(lamp.links) == 2:
                old = lamp.links[0]
                self.assertFalse(old.is_connected)
                old.notify(p.STATUS_REPLY, stale)
                old.disconnected(old)

        with patch.object(SimulatedLink, "start_notify", subscribe):
            self.assertEqual(4600, (await controller.async_refresh()).kelvin)

        first, second = lamp.links
        self.assertEqual([(p.READ_MODEL, b"")], first.requests)
        self.assertEqual([(p.READ_MODEL, b""), (p.READ_STATUS, b"")], second.requests)
        self.assertEqual([1, 1], [link.disconnects for link in lamp.links])
        self.assertEqual([4600], updates)

    async def test_short_handshake_recovers_subscription_loss_and_model_reply_timeout(self):
        for failure in ({"notify_error": DBusError("NotConnected", "")}, {"model_reply": None}):
            with self.subTest(failure=failure):
                lamp = SimulatedLamp()
                lamp.link_options = [failure]
                controller = self.make_controller(lamp, short=True)
                self.assertEqual(4000, (await controller.async_refresh()).kelvin)
                self.assertEqual(2, len(lamp.links))
                self.assertFalse(any(link.is_connected for link in lamp.links))

        lamp = SimulatedLamp()
        controller = self.make_controller(lamp, short=True)
        start_notify = SimulatedLink.start_notify

        async def disconnect_on_subscribe(link, characteristic, receive):
            if len(lamp.links) == 1:
                link.lose_link()
                raise OSError("subscription interrupted")
            await start_notify(link, characteristic, receive)

        with patch.object(SimulatedLink, "start_notify", disconnect_on_subscribe):
            self.assertEqual(4000, (await controller.async_refresh()).kelvin)
        self.assertEqual(2, len(lamp.links))

    async def test_short_handshake_recovers_after_model_link_disconnects(self):
        lamp = SimulatedLamp()
        lamp.link_options = [{"model_reply": None}]
        lamp.write_gate = asyncio.Event()
        controller = self.make_controller(lamp, short=True)
        refresh = asyncio.create_task(controller.async_refresh())
        await asyncio.wait_for(lamp.wrote.wait(), 2)
        lamp.links[0].lose_link()
        lamp.write_gate.set()
        self.assertEqual(4000, (await refresh).kelvin)
        self.assertEqual(2, lamp.connection_attempts)

    async def test_short_recovery_excludes_other_errors_and_normal_commands(self):
        for options, error_type in (
            ({"notify_error": OSError("[org.bluez.Error.Failed] Not connected")}, transport.LampUnavailable),
            ({"notify_error": DBusError("Failed", "Not authorized")}, transport.LampUnavailable),
            ({"write_errors": {p.READ_MODEL: TimeoutError()}}, transport.LampTimeout),
            ({"write_errors": {p.MASTER: DBusError("NotConnected", "")}}, transport.LampUnavailable),
        ):
            with self.subTest(options=options):
                lamp = SimulatedLamp()
                lamp.link_options = [options]
                controller = self.make_controller(lamp, short=True)
                with self.assertRaises(error_type):
                    await controller.async_set_master(True)
                link, = lamp.links
                self.assertFalse(link.is_connected)
                if p.MASTER in options.get("write_errors", {}):
                    self.assertEqual(1, sum(wire == p.MASTER for wire, _ in link.requests))

    async def test_connector_failure_is_left_to_the_connector(self):
        for error in (DBusError("Failed", "Not connected"), OSError("0x3E")):
            with self.subTest(error=error):
                lamp = SimulatedLamp()
                lamp.connect = AsyncMock(side_effect=error)
                controller = self.make_controller(lamp, short=True)
                with self.assertRaises(transport.LampUnavailable):
                    await controller.async_refresh()
                lamp.connect.assert_awaited_once()

    async def test_recovery_stops_when_old_link_cannot_be_released(self):
        lamp = SimulatedLamp()
        lamp.link_options = [{"notify_error": DBusError("NotConnected", "")}]
        lamp.reject_release = True
        controller = self.make_controller(lamp, short=True)
        for _ in range(2):
            with self.assertRaises(transport.LampReleaseError):
                await controller.async_refresh()
            self.assertEqual(1, lamp.connection_attempts)
            self.assertTrue(lamp.links[0].is_connected)
        lamp.reject_release = False
        self.assertEqual(4000, (await controller.async_refresh()).kelvin)
        self.assertEqual(2, lamp.connection_attempts)

    async def test_recovery_cleanup_consumes_the_deadline(self):
        lamp = SimulatedLamp()
        lamp.link_options = [{"write_errors": {p.READ_MODEL: DBusError("Failed", "Not connected")}}]
        controller = self.make_controller(lamp, short=True)
        loop = asyncio.get_running_loop()
        read_time = loop.time
        elapsed = 0
        disconnect = SimulatedLink.disconnect

        async def slow_disconnect(link):
            nonlocal elapsed
            await disconnect(link)
            elapsed = 19

        with (
            patch.object(loop, "time", lambda: read_time() + elapsed),
            patch.object(loop, "slow_callback_duration", float("inf")),
            patch.object(SimulatedLink, "disconnect", slow_disconnect),
            self.assertRaises(transport.LampTimeout),
        ):
            await controller.async_refresh()
        link, = lamp.links
        self.assertFalse(link.is_connected)
        self.assertEqual(4000, (await controller.async_refresh()).kelvin)

    async def test_cancelled_recovery_does_not_reopen(self):
        lamp = SimulatedLamp()
        lamp.link_options = [{"notify_error": DBusError("NotConnected", "")}]
        lamp.disconnect_gate = asyncio.Event()
        controller = self.make_controller(lamp, short=True)
        task = asyncio.create_task(controller.async_refresh())
        await asyncio.wait_for(lamp.disconnecting.wait(), 2)
        task.cancel()
        lamp.disconnect_gate.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        link, = lamp.links
        self.assertFalse(link.is_connected)
        self.assertEqual(4000, (await controller.async_refresh()).kelvin)

    async def test_two_failed_handshakes_keep_confirmed_state(self):
        lamp = SimulatedLamp()
        controller = self.make_controller(lamp, short=True)
        await controller.async_refresh()
        last = controller.state
        lamp.kelvin = 4600
        lamp.link_options = [{"model_reply": None}, {"model_reply": None}]
        with self.assertRaises(transport.LampTimeout):
            await controller.async_refresh()
        self.assertIs(last, controller.state)
        self.assertEqual([[p.READ_MODEL], [p.READ_MODEL]], [
            [wire for wire, _ in link.requests] for link in lamp.links[1:]
        ])
        self.assertFalse(any(link.is_connected for link in lamp.links))

    async def test_preflight_recovery_consumes_schedule_reconciliation_slot(self):
        lamp = SimulatedLamp()
        lamp.link_options = [{"model_reply": None}]
        lamp.schedule_replies = [b"\x01" + b"\0" * 8]
        lamp.omit_replies.add(p.WRITE_SCHEDULE)
        controller = self.make_controller(lamp, short=True)
        spec = p.ScheduleSpec(True, p.ScheduleMode.TURN_ON, p.Repeat.DAILY, start=time(8, 30))
        with self.assertRaisesRegex(transport.LampUnavailable, "could not be confirmed"):
            await controller.async_create_schedule(spec)
        self.assertEqual([[p.READ_MODEL], [p.READ_MODEL, p.READ_SCHEDULES, p.SYNC_CLOCK, p.WRITE_SCHEDULE]], [
            [wire for wire, _ in link.requests] for link in lamp.links
        ])
        self.assertFalse(any(link.is_connected for link in lamp.links))

    async def test_short_release_ends_notifications_before_the_next_connection(self):
        lamp = SimulatedLamp()
        lamp.require_clean_subscription = True
        controller = self.make_controller(lamp, short=True)
        self.assertEqual(4000, (await controller.async_refresh()).kelvin)
        try:
            state = await controller.async_refresh()
        except transport.LampUnavailable as err:
            self.fail(f"the prior notification subscription interfered with the next connection: {err}")
        self.assertEqual(4000, state.kelvin)
        self.assertEqual([1, 1], [link.stopped_notifications for link in lamp.links])
        self.assertFalse(any(link.is_connected for link in lamp.links))

    async def test_cancelled_request_blocks_reopen_until_released(self):
        lamp = SimulatedLamp()
        controller = self.make_controller(lamp, short=True)
        lamp.write_gate = asyncio.Event()
        lamp.disconnect_gate = asyncio.Event()
        lamp.reject_release = True
        first = asyncio.create_task(controller.async_refresh())
        await asyncio.wait_for(lamp.wrote.wait(), 2)
        second = asyncio.create_task(controller.async_refresh())
        first.cancel()
        await asyncio.wait_for(lamp.disconnecting.wait(), 2)

        self.assertFalse(second.done())
        self.assertEqual(1, len(lamp.links))
        lamp.write_gate.set()
        lamp.disconnect_gate.set()
        with self.assertLogs(transport.__name__, level="WARNING"), self.assertRaises(asyncio.CancelledError):
            await first
        with self.assertRaises(transport.LampReleaseError):
            await second
        self.assertEqual(1, len(lamp.links))
        self.assertTrue(lamp.links[0].is_connected)

        lamp.reject_release = False
        self.assertEqual(4000, (await controller.async_refresh()).kelvin)
        self.assertEqual(2, len(lamp.links))
        self.assertFalse(any(link.is_connected for link in lamp.links))

    async def test_repeated_cancellation_during_disconnect_still_releases_link(self):
        lamp = SimulatedLamp()
        controller = self.make_controller(lamp, short=True)
        lamp.disconnect_gate = asyncio.Event()
        refresh = asyncio.create_task(controller.async_refresh())
        try:
            await asyncio.wait_for(lamp.disconnecting.wait(), 2)
            refresh.cancel()
            await asyncio.sleep(0)
            refresh.cancel()
            await asyncio.sleep(0)
            self.assertFalse(refresh.done())
        finally:
            lamp.disconnect_gate.set()

        with self.assertRaises(asyncio.CancelledError):
            await refresh
        self.assertFalse(lamp.links[0].is_connected)
        self.assertEqual(4000, controller.state.kelvin)

    async def test_close_rejects_a_queued_transaction(self):
        lamp = SimulatedLamp()
        controller = self.make_controller(lamp)
        lamp.write_gate = asyncio.Event()
        first = asyncio.create_task(controller.async_refresh())
        await asyncio.wait_for(lamp.wrote.wait(), 2)
        second = asyncio.create_task(controller.async_refresh())
        await asyncio.sleep(0)
        closing = asyncio.create_task(controller.client.close())
        await asyncio.sleep(0)
        lamp.write_gate.set()

        await first
        with self.assertRaises(transport.LampUnavailable):
            await second
        await closing
        self.assertEqual([(0x4103, b"")], lamp.links[0].requests)

    async def test_late_callbacks_do_not_change_active_session(self):
        lamp = SimulatedLamp()
        controller = self.make_controller(lamp)
        updates = []
        controller.subscribe(lambda: updates.append(controller.state.kelvin if controller.state else None))
        await controller.async_refresh()
        old, = lamp.links
        stale = lamp.status()
        old.lose_link()
        lamp.kelvin = 4300
        lamp.unadopted_disconnect = True

        try:
            actual = await controller.async_refresh()
        except transport.LampTimeout as err:
            self.fail(f"the new link's status reply was discarded: {err}")
        self.assertEqual(4300, actual.kelvin)
        old.notify(p.STATUS_REPLY, stale)
        old.disconnected(old)
        self.assertEqual(4300, controller.state.kelvin)
        self.assertEqual([4000, None, 4300], updates)

    async def test_ambiguous_schedule_write_verifies_once_without_replay(self):
        other = bytes.fromhex("0201018007300000")
        updated = bytes.fromhex("01010180081e0000")
        wanted = p.ScheduleSpec(True, p.ScheduleMode.TURN_ON, p.Repeat.DAILY, start=time(8, 30))
        for table, should_match in (
            (b"\x02" + updated + other, True),
            (b"\x02" + b"\0" * 8 + other, False),
            (b"\x02" + updated + other[:-1] + b"\x01", False),
            (b"\x03" + updated + other + b"\0" * 8, False),
        ):
            with self.subTest(table=table.hex()):
                lamp = SimulatedLamp()
                lamp.schedule_replies = [b"\x02" + b"\0" * 8 + other, table]
                lamp.omit_replies.add(p.WRITE_SCHEDULE)
                controller = self.make_controller(lamp, short=True)
                if should_match:
                    self.assertEqual(updated, (await controller.async_create_schedule(wanted)).raw)
                else:
                    with self.assertRaises(transport.LampError):
                        await controller.async_create_schedule(wanted)
                first, second = lamp.links
                self.assertEqual([0x4102, 0x4311, 0x0105, 0x0311], [wire for wire, _ in first.requests])
                self.assertEqual([(0x4102, b""), (0x4311, b"\xff")], second.requests)
                self.assertFalse(any(link.is_connected for link in lamp.links))

    async def test_schedule_reconciliation_respects_the_original_deadline(self):
        lamp = SimulatedLamp()
        record = bytes.fromhex("01010180081e0000")
        lamp.schedule_replies = [b"\x01" + b"\0" * 8, b"\x01" + record]
        lamp.omit_replies.add(p.WRITE_SCHEDULE)
        controller = self.make_controller(lamp, short=True)
        spec = p.ScheduleSpec(True, p.ScheduleMode.TURN_ON, p.Repeat.DAILY, start=time(8, 30))
        loop = asyncio.get_running_loop()
        read_time = loop.time
        elapsed = 0
        write = SimulatedLink.write_gatt_char

        async def elapse_after_schedule_write(link, characteristic, packet, *, response):
            nonlocal elapsed
            await write(link, characteristic, packet, response=response)
            if link.requests[-1][0] == p.WRITE_SCHEDULE:
                elapsed = 19

        with (
            patch.object(loop, "time", lambda: read_time() + elapsed),
            patch.object(loop, "slow_callback_duration", float("inf")),
            patch.object(SimulatedLink, "write_gatt_char", elapse_after_schedule_write),
            self.assertRaisesRegex(transport.LampError, "could not be confirmed"),
        ):
            await controller.async_create_schedule(spec)

        link, = lamp.links
        self.assertEqual(1, sum(wire == p.WRITE_SCHEDULE for wire, _ in link.requests))
        self.assertFalse(link.is_connected)

    async def test_acknowledged_schedule_is_verified_in_the_same_link(self):
        lamp = SimulatedLamp()
        record = bytes.fromhex("01010180081e0000")
        lamp.schedule_replies = [b"\x01" + b"\0" * 8, b"\x01" + record]
        controller = self.make_controller(lamp, short=True)
        spec = p.ScheduleSpec(True, p.ScheduleMode.TURN_ON, p.Repeat.DAILY, start=time(8, 30))
        self.assertEqual(1, (await controller.async_create_schedule(spec)).id)
        link, = lamp.links
        self.assertEqual([0x4102, 0x4311, 0x0105, 0x0311, 0x4311], [wire for wire, _ in link.requests])
        self.assertFalse(link.is_connected)

    async def test_successful_schedule_ack_followed_by_link_loss_is_verified_by_read_only(self):
        record = bytes.fromhex("01010180081e0000")
        spec = p.ScheduleSpec(True, p.ScheduleMode.TURN_ON, p.Repeat.DAILY, start=time(8, 30))
        for cut, first_requests in (
            (4, [0x4102, 0x4311, 0x0105, 0x0311]),
            (5, [0x4102, 0x4311, 0x0105, 0x0311, 0x4311]),
        ):
            with self.subTest(cut=cut):
                lamp = SimulatedLamp()
                lamp.lose_schedule_reply_at = cut
                lamp.schedule_replies = [b"\x01" + b"\0" * 8, b"\x01" + record]
                controller = self.make_controller(lamp, short=True)
                try:
                    actual = await controller.async_create_schedule(spec)
                except transport.LampUnavailable as err:
                    self.fail(f"the acknowledged write was never verified: {err}")
                self.assertEqual(record, actual.raw)
                first, second = lamp.links
                self.assertEqual(first_requests, [wire for wire, _ in first.requests])
                self.assertEqual([(0x4102, b""), (0x4311, b"\xff")], second.requests)
                self.assertFalse(any(link.is_connected for link in lamp.links))


class Entity:
    hass = None

    async def async_toggle(self, **kwargs):
        if self.is_on:
            await self.async_turn_off(**kwargs)
        else:
            await self.async_turn_on(**kwargs)


class TestConfigFlow:
    unique_id = None

    def __init_subclass__(cls, *, domain=None):
        super().__init_subclass__()

    async def async_set_unique_id(self, identifier):
        self.unique_id = identifier

    def _abort_if_unique_id_configured(self):
        pass

    def async_create_entry(self, *, title, data):
        return {"title": title, "data": data}


class TestOptionsFlow:
    automatic_reload = True

    def async_create_entry(self, *, data):
        return data

    def async_show_form(self, *, step_id, data_schema, errors=None):
        return {"step_id": step_id, "data_schema": data_schema, "errors": errors or {}}


class NumberSelector:
    def __init__(self, config):
        self.config = config

    def __call__(self, value):
        return float(value)


class ControlledDelay:
    def __init__(self):
        self.waits = asyncio.Queue()

    async def __call__(self, seconds):
        gate = asyncio.get_running_loop().create_future()
        await self.waits.put((seconds, gate))
        await gate

    async def next(self):
        return await asyncio.wait_for(self.waits.get(), 3)


class HomeAssistantConnectionTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.lamp = SimulatedLamp()
        self.hass = SimpleNamespace(
            data={},
            async_create_background_task=completed_background_task,
            bus=SimpleNamespace(async_listen_once=Mock(return_value=Mock())),
            config_entries=SimpleNamespace(
                async_forward_entry_setups=AsyncMock(), async_unload_platforms=AsyncMock(return_value=True),
            ),
        )
        self.entry = SimpleNamespace(
            data={"address": ADDRESS}, title="FL71 test", options={"connection_mode": "on_demand"}, entry_id="fl71",
            async_on_unload=Mock(),
        )
        self.device = SimpleNamespace(name="FL71 registered", sw_version="V2005.REG")
        self.runtime = load_runtime(self.create_client, AsyncMock(), device=self.device)

    def create_client(self, hass, address, *, disconnect_on_idle=False, known_lamp=False):
        client = transport.LampClient(
            address, self.lamp.connect, reply_timeout=0.02, disconnect_on_idle=disconnect_on_idle,
            known_lamp=known_lamp,
        )

        async def cleanup():
            self.lamp.reject_release = False
            await client.close()

        self.addAsyncCleanup(cleanup)
        return client

    def load_config_flow(self):
        selector = SimpleNamespace(
            NumberSelector=NumberSelector, NumberSelectorConfig=dict,
            NumberSelectorMode=SimpleNamespace(BOX="box"),
        )
        stubs = {
            "probatio": SimpleNamespace(Schema=dict, Required=lambda field, **_: field),
            "homeassistant.components": SimpleNamespace(bluetooth=SimpleNamespace()),
            "homeassistant.config_entries": SimpleNamespace(
                ConfigFlow=TestConfigFlow, ConfigFlowResult=dict, OptionsFlowWithReload=TestOptionsFlow,
            ),
            "homeassistant.const": SimpleNamespace(CONF_ADDRESS="address", EVENT_HOMEASSISTANT_STOP="homeassistant_stop"),
            "homeassistant.core": SimpleNamespace(callback=lambda fn: fn),
            "homeassistant.helpers": SimpleNamespace(selector=selector),
            "custom_components.laifen_l1_pro.adapter": SimpleNamespace(create_client=self.create_client),
        }
        config_flow = load_component("config_flow", stubs).LaifenConfigFlow()
        config_flow.hass = self.hass
        return config_flow

    def load_options(self):
        flow = self.load_config_flow()
        factory = getattr(type(flow), "async_get_options_flow", None)
        self.assertIsNotNone(factory, "the integration has no connection options flow")
        options = factory(self.entry)
        options.config_entry = self.entry
        return options

    def load_entities(self, *, button=False):
        category = SimpleNamespace(CONFIG="config")
        helpers = SimpleNamespace(Entity=Entity, EntityCategory=category)
        stubs = {
            "homeassistant.exceptions": SimpleNamespace(
                HomeAssistantError=ConfigEntryError, ServiceValidationError=ValueError,
            ),
            "homeassistant.helpers.device_registry": SimpleNamespace(
                CONNECTION_BLUETOOTH="bluetooth", DeviceInfo=SimpleNamespace,
            ),
            "homeassistant.helpers.entity": helpers,
            "homeassistant.components.light": SimpleNamespace(
                ATTR_BRIGHTNESS="brightness", ATTR_WHITE="white",
                ATTR_COLOR_TEMP_KELVIN="color_temp_kelvin", ATTR_EFFECT="effect",
                ColorMode=SimpleNamespace(COLOR_TEMP="color_temp", BRIGHTNESS="brightness", ONOFF="onoff"),
                LightEntityFeature=SimpleNamespace(EFFECT=4),
                LightEntity=type("LightEntity", (Entity,), {}),
                process_turn_on_params=lambda hass, light, kwargs: {**getattr(hass, "profile", {}), **kwargs},
                filter_turn_on_params=lambda light, params: params,
            ),
            "homeassistant.components.switch": SimpleNamespace(SwitchEntity=type("SwitchEntity", (Entity,), {})),
            "homeassistant.components.button": SimpleNamespace(ButtonEntity=type("ButtonEntity", (Entity,), {})),
        }
        stubs["custom_components.laifen_l1_pro.entity"] = load_component("entity", stubs)
        light = load_component("light", stubs)
        switches = load_component("switch", stubs)
        refresh = load_component("button", stubs) if button else None
        return light, switches, refresh

    async def start_short(self):
        try:
            self.assertTrue(await self.runtime.setup_entry(self.hass, self.entry))
        except ConfigEntryNotReady as err:
            self.fail(f"on-demand setup tried to use GATT: {err}")
        return self.entry.runtime_data.controller

    async def test_existing_options_select_mode_without_losing_other_values(self):
        from custom_components.laifen_l1_pro import const

        flow = self.load_options()
        mode = const.connection_mode_from_options
        self.assertEqual("continuous", mode({}))
        self.assertEqual("continuous", mode({"on_demand": False}))
        self.assertEqual("on_demand", mode({"on_demand": True}))
        self.assertEqual("on_demand", mode({"on_demand": True, "connection_mode": "invalid"}))
        self.assertEqual("continuous", mode({"on_demand": True, "connection_mode": "continuous"}))
        self.entry.options = {"other_option": "keep", "on_demand": True}
        self.assertEqual(
            {"other_option": "keep", "connection_mode": "continuous"},
            await flow.async_step_init({"connection_mode": "continuous"}),
        )
        self.assertTrue(flow.automatic_reload)

    async def test_retrying_new_device_keeps_the_previous_probe_until_its_link_is_released(self):
        self.lamp.reject_release = True
        flow = self.load_config_flow()
        try:
            outcome = await flow._probe(ADDRESS)
        except transport.LampReleaseError as err:
            self.fail(f"discovery raised a raw release error and abandoned its probe: {err}")
        self.assertEqual((None, "bluetooth_release_failed"), outcome)
        link, = self.lamp.links
        self.assertTrue(link.is_connected)

        next_flow = self.load_config_flow()
        self.assertEqual((None, "bluetooth_release_failed"), await next_flow._probe(ADDRESS))
        self.assertEqual(1, self.lamp.connection_attempts)
        self.lamp.reject_release = False
        await self.hass.bus.async_listen_once.call_args.args[1](None)
        self.assertFalse(link.is_connected)
        entry, error = await next_flow._probe(ADDRESS)
        self.assertEqual("", error)
        self.assertEqual({"address": ADDRESS}, entry["data"])
        self.assertEqual(2, self.lamp.connection_attempts)
        self.assertFalse(self.lamp.links[-1].is_connected)

    async def test_short_mode_setup_when_app_owns_lamp(self):
        self.lamp.occupied = True
        controller = await self.start_short()
        self.assertEqual([], self.lamp.links)
        self.assertIsNone(self.entry.runtime_data.task)
        self.assertIsNone(controller.state)
        self.assertEqual("FL71 registered", controller.identity.name)
        self.assertEqual("V2005.REG", controller.identity.firmware)
        self.assertIn(self.runtime.Platform.BUTTON, self.hass.config_entries.async_forward_entry_setups.call_args.args[1])
        lights, _, buttons = self.load_entities(button=True)
        master = lights.MasterLight(controller)
        self.assertTrue(master.available)
        self.assertEqual("V2005.REG", master._attr_device_info.sw_version)
        self.assertTrue(buttons.RefreshStatusButton(controller).available)

    async def test_known_lamp_retries_missing_characteristic(self):
        self.lamp.link_options = [{"characteristic": None}]
        controller = await self.start_short()
        self.assertEqual(4000, (await controller.async_refresh()).kelvin)
        first, second = self.lamp.links
        self.assertEqual([], first.requests)
        self.assertEqual([(p.READ_MODEL, b""), (p.READ_STATUS, b"")], second.requests)
        self.lamp.link_options = [{"characteristic": None}, {"characteristic": None}]
        with self.assertRaises(transport.LampUnavailable):
            await controller.async_refresh()
        self.assertEqual(4, len(self.lamp.links))
        self.assertFalse(any(link.is_connected for link in self.lamp.links))

    async def test_create_schedule_action_reports_unconfirmed_write(self):
        await self.start_short()
        self.entry.state = "loaded"
        self.entry.domain = "laifen_l1_pro"
        self.hass.config_entries.async_get_entry = Mock(return_value=self.entry)
        registry = Mock()
        registry.async_get.return_value.async_get.return_value = SimpleNamespace(config_entry_id=self.entry.entry_id)
        stubs = {
            "probatio": SimpleNamespace(Schema=dict, Required=str, Optional=str, In=list),
            "homeassistant.config_entries": SimpleNamespace(ConfigEntryState=SimpleNamespace(LOADED=self.entry.state)),
            "homeassistant.core": SimpleNamespace(SupportsResponse=Mock()),
            "homeassistant.exceptions": SimpleNamespace(
                HomeAssistantError=ConfigEntryError, ServiceValidationError=ValueError,
            ),
            "homeassistant.helpers": SimpleNamespace(
                config_validation=Mock(time=time.fromisoformat), device_registry=registry,
            ),
            "homeassistant.helpers.device_registry": SimpleNamespace(CONNECTION_BLUETOOTH="bluetooth", DeviceInfo=dict),
            "homeassistant.helpers.entity": SimpleNamespace(Entity=Entity),
        }
        stubs["custom_components.laifen_l1_pro.entity"] = load_component("entity", stubs)
        services = load_component("services", stubs)
        self.hass.services = Mock()
        services.register_schedule_actions(self.hass)
        handlers = {name: fn for (_, name, fn), _ in self.hass.services.async_register.call_args_list}
        call = SimpleNamespace(
            data={"device_id": "test-lamp", "enabled": True, "mode": "turn_on", "repeat": "daily", "start": "08:30"},
            return_response=False,
        )
        self.lamp.link_options = [{"model_reply": None}]
        self.lamp.schedule_replies = [b"\x01" + b"\0" * 8]
        self.lamp.omit_replies.add(p.WRITE_SCHEDULE)
        with self.assertRaises(ConfigEntryError) as error:
            await handlers["create_schedule"](call)
        self.assertEqual("schedule_change_unconfirmed", error.exception.translation_key)
        self.assertEqual(2, self.lamp.connection_attempts)
        self.assertEqual(1, sum(wire == p.WRITE_SCHEDULE for link in self.lamp.links for wire, _ in link.requests))

        # Cleanup failure after a write, then again before a subsequent action can write.
        self.lamp.reject_release = True
        self.lamp.schedule_replies = [b"\x01" + b"\0" * 8]
        for _ in range(2):
            with self.assertRaises(ConfigEntryError) as error:
                await handlers["create_schedule"](call)
            self.assertEqual("bluetooth_release_failed", error.exception.translation_key)
            self.assertEqual(3, self.lamp.connection_attempts)
            self.assertEqual(1, sum(wire == p.WRITE_SCHEDULE for wire, _ in self.lamp.links[-1].requests))

    async def test_new_probe_rejects_missing_characteristic_and_known_lamp_checks_identity(self):
        self.lamp.link_options = [{"characteristic": None}]
        self.assertEqual((None, "not_supported"), await self.load_config_flow()._probe(ADDRESS))
        controller = await self.start_short()
        for attempt, invalid in enumerate((
            {"model_reply": b"other"},
            {"characteristic": SimpleNamespace(service_uuid="wrong", properties=["write", "notify"])},
            {"characteristic": SimpleNamespace(service_uuid=p.SERVICE_UUID, properties=["write"])},
        ), start=2):
            with self.subTest(invalid=invalid):
                self.lamp.link_options = [invalid]
                with self.assertRaises(transport.UnsupportedLamp):
                    await controller.async_refresh()
                self.assertEqual(attempt, self.lamp.connection_attempts)

    async def test_explicit_commands_can_start_cold_and_keep_confirmed_state_on_failure(self):
        controller = await self.start_short()
        self.assertIsNone(controller.state)
        lights, _, buttons = self.load_entities(button=True)
        master = lights.MasterLight(controller)
        refresh = buttons.RefreshStatusButton(controller)
        await master.async_turn_on()
        self.assertTrue(master.is_on)
        self.assertFalse(self.lamp.links[-1].is_connected)
        self.lamp.kelvin = 4600
        self.lamp.omit_replies.add(p.READ_FAULTS)
        await refresh.async_press()
        self.assertEqual(4600, controller.state.kelvin)
        self.assertEqual(2, len(self.lamp.links))
        self.assertEqual([0x4102, 0x4103, 0x7005], [wire for wire, _ in self.lamp.links[-1].requests])
        self.assertFalse(self.lamp.links[-1].is_connected)
        self.lamp.occupied = True
        with self.assertRaises(ConfigEntryError) as error:
            await refresh.async_press()
        self.assertEqual("bluetooth_connection_failed", error.exception.translation_key)
        self.assertEqual(4600, controller.state.kelvin)

    async def master_light(self):
        controller = await self.start_short()
        lights, _, _ = self.load_entities()
        master = lights.MasterLight(controller)
        master.hass = self.hass
        return master

    async def test_master_controls_report_only_device_state(self):
        master = await self.master_light()
        self.assertEqual({"color_temp"}, master._attr_supported_color_modes)
        self.assertEqual((2900, 5700), (master._attr_min_color_temp_kelvin, master._attr_max_color_temp_kelvin))
        self.assertTrue(master._attr_supported_features & 4)
        self.assertEqual(
            ["free", "reading", "screen_reading", "focus", "drawing", "story_time"], master._attr_effect_list,
        )
        self.assertIsNone(master.brightness)
        self.assertIsNone(master.color_temp_kelvin)
        self.assertIsNone(master.effect)
        self.lamp.power = True
        self.lamp.upper_on = False
        self.lamp.upper_pct = 100
        self.lamp.lower_pct = 60
        self.lamp.scene = 6  # App-only custom scene
        await master.controller.async_refresh()
        self.assertEqual(153, master.brightness)
        self.assertEqual(4000, master.color_temp_kelvin)
        self.assertIsNone(master.effect)

    async def test_master_combines_brightness_and_favorite_color_in_one_write(self):
        master = await self.master_light()
        self.lamp.power = True
        self.lamp.scene = 1
        self.lamp.upper_pct, self.lamp.lower_pct = 100, 50
        await master.async_turn_on(brightness=153, color_temp_kelvin=3833)
        link, = self.lamp.links
        self.assertEqual([0x4102, 0x4103, 0x0306, 0x4103], [op for op, _ in link.requests])
        self.assertEqual(bytes((0, 1, 60, 1, 30, 0x0E, 0xF6)), link.requests[2][1])
        self.assertEqual((153, 3830, "free"), (master.brightness, master.color_temp_kelvin, master.effect))

    async def test_master_toggle_scales_restored_zones_and_ignores_saved_off_levels(self):
        master = await self.master_light()
        self.lamp.power = True
        await master.controller.async_refresh()
        self.lamp.power = self.lamp.upper_on = self.lamp.lower_on = False
        self.lamp.restore_zones = (False, True)
        self.lamp.upper_pct = 90
        await master.async_toggle(brightness=204, color_temp_kelvin=4767)
        self.assertEqual(p.Lighting(False, 90, True, 80, 4770), master.controller.state.lighting)
        self.assertEqual(204, master.brightness)
        self.assertEqual([0x4102, 0x4103, 0x0108, 0x4103, 0x0306, 0x4103],
                         [op for op, _ in self.lamp.links[-1].requests])

    async def test_master_minimum_does_not_extinguish_a_zone_and_zero_turns_off(self):
        master = await self.master_light()
        self.lamp.power = True
        self.lamp.upper_pct, self.lamp.lower_pct = 100, 12
        await master.async_turn_on(brightness=1)
        self.assertEqual(p.Lighting(True, 1, True, 1, 4000), master.controller.state.lighting)
        await master.async_turn_on(brightness=0)
        self.assertFalse(master.is_on)

    async def test_master_preserves_ratio_through_rounding_until_device_levels_change(self):
        master = await self.master_light()
        await master.async_turn_on(effect="screen_reading")
        await master.async_turn_on(brightness=1)
        await master.async_turn_on(color_temp_kelvin=4500)
        self.lamp.key_sound = False
        await master.async_turn_on(brightness=255)
        self.assertEqual(p.Lighting(True, 100, True, 12, 4500), master.controller.state.lighting)
        self.lamp.upper_pct, self.lamp.lower_pct = 20, 40
        await master.async_turn_on(brightness=153)
        self.assertEqual(p.Lighting(True, 30, True, 60, 4500), master.controller.state.lighting)

    async def test_master_unsolicited_status_updates_brightness_color_and_effect(self):
        self.entry.options = {}
        self.assertTrue(await self.runtime.setup_entry(self.hass, self.entry))
        controller = self.entry.runtime_data.controller
        lights, _, _ = self.load_entities()
        master = lights.MasterLight(controller)
        await master.async_turn_on(effect="reading")
        self.lamp.upper_on, self.lamp.lower_pct = False, 50
        self.lamp.kelvin, self.lamp.scene = 5000, 3
        self.lamp.links[-1].notify(p.STATUS_REPLY, self.lamp.status())
        self.assertEqual((128, 5000, "focus"), (master.brightness, master.color_temp_kelvin, master.effect))
        await master.controller.client.close()

    async def test_master_switches_ratio_even_if_two_presets_dim_to_identical_levels(self):
        master = await self.master_light()
        await master.async_turn_on(effect="screen_reading", brightness=1)
        await master.async_turn_on(effect="reading", brightness=1)
        self.assertEqual([0x4102, 0x4103], [op for op, _ in self.lamp.links[-1].requests])
        await master.async_turn_on(brightness=255)
        self.assertEqual(p.Lighting(True, 100, True, 50, 4000), master.controller.state.lighting)

    async def test_master_does_not_write_an_all_off_scene_before_zones_restore(self):
        master = await self.master_light()
        self.lamp.upper_on = self.lamp.lower_on = False
        self.lamp.power = True
        with self.assertRaises(ConfigEntryError):
            await master.async_turn_on(brightness=153)
        self.assertEqual([0x4102, 0x4103], [op for op, _ in self.lamp.links[-1].requests])

    async def test_master_effect_and_manual_adjustment_preserve_zone_selection(self):
        master = await self.master_light()
        await master.async_turn_on(effect="focus")
        self.assertTrue(master.is_on)
        self.assertEqual(p.Lighting(False, 0, True, 50, 5000), master.controller.state.lighting)
        self.assertEqual("focus", master.effect)
        await master.async_turn_on(color_temp_kelvin=2900)
        self.assertEqual(p.Lighting(False, 0, True, 50, 2900), master.controller.state.lighting)
        self.assertEqual("free", master.effect)
        await master.async_turn_on(effect="reading", brightness=153, color_temp_kelvin=5700)
        self.assertEqual(p.Lighting(True, 60, True, 30, 5700), master.controller.state.lighting)
        self.assertEqual("free", master.effect)
        await master.async_turn_on(effect="reading", brightness=255, color_temp_kelvin=4000)
        self.assertEqual("reading", master.effect)
        await master.async_turn_on(effect="free")
        self.assertEqual("free", master.effect)
        self.assertEqual(p.Lighting(True, 100, True, 50, 4000), master.controller.state.lighting)

    async def test_master_invalid_effect_never_turns_on_lamp(self):
        master = await self.master_light()
        with self.assertRaises(ValueError):
            await master.async_turn_on(effect="unsupported")
        self.assertFalse(self.lamp.power)

    async def test_master_write_needs_readback_and_is_not_repeated(self):
        master = await self.master_light()
        self.lamp.power = True
        self.lamp.ignore_scene = True
        with self.assertRaises(ConfigEntryError):
            await master.async_turn_on(brightness=255)
        self.assertEqual(102, master.brightness)
        self.assertEqual(1, sum(op == 0x0306 for op, _ in self.lamp.links[-1].requests))

    async def test_toggle_reads_real_state_and_honors_zero_brightness(self):
        controller = await self.start_short()
        await controller.async_refresh()
        lights, switches, _ = self.load_entities()
        master = lights.MasterLight(controller)
        self.assertFalse(master.is_on)
        self.lamp.power = True
        await master.async_toggle()
        self.assertEqual(
            [(0x4102, b""), (0x4103, b""), (0x0108, b"\0"), (0x4103, b"")],
            self.lamp.links[-1].requests,
        )

        master.hass = SimpleNamespace(profile={"brightness": 0})
        await master.async_toggle()
        self.assertEqual([(0x4102, b""), (0x4103, b"")], self.lamp.links[-1].requests)
        zone = lights.ZoneLight(controller, Zone.UPPER)
        self.lamp.power = True
        await zone.async_toggle()
        self.assertFalse(self.lamp.upper_on)
        zone.hass = master.hass
        await zone.async_toggle()
        self.assertEqual([(0x4102, b""), (0x4103, b"")], self.lamp.links[-1].requests)

        key_sound = switches.FeatureSwitch(controller, Setting.KEY_SOUND)
        self.assertTrue(key_sound.is_on)
        self.lamp.key_sound = False
        await key_sound.async_toggle()
        self.assertEqual(
            [(0x4102, b""), (0x4103, b""), (0x030B, b"\x01"), (0x4103, b"")],
            self.lamp.links[-1].requests,
        )

    async def test_failed_reload_stops_runtime_before_replacing_it(self):
        self.entry.options = {}
        self.assertTrue(await self.runtime.setup_entry(self.hass, self.entry))
        old = self.entry.runtime_data
        old.task = asyncio.create_task(asyncio.Event().wait())
        self.entry.options = {"connection_mode": "on_demand"}
        self.lamp.reject_release = True
        try:
            with self.assertRaises(ConfigEntryError) as error:
                await self.runtime.unload_entry(self.hass, self.entry)
        except transport.LampReleaseError as err:
            self.fail(f"HA only receives a raw transport error: {err}")
        self.assertEqual("bluetooth_release_failed", error.exception.translation_key)
        self.assertTrue(old.task.cancelled())
        self.assertIs(self.entry.runtime_data, old)
        self.assertEqual(1, len(self.lamp.links))
        self.hass.config_entries.async_unload_platforms.assert_not_awaited()
        self.lamp.reject_release = False
        await self.hass.bus.async_listen_once.call_args.args[1](None)
        self.assertFalse(self.lamp.links[0].is_connected)

        self.entry = SimpleNamespace(
            data=self.entry.data, title=self.entry.title, options=self.entry.options, entry_id=self.entry.entry_id,
            async_on_unload=Mock(),
        )
        await self.start_short()
        self.assertEqual(1, len(self.lamp.links))

    async def test_stop_does_not_unsubscribe_an_already_consumed_listener(self):
        self.entry.options = {}
        self.assertTrue(await self.runtime.setup_entry(self.hass, self.entry))
        listen_once = self.hass.bus.async_listen_once
        await listen_once.call_args.args[1](None)
        listen_once.return_value.assert_not_called()
        self.assertFalse(self.lamp.links[0].is_connected)

    async def interval_entry(self, interval=None):
        self.entry.options = {"connection_mode": "interval"}
        if interval is not None:
            self.entry.options["refresh_interval_seconds"] = interval
        clock = ControlledDelay()
        self.runtime.asyncio.sleep = clock
        self.hass.async_create_background_task = lambda coro, name: asyncio.create_task(coro, name=name)
        controller = await self.start_short()
        runtime = self.entry.runtime_data
        self.addAsyncCleanup(runtime.close)
        self.assertTrue(controller.client.disconnect_on_idle, "interval mode did not use short connections")
        self.assertIsNotNone(runtime.task)
        return controller, clock

    async def test_interval_number_validation_and_round_trip(self):
        from custom_components.laifen_l1_pro import const

        flow = self.load_options()
        try:
            form = await flow.async_step_init({"connection_mode": "interval"})
        except ValueError as err:
            self.fail(f"interval mode cannot be selected: {err}")
        self.assertEqual("interval", form.get("step_id"), "mode selection did not open the interval form")
        key = "refresh_interval_seconds"
        widget = form["data_schema"][key]
        self.assertEqual({"min": 1, "step": 1, "mode": "box", "unit_of_measurement": "s"}, widget.config)
        read_interval = const.refresh_interval_from_options
        self.assertEqual(60, read_interval({}))
        for value in (True, 0, -1, 1.5, float("inf"), float("nan"), "45", 10**400):
            with self.subTest(value=value):
                result = await flow.async_step_interval({key: widget(value)})
                self.assertEqual({key: "invalid_refresh_interval"}, result.get("errors"))
                self.assertEqual(60, read_interval({key: value}))

        self.entry.options = await flow.async_step_interval({key: widget(45.0)})
        self.assertEqual(45, self.entry.options[key])
        self.assertIs(int, type(self.entry.options[key]))
        for mode in ("on_demand", "continuous"):
            self.entry.options = await flow.async_step_init({"connection_mode": mode})
            self.assertEqual(45, self.entry.options[key])
        await flow.async_step_init({"connection_mode": "interval"})
        self.entry.options = await flow.async_step_interval({key: widget(45)})
        self.assertEqual(45, read_interval(self.entry.options))

    async def test_explicit_actions_run_before_first_poll(self):
        controller, clock = await self.interval_entry()
        seconds, first_due = await clock.next()
        self.assertEqual(60, seconds)
        self.assertEqual([], self.lamp.links)
        lights, _, buttons = self.load_entities(button=True)
        await lights.MasterLight(controller).async_turn_on()
        await buttons.RefreshStatusButton(controller).async_press()
        self.assertFalse(first_due.done())
        self.assertEqual(2, len(self.lamp.links))
        self.assertTrue(self.lamp.power)
        self.assertFalse(any(link.is_connected for link in self.lamp.links))

        first_due.set_result(None)
        seconds, _ = await clock.next()
        self.assertEqual(60, seconds)
        self.assertEqual([(0x4102, b""), (0x4103, b"")], self.lamp.links[-1].requests)
        self.assertFalse(self.lamp.links[-1].is_connected)

    async def test_explicit_action_follows_inflight_poll(self):
        controller, clock = await self.interval_entry()
        _, first_due = await clock.next()
        self.lamp.write_gate = asyncio.Event()
        first_due.set_result(None)
        await asyncio.wait_for(self.lamp.wrote.wait(), 2)
        turning_on = asyncio.create_task(controller.async_set_master(True))
        await asyncio.sleep(0)
        self.assertFalse(turning_on.done())
        self.assertTrue(clock.waits.empty())
        self.assertEqual(1, len(self.lamp.links))
        self.lamp.write_gate.set()
        await asyncio.wait_for(turning_on, 3)
        seconds, next_due = await clock.next()
        self.assertEqual(60, seconds)
        self.assertFalse(next_due.done())
        self.assertEqual(2, len(self.lamp.links))
        self.assertTrue(self.lamp.power)
        self.assertFalse(any(link.is_connected for link in self.lamp.links))

    async def test_poll_skips_waiter_during_lock_handoff(self):
        controller, clock = await self.interval_entry()
        _, first_due = await clock.next()
        async with controller.client.transaction():
            queued = asyncio.create_task(controller.async_refresh())
            await asyncio.sleep(0)
        # Run inline before the task woken by lock release resumes.
        self.assertIsNone(await controller.async_poll_status())
        self.assertEqual([], self.lamp.links)
        async with controller.client.transaction():
            first_due.set_result(None)
            seconds, _ = await clock.next()
            self.assertEqual(60, seconds)
        await asyncio.wait_for(queued, 3)
        self.assertEqual(1, len(self.lamp.links))

    async def test_poll_cadence_retains_state_while_app_is_connected(self):
        controller, clock = await self.interval_entry(45)
        values = []
        controller.subscribe(lambda: values.append(controller.state.kelvin))
        for expected_attempts, (occupied, kelvin, history) in enumerate((
            (False, 4000, [4000]), (True, 4200, [4000]), (False, 4000, [4000]),
            (False, 4200, [4000, 4200]),
        ), start=1):
            self.lamp.occupied = occupied
            self.lamp.kelvin = kelvin
            seconds, due = await clock.next()
            self.assertEqual(45, seconds)
            due.set_result(None)
            seconds, next_due = await clock.next()
            self.assertEqual(45, seconds)
            self.assertEqual(expected_attempts, self.lamp.connection_attempts)
            self.assertEqual(history, values)
            self.assertEqual(history[-1], controller.state.kelvin)
            self.assertFalse(any(link.is_connected for link in self.lamp.links))
            clock.waits.put_nowait((seconds, next_due))

    async def test_reload_or_stop_cancels_pending_poll(self):
        _, clock = await self.interval_entry(60)
        _, old_wait = await clock.next()
        prior = self.entry.runtime_data
        self.assertTrue(await self.runtime.unload_entry(self.hass, self.entry))
        self.assertTrue(old_wait.cancelled())
        self.assertTrue(prior.task.cancelled())

        _, clock = await self.interval_entry(17)
        seconds, new_wait = await clock.next()
        self.assertEqual(17, seconds)
        self.assertTrue(await self.runtime.unload_entry(self.hass, self.entry))
        self.assertTrue(new_wait.cancelled())
        self.entry.options = {"connection_mode": "on_demand", "refresh_interval_seconds": 17}
        await self.start_short()
        self.assertIsNone(self.entry.runtime_data.task)
        self.assertEqual([], self.lamp.links)
