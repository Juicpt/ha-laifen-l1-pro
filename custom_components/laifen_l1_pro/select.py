"""Select the lamp's built-in scenes."""
from homeassistant.components.select import SelectEntity
from homeassistant.helpers.entity import EntityCategory

from .coordinator import Setting
from .protocol import DISTANCES, Scene
from .entity import LaifenEntity, run_command


async def async_setup_entry(hass, entry, async_add_entities):
    controller = entry.runtime_data.controller
    async_add_entities([SceneSelect(controller), SeatDistance(controller)])


class SceneSelect(LaifenEntity, SelectEntity):
    _attr_options = [scene.name.lower() for scene in Scene]

    def __init__(self, controller):
        super().__init__(controller, "scene")

    @property
    def current_option(self):
        s = self.controller.state
        return Scene(s.scene).name.lower() if s is not None and s.scene in Scene else None

    async def async_select_option(self, option):
        await run_command(self.controller.async_select_scene(Scene[option.upper()]))


class SeatDistance(LaifenEntity, SelectEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = ["near", "medium", "far"]

    def __init__(self, controller):
        super().__init__(controller, Setting.SEAT_DISTANCE.value)

    @property
    def current_option(self):
        s = self.controller.state
        if s is not None and s.seat_distance in DISTANCES:
            return self.options[DISTANCES.index(s.seat_distance)]
        return None

    async def async_select_option(self, option):
        distance = DISTANCES[self.options.index(option)]
        await run_command(self.controller.async_set_setting(Setting.SEAT_DISTANCE, distance))
