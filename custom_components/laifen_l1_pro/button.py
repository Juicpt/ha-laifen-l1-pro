"""A manual lamp-state read on the Home Assistant device page."""
from homeassistant.components.button import ButtonEntity
from homeassistant.helpers.entity import EntityCategory

from .entity import LaifenEntity, run_command


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([RefreshStatusButton(entry.runtime_data.controller)])


class RefreshStatusButton(LaifenEntity, ButtonEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:refresh"

    def __init__(self, controller):
        super().__init__(controller, "refresh_status")

    @property
    def available(self) -> bool:
        return True

    async def async_press(self) -> None:
        await run_command(self.controller.async_refresh(include_faults=True))
