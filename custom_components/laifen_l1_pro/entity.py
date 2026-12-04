"""Shared identity and availability for HA entities."""
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity

from .client import LampError
from .const import DOMAIN


async def run_command(operation):
    try:
        return await operation
    except ValueError as err:
        raise ServiceValidationError(str(err)) from err
    except LampError as err:
        raise HomeAssistantError(str(err)) from err


class LaifenEntity(Entity):
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, controller, key: str) -> None:
        self.controller = controller
        address = controller.client.address
        identity = controller.identity
        self._attr_unique_id = f"{address}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, address)},
            connections={(CONNECTION_BLUETOOTH, address)},
            name=identity.name,
            manufacturer="Laifen",
            model="L1 Pro (FL71)",
            sw_version=identity.firmware,
        )

    @property
    def available(self) -> bool:
        return self.controller.state is not None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.controller.subscribe(self.async_write_ha_state))
