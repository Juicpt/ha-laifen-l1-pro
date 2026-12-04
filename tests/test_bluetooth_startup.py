"""Exercise config-entry startup over a simulated FL71 GATT transport."""
import asyncio
from datetime import datetime
from functools import reduce
from importlib.util import module_from_spec, spec_from_file_location
from operator import xor
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from custom_components.laifen_l1_pro import protocol as p
from custom_components.laifen_l1_pro.client import LampClient, UnsupportedLamp


ADDRESS = "12:34:56:78:9A:BC"


class ConfigEntryNotReady(Exception):
    """Stand-in for HA's setup-retry signal."""


def load_runtime(create_client, sleep):
    """Load the real setup entry point with only its HA interfaces stubbed."""
    source = Path(__file__).resolve().parents[1] / "custom_components" / "laifen_l1_pro"
    name = "custom_components.laifen_l1_pro.runtime"
    spec = spec_from_file_location(name, source / "runtime.py")
    runtime = module_from_spec(spec)
    modules = {
        name: runtime,
        "custom_components.laifen_l1_pro.adapter": SimpleNamespace(create_client=create_client),
        "homeassistant.config_entries": SimpleNamespace(ConfigEntry=object),
        "homeassistant.const": SimpleNamespace(
            CONF_ADDRESS="address", EVENT_HOMEASSISTANT_STOP="homeassistant_stop", Platform=Mock(),
        ),
        "homeassistant.exceptions": SimpleNamespace(ConfigEntryNotReady=ConfigEntryNotReady),
        "homeassistant.util": SimpleNamespace(dt=SimpleNamespace(now=datetime.now)),
    }
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(runtime)
    runtime.asyncio = SimpleNamespace(
        CancelledError=asyncio.CancelledError, Event=asyncio.Event, sleep=sleep,
    )
    return runtime


class SimulatedLink:
    """Report a resolved, subscribed link even on a failed first GATT write."""

    characteristic = SimpleNamespace(service_uuid=p.SERVICE_UUID, properties=["write", "notify"])

    def __init__(self, outcome):
        self.outcome = outcome
        self.is_connected = False
        self.services = self
        self.requests = []
        self.disconnects = 0

    async def connect(self, disconnected):
        self.is_connected = True
        self._disconnected = disconnected
        return self

    def get_characteristic(self, uuid):
        return self.characteristic if uuid == p.CHARACTERISTIC_UUID else None

    async def start_notify(self, characteristic, receive):
        self._receive = receive

    async def write_gatt_char(self, characteristic, packet, *, response):
        wire = int.from_bytes(packet[1:3], "big")
        self.requests.append(wire)
        if wire == 0x4102:
            if self.outcome == "disconnect":
                raise OSError("[org.bluez.Error.Failed] Not connected")
            reply = 0xC102
            payload = b"\x03\x71" if self.outcome == "ready" else b"\x03\x72"
        elif wire == 0x4103:
            reply = 0x8103
            payload = bytearray(43)
            payload[:15] = b"LFFL01-P-TEST".ljust(15, b"\x00")
            payload[15:21] = bytes.fromhex("123456789ABC")
            payload[21:26] = bytes((1, 1, 40, 0, 0))
            payload[26:28] = bytes.fromhex("0FA0")
        elif wire == 0x4104:
            reply = 0xC104
            payload = b"V2005.TEST"
        else:
            raise AssertionError(f"unexpected startup request {wire:04x}")
        frame = b"\x5a" + reply.to_bytes(2, "big") + bytes((0, 0, len(payload))) + payload
        self._receive(characteristic, frame + bytes((reduce(xor, frame),)))

    async def disconnect(self):
        self.disconnects += 1
        self.is_connected = False
        self._disconnected(self)


def completed_background_task(coro, _name):
    """Startup tests stop at platform setup. HA owns the subsequent loop."""
    coro.close()
    task = asyncio.get_running_loop().create_future()
    task.set_result(None)
    return task


class BluetoothStartupTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.links = []
        self.outcomes = []
        self.sleep = AsyncMock()
        self.runtime = load_runtime(self.create_client, self.sleep)
        self.hass = SimpleNamespace(
            async_create_background_task=completed_background_task,
            bus=SimpleNamespace(async_listen_once=Mock()),
            config_entries=SimpleNamespace(async_forward_entry_setups=AsyncMock()),
        )
        self.entry = SimpleNamespace(data={"address": ADDRESS}, async_on_unload=Mock())

    def create_client(self, _hass, address):
        self.assertFalse(any(link.is_connected for link in self.links))
        link = SimulatedLink(self.outcomes.pop(0))
        self.links.append(link)
        client = LampClient(address, link.connect)
        self.addAsyncCleanup(client.close)
        return client

    async def test_setup_retries_first_model_write_disconnect(self):
        self.outcomes = ["disconnect", "ready"]
        try:
            self.assertTrue(await self.runtime.setup_entry(self.hass, self.entry))
        except ConfigEntryNotReady as err:
            self.fail(f"HA setup stopped before reconnecting: {err}")

        first, second = self.links
        self.assertEqual([0x4102], first.requests)
        self.assertEqual(1, first.disconnects)
        self.assertEqual([0x4102, 0x4103, 0x4104], second.requests)
        controller = self.entry.runtime_data.controller
        self.assertEqual("LFFL01-P-TEST", controller.identity.name)
        self.assertEqual("V2005.TEST", controller.identity.firmware)
        self.assertTrue(controller.state.power)
        self.assertEqual(4000, controller.state.kelvin)
        self.sleep.assert_awaited_once_with(5)

    async def test_setup_reads_state_on_first_connection_without_retry_delay(self):
        self.outcomes = ["ready"]
        self.assertTrue(await self.runtime.setup_entry(self.hass, self.entry))
        self.assertEqual(4000, self.entry.runtime_data.controller.state.kelvin)
        self.assertEqual(1, len(self.links))
        self.sleep.assert_not_awaited()

    async def test_setup_leaves_second_disconnect_for_ha_to_retry(self):
        self.outcomes = ["disconnect", "disconnect", "ready"]
        with self.assertRaises(ConfigEntryNotReady):
            await self.runtime.setup_entry(self.hass, self.entry)
        self.assertEqual([1, 1], [link.disconnects for link in self.links])
        self.assertFalse(hasattr(self.entry, "runtime_data"))

    async def test_invalid_model_is_reported_without_retrying(self):
        self.outcomes = ["invalid_model"]
        with self.assertRaises(ConfigEntryNotReady) as error:
            await self.runtime.setup_entry(self.hass, self.entry)
        self.assertIsInstance(error.exception.__cause__, UnsupportedLamp)
        self.assertEqual([1], [link.disconnects for link in self.links])
        self.sleep.assert_not_awaited()

    async def test_cancelled_retry_delay_leaves_the_first_link_closed(self):
        self.outcomes = ["disconnect", "ready"]
        self.sleep.side_effect = asyncio.CancelledError
        try:
            with self.assertRaises(asyncio.CancelledError):
                await self.runtime.setup_entry(self.hass, self.entry)
        except ConfigEntryNotReady as err:
            self.fail(f"HA setup stopped before reaching the retry delay: {err}")
        self.assertEqual([1], [link.disconnects for link in self.links])
        self.assertFalse(hasattr(self.entry, "runtime_data"))
