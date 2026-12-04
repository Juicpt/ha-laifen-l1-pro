"""Connect the config entry and manage background availability."""
import asyncio
import logging
from contextlib import suppress
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.util import dt as dt_util

from .adapter import create_client
from .client import LampError, LampUnavailable
from .coordinator import LampCoordinator

_LOGGER = logging.getLogger(__name__)
_STARTUP_RETRY_DELAY = 5

PLATFORMS = (
    Platform.LIGHT, Platform.NUMBER, Platform.SELECT, Platform.SWITCH,
    Platform.TIME, Platform.SENSOR, Platform.BINARY_SENSOR,
)


@dataclass(slots=True)
class LampRuntime:
    controller: LampCoordinator
    task: asyncio.Task[None]

    async def close(self):
        self.task.cancel()
        with suppress(asyncio.CancelledError):
            await self.task
        await self.controller.client.close()


type LaifenEntry = ConfigEntry[LampRuntime]


async def _maintain(controller, wake):
    delay = 60
    next_fault = 0.0
    loop = asyncio.get_running_loop()
    while True:
        with suppress(TimeoutError):
            async with asyncio.timeout(delay):
                await wake.wait()
        wake.clear()
        try:
            await controller.async_refresh()
        except LampError:
            delay = 2 if delay == 60 else min(45, delay * 2)
        else:
            delay = 60
            if loop.time() >= next_fault:
                next_fault = loop.time() + 300
                with suppress(LampError, ValueError):
                    await controller.async_read_faults()


async def _initialize_controller(hass, address: str) -> LampCoordinator:
    controller = LampCoordinator(create_client(hass, address), dt_util.now)
    try:
        await controller.initialize()
    except (LampError, asyncio.CancelledError):
        await controller.client.close()
        raise
    return controller


async def setup_entry(hass, entry: LaifenEntry) -> bool:
    address = entry.data[CONF_ADDRESS]
    try:
        try:
            controller = await _initialize_controller(hass, address)
        except LampUnavailable:
            _LOGGER.debug("Retrying FL71 initialization in %d seconds", _STARTUP_RETRY_DELAY)
            await asyncio.sleep(_STARTUP_RETRY_DELAY)
            controller = await _initialize_controller(hass, address)
    except LampError as err:
        raise ConfigEntryNotReady(str(err)) from err

    wake = asyncio.Event()
    wake.set()

    def state_changed():
        if controller.state is None:
            wake.set()

    unsubscribe = controller.subscribe(state_changed)
    task = hass.async_create_background_task(_maintain(controller, wake), "laifen_l1_pro_refresh")
    entry.runtime_data = LampRuntime(controller, task)
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        unsubscribe()
        await entry.runtime_data.close()
        raise

    async def stop(_):
        await entry.runtime_data.close()

    entry.async_on_unload(unsubscribe)
    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop))
    return True


async def unload_entry(hass, entry: LaifenEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.close()
    return True
