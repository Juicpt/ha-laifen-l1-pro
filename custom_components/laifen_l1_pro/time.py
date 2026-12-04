"""Start and end of the lamp's local night-light window."""
from homeassistant.components.time import TimeEntity
from homeassistant.helpers.entity import EntityCategory

from .coordinator import Setting
from .entity import LaifenEntity, run_command


async def async_setup_entry(hass, entry, async_add_entities):
    controller = entry.runtime_data.controller
    async_add_entities([NightTime(controller, Setting.NIGHT_START), NightTime(controller, Setting.NIGHT_END)])


class NightTime(LaifenEntity, TimeEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, controller, setting):
        super().__init__(controller, setting.value)
        self.setting = setting

    @property
    def native_value(self):
        state = self.controller.state
        return getattr(state, self.setting.value) if state is not None else None

    async def async_set_value(self, value):
        await run_command(self.controller.async_set_setting(self.setting, value))
