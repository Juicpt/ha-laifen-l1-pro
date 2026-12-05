"""Connect the config entry and manage background availability."""
import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from .adapter import create_client
from .client import LampError, LampIdentity, LampReleaseError, LampUnavailable
from .const import DOMAIN, ConnectionMode, connection_mode_from_options, refresh_interval_from_options
from .coordinator import LampCoordinator

_LOGGER = logging.getLogger(__name__)
_STARTUP_RETRY_DELAY = 5

PLATFORMS = (
    Platform.LIGHT, Platform.NUMBER, Platform.SELECT, Platform.SWITCH,
    Platform.TIME, Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON,
)


@dataclass(slots=True)
class LampRuntime:
    controller: LampCoordinator
    task: asyncio.Task[None] | None = None
    remove_stop_listener: Callable[[], None] | None = None

    async def close(self) -> None:
        if self.task is not None:
            self.task.cancel()
        try:
            await self.controller.client.close()
        finally:
            if self.task is not None:
                with suppress(asyncio.CancelledError):
                    await self.task
        if self.remove_stop_listener is not None:
            self.remove_stop_listener()
            self.remove_stop_listener = None

    async def stop(self, _event) -> None:
        self.remove_stop_listener = None
        try:
            await self.close()
        except LampReleaseError:
            _LOGGER.warning("Could not release FL71 Bluetooth during Home Assistant shutdown")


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


async def _maintain_interval(controller: LampCoordinator, interval: int) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await controller.async_poll_status()
        except LampError as err:
            _LOGGER.debug("FL71 interval refresh could not complete: %s", err)


def _store_runtime(hass, entry: LaifenEntry, runtime: LampRuntime) -> None:
    entry.runtime_data = runtime
    runtime.remove_stop_listener = hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, runtime.stop)


async def _initialize_runtime(hass, entry: LaifenEntry, address: str) -> LampRuntime:
    runtime = LampRuntime(LampCoordinator(create_client(hass, address), dt_util.now))
    try:
        await runtime.controller.initialize()
    except LampReleaseError:
        _store_runtime(hass, entry, runtime)
        raise
    except (LampError, asyncio.CancelledError):
        try:
            await runtime.close()
        except LampReleaseError:
            _store_runtime(hass, entry, runtime)
        raise
    return runtime


async def setup_entry(hass, entry: LaifenEntry) -> bool:
    address = entry.data[CONF_ADDRESS]
    mode = connection_mode_from_options(entry.options)
    try:
        if (pending := getattr(entry, "runtime_data", None)) is not None:
            await pending.close()
            del entry.runtime_data

        if mode is ConnectionMode.CONTINUOUS:
            try:
                runtime = await _initialize_runtime(hass, entry, address)
            except LampUnavailable:
                _LOGGER.debug("Retrying FL71 initialization in %d seconds", _STARTUP_RETRY_DELAY)
                await asyncio.sleep(_STARTUP_RETRY_DELAY)
                runtime = await _initialize_runtime(hass, entry, address)
        else:
            registry = dr.async_get(hass)
            device = registry.async_get_device_by_identifier((DOMAIN, address.upper()), entry.entry_id)
            client = create_client(hass, address, disconnect_on_idle=True, known_lamp=True)
            controller = LampCoordinator(client, dt_util.now)
            controller.identity = LampIdentity(
                (device.name if device else None) or entry.title, device.sw_version if device else None,
            )
            runtime = LampRuntime(controller)
    except LampError as err:
        raise ConfigEntryNotReady(str(err)) from err

    _store_runtime(hass, entry, runtime)
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await runtime.close()
        del entry.runtime_data
        raise

    if mode is ConnectionMode.CONTINUOUS:
        controller = runtime.controller
        wake = asyncio.Event()
        wake.set()

        def state_changed():
            if controller.state is None:
                wake.set()

        entry.async_on_unload(controller.subscribe(state_changed))
        runtime.task = hass.async_create_background_task(_maintain(controller, wake), "laifen_l1_pro_refresh")
    elif mode is ConnectionMode.INTERVAL:
        interval = refresh_interval_from_options(entry.options)
        runtime.task = hass.async_create_background_task(
            _maintain_interval(runtime.controller, interval), "laifen_l1_pro_interval_refresh",
        )
    return True


async def unload_entry(hass, entry: LaifenEntry) -> bool:
    try:
        await entry.runtime_data.close()
    except LampReleaseError as err:
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="bluetooth_release_failed") from err
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
