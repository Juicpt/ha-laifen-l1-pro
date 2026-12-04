"""Exercise FL71 transactions and real notification parsing over a test transport."""
import asyncio
from functools import reduce
from operator import xor
from types import SimpleNamespace
import unittest

from custom_components.laifen_l1_pro import protocol as p
from custom_components.laifen_l1_pro.client import LampClient, LampUnavailable
from custom_components.laifen_l1_pro.coordinator import LampCoordinator, Setting, Zone

ADDRESS = "12:34:56:78:9A:BC"


def notification(wire, payload):
    frame = b"\x5a" + wire.to_bytes(2, "big") + b"\x00" + len(payload).to_bytes(2, "big") + payload
    return bytearray(frame + bytes((reduce(xor, frame),)))


class SimulatedLamp:
    def __init__(self):
        self.power = False
        self.upper_on = True
        self.key_sound = False
        self.busy = False
        self.fail_faults = False
        self.retry_during_connect = False
        self.connections = []
        self.disconnect_started = asyncio.Event()
        self.allow_disconnect = asyncio.Event()
        self.allow_disconnect.set()

    async def connect(self, on_disconnect):
        if self.busy or any(connection.is_connected for connection in self.connections):
            raise OSError("Bluetooth already in use")
        connection = SimulatedConnection(self, on_disconnect)
        if self.retry_during_connect:
            connection.is_connected = False
            on_disconnect(connection)
            connection.is_connected = True
        self.connections.append(connection)
        return connection

    def status_payload(self):
        payload = bytearray(43)
        payload[:15] = b"LFFL01-P-TEST".ljust(15, b"\x00")
        payload[15:21] = bytes.fromhex(ADDRESS.replace(":", ""))
        payload[21] = self.power
        payload[22:26] = bytes((self.upper_on, 100, 1, 12))
        payload[26:28] = (4000).to_bytes(2, "big")
        payload[42] = self.key_sound
        return bytes(payload)


class SimulatedConnection:
    def __init__(self, lamp, on_disconnect):
        self.lamp = lamp
        self.is_connected = True
        self.requests = []
        self.fail_disconnect = False
        self._on_disconnect = on_disconnect
        self.services = self
        self.characteristic = SimpleNamespace(service_uuid=p.SERVICE_UUID, properties=["write", "notify"])

    def get_characteristic(self, uuid):
        return self.characteristic if uuid == p.CHARACTERISTIC_UUID else None

    async def start_notify(self, characteristic, callback):
        self._notify = callback

    def notify_status(self):
        self._notify(self.characteristic, notification(p.STATUS_REPLY, self.lamp.status_payload()))

    async def write_gatt_char(self, characteristic, packet, *, response):
        if not self.is_connected or not response:
            raise OSError("GATT write expected a connected client and a response")
        wire = int.from_bytes(packet[1:3], "big")
        self.requests.append(wire)
        if wire == p.READ_STATUS:
            self.notify_status()
        elif wire == p.READ_FAULTS:
            if self.lamp.fail_faults:
                raise OSError("diagnostics unavailable")
            self._notify(characteristic, notification(p.FAULTS_REPLY, b"\x01\x00\x01"))
        elif wire in (p.MASTER, p.UPPER_POWER, p.KEY_SOUND):
            field = {p.MASTER: "power", p.UPPER_POWER: "upper_on", p.KEY_SOUND: "key_sound"}[wire]
            setattr(self.lamp, field, bool(packet[6]))
            self._notify(characteristic, notification(wire | 0xC000, b"\x00"))
        else:
            raise AssertionError(f"unexpected request {wire:04x}")

    async def disconnect(self):
        self.lamp.disconnect_started.set()
        await self.lamp.allow_disconnect.wait()
        if self.fail_disconnect:
            self.fail_disconnect = False
            raise OSError("temporary error while releasing GATT")
        self.is_connected = False
        self._on_disconnect(self)


class ConnectionModeTest(unittest.IsolatedAsyncioTestCase):
    def setup_lamp(self, *, on_demand):
        self.lamp = SimulatedLamp()
        self.client = LampClient(ADDRESS, self.lamp.connect, reply_timeout=0.1, disconnect_on_idle=on_demand)
        self.controller = LampCoordinator(self.client)
        self.addAsyncCleanup(self.client.close)

    async def test_on_demand_writes_read_back_before_releasing_and_keep_status(self):
        self.setup_lamp(on_demand=True)

        await self.controller.async_set_master(True)

        (connection,) = self.lamp.connections
        self.assertEqual(connection.requests, [p.READ_STATUS, p.MASTER, p.READ_STATUS])
        self.assertFalse(connection.is_connected)
        self.assertTrue(self.controller.state.power)

    async def test_idle_mode_keeps_the_last_read_until_an_explicit_refresh(self):
        self.setup_lamp(on_demand=True)
        await self.controller.async_refresh()

        self.lamp.power = True
        self.lamp.connections[0].notify_status()
        self.assertFalse(self.controller.state.power)

        await self.controller.async_refresh()

        self.assertTrue(self.controller.state.power)
        self.assertEqual(len(self.lamp.connections), 2)
        self.assertFalse(self.lamp.connections[-1].is_connected)

    async def test_busy_phone_errors_keep_last_confirmed_reading(self):
        self.setup_lamp(on_demand=True)
        previous = await self.controller.async_refresh()
        self.lamp.busy = True

        with self.assertRaises(LampUnavailable):
            await self.controller.async_refresh()

        self.assertEqual(self.controller.state, previous)
        self.assertEqual(len(self.lamp.connections), 1)

    async def test_queued_operations_release_one_link_before_opening_the_next(self):
        self.setup_lamp(on_demand=True)

        await asyncio.gather(self.controller.async_set_master(True), self.controller.async_refresh())

        self.assertEqual([c.requests for c in self.lamp.connections], [
            [p.READ_STATUS, p.MASTER, p.READ_STATUS], [p.READ_STATUS],
        ])
        self.assertFalse(any(connection.is_connected for connection in self.lamp.connections))

    async def test_failed_release_is_retried_before_opening_a_second_link(self):
        self.setup_lamp(on_demand=True)
        async with self.client.transaction():
            await self.client.request(p.READ_STATUS, b"", p.STATUS_REPLY)
            self.lamp.connections[0].fail_disconnect = True

        self.assertFalse(self.lamp.connections[0].is_connected)
        await self.controller.async_refresh()

        self.assertEqual(len(self.lamp.connections), 2)
        self.assertFalse(any(connection.is_connected for connection in self.lamp.connections))

    async def test_cancelling_during_idle_release_still_disconnects(self):
        self.setup_lamp(on_demand=True)
        self.lamp.allow_disconnect.clear()
        operation = asyncio.create_task(self.controller.async_refresh())
        try:
            await asyncio.wait_for(self.lamp.disconnect_started.wait(), timeout=2)
            operation.cancel()
            await asyncio.sleep(0)
            operation.cancel()
        finally:
            self.lamp.allow_disconnect.set()

        with self.assertRaises(asyncio.CancelledError):
            await operation

        self.assertFalse(self.lamp.connections[0].is_connected)

    async def test_an_action_for_an_unloaded_client_cannot_open_a_new_link(self):
        self.setup_lamp(on_demand=True)
        await self.client.close()

        with self.assertRaises(LampUnavailable):
            await self.controller.async_refresh()

        self.assertEqual(self.lamp.connections, [])

    async def test_failed_connection_attempt_does_not_invalidate_the_successful_retry(self):
        self.setup_lamp(on_demand=True)
        self.lamp.retry_during_connect = True

        actual = await self.controller.async_refresh()

        self.assertEqual(actual.address, ADDRESS)
        self.assertFalse(self.lamp.connections[0].is_connected)

    async def test_master_toggle_reads_the_phone_updated_state_before_writing(self):
        self.setup_lamp(on_demand=True)
        await self.controller.async_refresh()
        self.lamp.power = True

        await self.controller.async_set_master(None)

        self.assertFalse(self.lamp.power)
        self.assertFalse(self.controller.state.power)

    async def test_zone_toggle_uses_current_zone_power(self):
        self.setup_lamp(on_demand=True)
        self.lamp.power = True
        self.lamp.upper_on = False
        await self.controller.async_refresh()
        self.lamp.upper_on = True

        await self.controller.async_set_zone(Zone.UPPER, None)

        self.assertFalse(self.controller.state.upper_on)
        self.assertTrue(self.controller.state.lower_on)

    async def test_toggle_resolves_ha_light_parameters_after_reading_the_lamp(self):
        self.setup_lamp(on_demand=True)
        await self.controller.async_refresh()
        self.lamp.power = True
        self.lamp.upper_on = False

        def resolve_brightness():
            self.assertTrue(self.controller.state.power)
            self.assertFalse(self.controller.state.upper_on)
            return 0

        await self.controller.async_set_zone(Zone.UPPER, None, resolve_toggle_brightness=resolve_brightness)

        self.assertEqual(self.lamp.connections[-1].requests, [p.READ_STATUS])
        self.assertFalse(self.controller.state.upper_on)

    async def test_master_toggle_can_honor_a_turn_on_request_with_zero_brightness(self):
        self.setup_lamp(on_demand=True)

        await self.controller.async_set_master(None, allow_toggle_on=lambda: False)

        self.assertEqual(self.lamp.connections[-1].requests, [p.READ_STATUS])
        self.assertFalse(self.controller.state.power)

    async def test_switch_toggle_uses_current_setting(self):
        self.setup_lamp(on_demand=True)
        await self.controller.async_refresh()
        self.lamp.key_sound = True

        await self.controller.async_set_setting(Setting.KEY_SOUND, None)

        self.assertFalse(self.controller.state.key_sound)

    async def test_refresh_can_read_status_and_diagnostics_over_one_link(self):
        self.setup_lamp(on_demand=True)

        await self.controller.async_refresh(include_faults=True)

        (connection,) = self.lamp.connections
        self.assertEqual(connection.requests, [p.READ_STATUS, p.READ_FAULTS])
        self.assertFalse(connection.is_connected)
        self.assertEqual(self.controller.faults, p.Faults(1, False, True))

    async def test_failed_diagnostics_leave_refreshed_lamp_state_available(self):
        self.setup_lamp(on_demand=True)
        self.lamp.power = True
        self.lamp.fail_faults = True

        await self.controller.async_refresh(include_faults=True)

        self.assertTrue(self.controller.state.power)
        self.assertIsNone(self.controller.faults)
        self.assertFalse(self.lamp.connections[0].is_connected)

    async def test_persistent_mode_receives_notifications_and_marks_connection_loss(self):
        self.setup_lamp(on_demand=False)
        await self.controller.async_refresh()
        self.assertTrue(self.lamp.connections[0].is_connected)

        self.lamp.power = True
        self.lamp.connections[0].notify_status()
        self.assertTrue(self.controller.state.power)

        await self.lamp.connections[0].disconnect()
        self.assertIsNone(self.controller.state)
