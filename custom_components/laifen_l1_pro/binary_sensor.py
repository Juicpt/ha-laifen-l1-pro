"""Light-sensor and radar fault indicators."""
from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.helpers.entity import EntityCategory

from .entity import LaifenEntity


async def async_setup_entry(hass, entry, async_add_entities):
    controller = entry.runtime_data.controller
    async_add_entities([
        LampFault(controller, "light_sensor_fault", "light_sensor"),
        LampFault(controller, "radar_fault", "radar"),
    ])


class LampFault(LaifenEntity, BinarySensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, controller, key, field):
        super().__init__(controller, key)
        self.field = field

    @property
    def available(self):
        return super().available and self.controller.faults is not None

    @property
    def is_on(self):
        faults = self.controller.faults
        return getattr(faults, self.field) if faults is not None else None
