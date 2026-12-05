"""Separate master power, upper dimmer, and lower dimmer."""
from homeassistant.components.light import (
    ATTR_BRIGHTNESS, ATTR_WHITE, ColorMode, LightEntity, filter_turn_on_params, process_turn_on_params,
)

from .coordinator import Zone
from .entity import LaifenEntity, run_command


def _toggle_on_params(light, kwargs):
    params = process_turn_on_params(light.hass, light, kwargs)
    if params.get(ATTR_BRIGHTNESS) == 0 or params.get(ATTR_WHITE) == 0:
        return None
    return filter_turn_on_params(light, params)


def _brightness_percent(value: int | None) -> int | None:
    if value is None or value == 0:
        return value
    return max(1, round(100 * value / 255))


async def async_setup_entry(hass, entry, async_add_entities):
    controller = entry.runtime_data.controller
    async_add_entities([MasterLight(controller), ZoneLight(controller, Zone.UPPER), ZoneLight(controller, Zone.LOWER)])


class MasterLight(LaifenEntity, LightEntity):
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

    async def async_toggle(self, **kwargs):
        if not self.controller.client.disconnect_on_idle:
            await super().async_toggle(**kwargs)
            return
        await run_command(self.controller.async_set_master(
            None, allow_toggle_on=lambda: _toggle_on_params(self, kwargs) is not None,
        ))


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
        pct = _brightness_percent(kwargs.get(ATTR_BRIGHTNESS))
        if pct == 0:
            await self.async_turn_off()
            return
        await run_command(self.controller.async_set_zone(self.zone, True, pct))

    async def async_turn_off(self, **kwargs):
        await run_command(self.controller.async_set_zone(self.zone, False))

    async def async_toggle(self, **kwargs):
        if not self.controller.client.disconnect_on_idle:
            await super().async_toggle(**kwargs)
            return

        def resolve_brightness():
            params = _toggle_on_params(self, kwargs)
            return _brightness_percent(params.get(ATTR_BRIGHTNESS)) if params is not None else 0

        await run_command(self.controller.async_set_zone(self.zone, None, resolve_toggle_brightness=resolve_brightness))
