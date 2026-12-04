"""Device-reported seat-sensing settings and fault code."""
from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.entity import EntityCategory

from .entity import LaifenEntity


async def async_setup_entry(hass, entry, async_add_entities):
    c = entry.runtime_data.controller
    async_add_entities([
        DiagnosticSensor(c, "seat_distance", "cm"),
        DiagnosticSensor(c, "seat_hold_seconds", "s"),
        DiagnosticSensor(c, "fault_code", None),
    ])


class DiagnosticSensor(LaifenEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, controller, key, unit):
        super().__init__(controller, key)
        self.key = key
        self._attr_native_unit_of_measurement = unit

    @property
    def available(self):
        return super().available and (self.key != "fault_code" or self.controller.faults is not None)

    @property
    def native_value(self):
        if self.key == "fault_code":
            faults = self.controller.faults
            return faults.code if faults is not None else None
        state = self.controller.state
        return getattr(state, self.key) if state is not None else None
