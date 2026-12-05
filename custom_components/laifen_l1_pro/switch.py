"""Six independently confirmed lamp feature switches."""
from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.entity import EntityCategory

from .coordinator import Setting
from .entity import LaifenEntity, run_command

SWITCHES = (
    Setting.SEAT_ENABLED, Setting.KEY_SOUND, Setting.AUTO_BRIGHTNESS,
    Setting.DAYLIGHT, Setting.NIGHT_ENABLED, Setting.DELAY_ENABLED,
)


async def async_setup_entry(hass, entry, async_add_entities):
    controller = entry.runtime_data.controller
    async_add_entities([FeatureSwitch(controller, setting) for setting in SWITCHES])


class FeatureSwitch(LaifenEntity, SwitchEntity):
    def __init__(self, controller, setting):
        super().__init__(controller, setting.value)
        self.setting = setting
        if setting is Setting.KEY_SOUND:
            self._attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self):
        s = self.controller.state
        return getattr(s, self.setting.value) if s is not None else None

    async def async_turn_on(self, **kwargs):
        await run_command(self.controller.async_set_setting(self.setting, True))

    async def async_turn_off(self, **kwargs):
        await run_command(self.controller.async_set_setting(self.setting, False))

    async def async_toggle(self, **kwargs):
        if not self.controller.client.disconnect_on_idle:
            await super().async_toggle(**kwargs)
            return
        await run_command(self.controller.async_set_setting(self.setting, None))
