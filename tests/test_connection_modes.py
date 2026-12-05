"""Exercise connection ownership over simulated FL71 GATT links."""
import asyncio
from datetime import time
from functools import reduce
from operator import xor
from types import SimpleNamespace
import unittest

from custom_components.laifen_l1_pro import client as transport, protocol as p
from custom_components.laifen_l1_pro.coordinator import LampCoordinator


ADDRESS = "12:34:56:78:9A:BC"


class SimulatedLamp:
    def __init__(self):
        self.power = False
        self.kelvin = 4000
        self.upper_on = True
        self.lower_on = True
        self.key_sound = True
        self.occupied = False
        self.reject_release = False
        self.disconnect_gate = None
        self.write_gate = None
        self.unadopted_disconnect = False
        self.links = []
        self.omit_replies = set()
        self.schedule_replies = []
        self.wrote = asyncio.Event()
        self.disconnecting = asyncio.Event()

    async def connect(self, disconnected):
        if self.occupied:
            raise OSError("lamp is busy")
        if any(link.is_connected for link in self.links):
            raise AssertionError("another link still owns the lamp")
        link = SimulatedLink(self, disconnected)
        self.links.append(link)
        if self.unadopted_disconnect:
            disconnected(SimpleNamespace(is_connected=False))
        return link

    def status(self):
        payload = bytearray(43)
        payload[:15] = b"LFFL01-P-TEST".ljust(15, b"\0")
        payload[15:21] = bytes.fromhex("123456789ABC")
        payload[21:26] = bytes((self.power, self.upper_on, 40, self.lower_on, 30))
        payload[26:28] = self.kelvin.to_bytes(2, "big")
        payload[42] = self.key_sound
        return bytes(payload)


class SimulatedLink:
    characteristic = SimpleNamespace(service_uuid=p.SERVICE_UUID, properties=["write", "notify"])

    def __init__(self, lamp, disconnected):
        self.lamp = lamp
        self.disconnected = disconnected
        self.is_connected = True
        self.services = self
        self.disconnects = 0
        self.requests = []
        self.receive = None

    def get_characteristic(self, uuid):
        return self.characteristic if uuid == p.CHARACTERISTIC_UUID else None

    async def start_notify(self, characteristic, receive):
        self.receive = receive

    def notify(self, wire, payload):
        frame = b"\x5a" + wire.to_bytes(2, "big") + b"\0" + len(payload).to_bytes(2, "big") + payload
        self.receive(self.characteristic, frame + bytes((reduce(xor, frame),)))

    async def write_gatt_char(self, characteristic, packet, *, response):
        assert characteristic is self.characteristic and response and self.is_connected
        wire = int.from_bytes(packet[1:3], "big")
        payload = packet[6:-1]
        self.requests.append((wire, payload))
        self.lamp.wrote.set()
        if self.lamp.write_gate is not None:
            await self.lamp.write_gate.wait()

        reply = wire | 0xC000
        data = b"\0"
        match wire:
            case p.READ_STATUS:
                reply, data = p.STATUS_REPLY, self.lamp.status()
            case p.MASTER:
                self.lamp.power = bool(payload[0])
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
                reply, data = p.MODEL_REPLY, b"\x03\x71"
            case p.READ_VERSION:
                reply, data = p.VERSION_REPLY, b"V2005.TEST"
            case p.SYNC_CLOCK | p.WRITE_SCHEDULE:
                pass
            case _:
                raise AssertionError(f"unexpected FL71 request {wire:04X}")
        if wire not in self.lamp.omit_replies:
            self.notify(reply, data)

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
        self.assertEqual([0x4103, 0x0108, 0x4103], [wire for wire, _ in first.requests])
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
        with self.assertRaises(asyncio.CancelledError):
            await first
        with self.assertRaises(transport.LampReleaseError):
            await second
        self.assertEqual(1, len(lamp.links))
        self.assertTrue(lamp.links[0].is_connected)

        lamp.reject_release = False
        self.assertEqual(4000, (await controller.async_refresh()).kelvin)
        self.assertEqual(2, len(lamp.links))
        self.assertFalse(any(link.is_connected for link in lamp.links))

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
                self.assertEqual([0x4311, 0x0105, 0x0311], [wire for wire, _ in first.requests])
                self.assertEqual([(0x4311, b"\xff")], second.requests)
                self.assertFalse(any(link.is_connected for link in lamp.links))

    async def test_acknowledged_schedule_is_verified_in_the_same_link(self):
        lamp = SimulatedLamp()
        record = bytes.fromhex("01010180081e0000")
        lamp.schedule_replies = [b"\x01" + b"\0" * 8, b"\x01" + record]
        controller = self.make_controller(lamp, short=True)
        spec = p.ScheduleSpec(True, p.ScheduleMode.TURN_ON, p.Repeat.DAILY, start=time(8, 30))
        self.assertEqual(1, (await controller.async_create_schedule(spec)).id)
        link, = lamp.links
        self.assertEqual([0x4311, 0x0105, 0x0311, 0x4311], [wire for wire, _ in link.requests])
        self.assertFalse(link.is_connected)
