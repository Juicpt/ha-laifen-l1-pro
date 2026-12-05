"""Discover a directly connectable Laifen FL71 and verify its identity."""
import asyncio
import logging
import re
from typing import Any

import probatio
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import callback
from homeassistant.helpers import selector

from .adapter import create_client
from .client import LampClient, LampError, LampReleaseError, UnsupportedLamp
from .const import (
    CONF_CONNECTION_MODE, CONF_ON_DEMAND, CONF_REFRESH_INTERVAL, DOMAIN, NAME_PREFIX,
    ConnectionMode, connection_mode_from_options, refresh_interval_from_options, validate_refresh_interval,
)

_LOGGER = logging.getLogger(__name__)
_ADDRESS = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", re.IGNORECASE)
_PENDING_PROBES = f"{DOMAIN}_pending_probes"


class LaifenConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlowWithReload:
        return LaifenOptionsFlow()

    async def async_step_bluetooth(self, discovery_info) -> ConfigFlowResult:
        if not discovery_info.name.upper().startswith(NAME_PREFIX) or not discovery_info.connectable:
            return self.async_abort(reason="not_supported")
        self._discovery_address = discovery_info.address.upper()
        await self.async_set_unique_id(self._discovery_address)
        self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {"name": discovery_info.name}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input=None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            result, error = await self._probe(self._discovery_address)
            if result is not None:
                return result
            errors["base"] = error
        return self.async_show_form(step_id="confirm", errors=errors)

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            address = (user_input.get(CONF_ADDRESS) or user_input.get("lamp", "")).strip().upper()
            if not _ADDRESS.fullmatch(address):
                errors[CONF_ADDRESS] = "invalid_address"
            else:
                result, error = await self._probe(address)
                if result is not None:
                    return result
                errors["base"] = error
        discovery = self._discovered_lamps()
        if not discovery and user_input is None:
            await bluetooth.async_request_active_scan(self.hass, duration=8)
            discovery = self._discovered_lamps()
        fields = {
            probatio.Optional(CONF_ADDRESS): selector.TextSelector(),
        }
        if discovery:
            fields = {
                probatio.Optional("lamp"): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=[
                        selector.SelectOptionDict(label=f"{name} ({address})", value=address)
                        for address, name in sorted(discovery.items())
                    ])
                ),
                **fields,
            }
        return self.async_show_form(step_id="user", data_schema=probatio.Schema(fields), errors=errors)

    def _discovered_lamps(self):
        return {
            info.address.upper(): info.name
            for info in bluetooth.async_discovered_service_info(self.hass, connectable=True)
            if info.name.upper().startswith(NAME_PREFIX)
        }

    async def _probe(self, address):
        if self.unique_id != address:
            await self.async_set_unique_id(address)
        self._abort_if_unique_id_configured()
        pending = self.hass.data.get(_PENDING_PROBES, {})
        if address in pending:
            previous, remove_listener = pending[address]
            try:
                await previous.close()
            except LampReleaseError:
                return None, "bluetooth_release_failed"
            pending.pop(address, None)
            remove_listener()

        client = create_client(self.hass, address, disconnect_on_idle=True)
        try:
            identity = await client.identify()
        except LampReleaseError:
            self._retain_probe(address, client)
            return None, "bluetooth_release_failed"
        except asyncio.CancelledError:
            try:
                await client.close()
            except LampReleaseError:
                self._retain_probe(address, client)
            raise
        except UnsupportedLamp:
            return None, "not_supported"
        except LampError as err:
            _LOGGER.debug("Laifen identity probe failed: %s", err)
            return None, "cannot_connect"
        return self.async_create_entry(title=identity.name, data={CONF_ADDRESS: address}), ""

    def _retain_probe(self, address: str, client: LampClient) -> None:
        pending = self.hass.data.setdefault(_PENDING_PROBES, {})

        async def stop(_event):
            try:
                await client.close()
            except LampReleaseError:
                _LOGGER.warning("Could not release the FL71 discovery connection during shutdown")
            else:
                pending.pop(address, None)

        pending[address] = (client, self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop))


class _RefreshIntervalSelector(selector.NumberSelector):
    def __call__(self, data: Any) -> Any:
        # Defer validation to the form so coercion cannot turn true into 1.
        return data


class LaifenOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            mode = ConnectionMode(user_input[CONF_CONNECTION_MODE])
            if mode is ConnectionMode.INTERVAL:
                return await self.async_step_interval()
            return self._save_mode(mode)

        schema = probatio.Schema({
            probatio.Required(
                CONF_CONNECTION_MODE, default=connection_mode_from_options(self.config_entry.options).value,
            ): selector.SelectSelector(selector.SelectSelectorConfig(
                options=[mode.value for mode in ConnectionMode],
                mode=selector.SelectSelectorMode.DROPDOWN,
                translation_key=CONF_CONNECTION_MODE,
            )),
        })
        return self.async_show_form(step_id="init", data_schema=schema)

    async def async_step_interval(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            try:
                interval = validate_refresh_interval(user_input.get(CONF_REFRESH_INTERVAL))
            except ValueError:
                errors[CONF_REFRESH_INTERVAL] = "invalid_refresh_interval"
            else:
                return self._save_mode(ConnectionMode.INTERVAL, interval=interval)

        schema = probatio.Schema({
            probatio.Required(
                CONF_REFRESH_INTERVAL, default=refresh_interval_from_options(self.config_entry.options),
            ): _RefreshIntervalSelector(selector.NumberSelectorConfig(
                min=1, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="s",
            )),
        })
        return self.async_show_form(step_id="interval", data_schema=schema, errors=errors)

    def _save_mode(self, mode: ConnectionMode, *, interval: int | None = None) -> ConfigFlowResult:
        options = dict(self.config_entry.options)
        options.pop(CONF_ON_DEMAND, None)
        options[CONF_CONNECTION_MODE] = mode.value
        if interval is not None:
            options[CONF_REFRESH_INTERVAL] = interval
        return self.async_create_entry(data=options)
