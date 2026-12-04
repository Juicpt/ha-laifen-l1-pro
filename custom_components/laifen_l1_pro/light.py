"""Separate master power, upper dimmer, and lower dimmer."""
from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity

from .coordinator import Zone
from .entity import LaifenEntity, run_command


async def async_setup_entry(hass, entry, async_add_entities):
    controller = entry.runtime_data.controller
    async_add_entities([MasterLight(controller), ZoneLight(controller, Zone.UPPER), ZoneLight(controller, Zone.LOWER)])


class MasterLight(LaifenEntity, LightEntity):
    # Home Assistant displays the primary entity under the device name.
    _attr_name = None
    _attr_supported_color_modes = {ColorMode.ONOFF}
    _attr_color_mode = ColorMode.ONOFF

    def __init__(self, controller):
        super().__init__(controller, "master")

    @property
    def is_on(self):
        state = self.controller.state
        return state.power if state is not None else None

    async def async_turn_on(self, **kwargs):
        await run_command(self.controller.async_set_master(True))

    async def async_turn_off(self, **kwargs):
        await run_command(self.controller.async_set_master(False))


class ZoneLight(LaifenEntity, LightEntity):
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}
    _attr_color_mode = ColorMode.BRIGHTNESS

    def __init__(self, controller, zone):
        super().__init__(controller, zone.value)
        self.zone = zone

    @property
    def is_on(self):
        s = self.controller.state
        if s is not None:
            return s.power and (s.upper_on if self.zone is Zone.UPPER else s.lower_on)
        return None

    @property
    def brightness(self):
        s = self.controller.state
        if s is not None:
            percentage = s.upper_pct if self.zone is Zone.UPPER else s.lower_pct
            return round(255 * percentage / 100)
        return None

    async def async_turn_on(self, **kwargs):
        value = kwargs.get(ATTR_BRIGHTNESS)
        if value == 0:
            await self.async_turn_off()
            return
        pct = max(1, round(100 * value / 255)) if value is not None else None
        await run_command(self.controller.async_set_zone(self.zone, True, pct))

    async def async_turn_off(self, **kwargs):
        await run_command(self.controller.async_set_zone(self.zone, False))
