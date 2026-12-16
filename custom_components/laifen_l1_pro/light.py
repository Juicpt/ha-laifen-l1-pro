"""Native master controls and independent upper and lower dimmers."""
from homeassistant.components.light import (
    ATTR_BRIGHTNESS, ATTR_COLOR_TEMP_KELVIN, ATTR_EFFECT, ATTR_WHITE,
    ColorMode, LightEntity, LightEntityFeature, filter_turn_on_params, process_turn_on_params,
)
from homeassistant.exceptions import ServiceValidationError

from . import protocol as p
from .coordinator import MasterOptions, Zone, master_brightness
from .entity import LaifenEntity, run_command

_EFFECTS = {scene.name.lower(): scene for scene in p.Scene}


def _toggle_on_params(light, kwargs):
    params = process_turn_on_params(light.hass, light, kwargs)
    if params.get(ATTR_BRIGHTNESS) == 0 or params.get(ATTR_WHITE) == 0:
        return None
    return filter_turn_on_params(light, params)


def _brightness_percent(value: int | None) -> int | None:
    if value is None or value == 0:
        return value
    return max(1, round(100 * value / 255))


def _master_options(params) -> MasterOptions:
    if params is None:
        return MasterOptions(brightness_pct=0)
    kelvin = params.get(ATTR_COLOR_TEMP_KELVIN)
    if kelvin is not None:
        # HA favorites can land between the lamp's 10 K steps.
        kelvin = (kelvin + p.KELVIN_STEP // 2) // p.KELVIN_STEP * p.KELVIN_STEP
    effect = params.get(ATTR_EFFECT)
    if effect is not None and effect not in _EFFECTS:
        raise ServiceValidationError(f"Unknown lamp effect: {effect}")
    return MasterOptions(_brightness_percent(params.get(ATTR_BRIGHTNESS)), kelvin, _EFFECTS.get(effect))


async def async_setup_entry(hass, entry, async_add_entities):
    controller = entry.runtime_data.controller
    async_add_entities([MasterLight(controller), ZoneLight(controller, Zone.UPPER), ZoneLight(controller, Zone.LOWER)])


class MasterLight(LaifenEntity, LightEntity):
    _attr_supported_color_modes = {ColorMode.COLOR_TEMP}
    _attr_color_mode = ColorMode.COLOR_TEMP
    _attr_min_color_temp_kelvin = p.MIN_KELVIN
    _attr_max_color_temp_kelvin = p.MAX_KELVIN
    _attr_supported_features = LightEntityFeature.EFFECT
    _attr_effect_list = list(_EFFECTS)

    def __init__(self, controller):
        super().__init__(controller, "master")

    @property
    def is_on(self):
        state = self.controller.state
        return state.power if state is not None else None

    @property
    def brightness(self):
        state = self.controller.state
        if state is None or not state.power:
            return None
        return round(255 * master_brightness(state.lighting) / 100)

    @property
    def color_temp_kelvin(self):
        state = self.controller.state
        return state.kelvin if state is not None else None

    @property
    def effect(self):
        state = self.controller.state
        if state is None or state.scene not in p.Scene:
            return None
        return p.Scene(state.scene).name.lower()

    async def async_turn_on(self, **kwargs):
        await run_command(self.controller.async_set_master(True, _master_options(kwargs)))

    async def async_turn_off(self, **kwargs):
        await run_command(self.controller.async_set_master(False))

    async def async_toggle(self, **kwargs):
        if not self.controller.client.disconnect_on_idle:
            await super().async_toggle(**kwargs)
            return
        await run_command(self.controller.async_set_master(
            None, resolve_toggle=lambda: _master_options(_toggle_on_params(self, kwargs)),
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
