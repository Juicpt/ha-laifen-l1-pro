"""Expose the one shared color temperature as a number entity."""
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import UnitOfTemperature, UnitOfTime
from homeassistant.helpers.entity import EntityCategory

from . import protocol as p
from .coordinator import Setting
from .entity import LaifenEntity, run_command


async def async_setup_entry(hass, entry, async_add_entities):
    controller = entry.runtime_data.controller
    async_add_entities([ColorTemperature(controller), DelayMinutes(controller), SeatHoldTime(controller)])


class ColorTemperature(LaifenEntity, NumberEntity):
    _attr_native_min_value = p.MIN_KELVIN
    _attr_native_max_value = p.MAX_KELVIN
    _attr_native_step = p.KELVIN_STEP
    _attr_native_unit_of_measurement = UnitOfTemperature.KELVIN
    _attr_mode = NumberMode.SLIDER

    def __init__(self, controller):
        super().__init__(controller, "color_temperature")

    @property
    def native_value(self):
        s = self.controller.state
        return s.kelvin if s is not None else None

    async def async_set_native_value(self, value):
        await run_command(self.controller.async_set_color_temp(round(value)))


class DelayMinutes(LaifenEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = p.MIN_DELAY
    _attr_native_max_value = p.MAX_DELAY
    _attr_native_step = 1
    _attr_native_unit_of_measurement = "min"
    _attr_mode = NumberMode.BOX

    def __init__(self, controller):
        super().__init__(controller, Setting.DELAY_MINUTES.value)

    @property
    def native_value(self):
        s = self.controller.state
        return s.delay_minutes if s is not None else None

    async def async_set_native_value(self, value):
        await run_command(self.controller.async_set_setting(Setting.DELAY_MINUTES, round(value)))


class SeatHoldTime(LaifenEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = p.MIN_HOLD
    _attr_native_max_value = p.MAX_HOLD
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_mode = NumberMode.BOX

    def __init__(self, controller):
        super().__init__(controller, Setting.SEAT_HOLD_SECONDS.value)

    @property
    def native_value(self):
        s = self.controller.state
        return s.seat_hold_seconds if s is not None else None

    async def async_set_native_value(self, value):
        await run_command(self.controller.async_set_setting(Setting.SEAT_HOLD_SECONDS, round(value)))
