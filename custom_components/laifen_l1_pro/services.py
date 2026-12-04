"""HA action for a complete custom lighting preset."""
import probatio
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr

from .const import DOMAIN
from .entity import run_command
from .protocol import Lighting, Repeat, ScheduleMode, ScheduleSpec


def controller_for(hass, call):
    device = dr.async_get(hass).async_get(call.data["device_id"])
    if device is not None and device.config_entry_id is not None:
        entry = hass.config_entries.async_get_entry(device.config_entry_id)
        if entry is not None and entry.domain == DOMAIN and entry.state is ConfigEntryState.LOADED:
            return entry.runtime_data.controller
    raise ServiceValidationError("Choose a loaded Laifen L1 Pro device")


def register_actions(hass):
    async def apply_lighting(call):
        controller = controller_for(hass, call)
        data = call.data
        target = Lighting(
            data["upper_on"], data["upper_brightness_pct"],
            data["lower_on"], data["lower_brightness_pct"], data["color_temp_kelvin"],
        )
        await run_command(controller.async_apply_lighting(target))

    hass.services.async_register(
        DOMAIN, "apply_lighting", apply_lighting,
        schema=probatio.Schema({
            probatio.Required("device_id"): cv.string,
            probatio.Required("upper_on"): cv.boolean,
            probatio.Required("upper_brightness_pct"): cv.positive_int,
            probatio.Required("lower_on"): cv.boolean,
            probatio.Required("lower_brightness_pct"): cv.positive_int,
            probatio.Required("color_temp_kelvin"): cv.positive_int,
        }),
    )
    register_schedule_actions(hass)

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def schedule_data(record):
    spec = record.spec
    if spec is None:
        return {"id": record.id, "raw": record.raw.hex()}
    return {
        "id": record.id, "mode": spec.mode, "enabled": spec.enabled, "repeat": spec.repeat,
        "weekdays": [_WEEKDAYS[day] for day in spec.weekdays],
        "start": spec.start.isoformat(timespec="minutes") if spec.start else None,
        "end": spec.end.isoformat(timespec="minutes") if spec.end else None,
    }


def _schedule_spec(data):
    return ScheduleSpec(
        data["enabled"], ScheduleMode(data["mode"]), Repeat(data["repeat"]),
        tuple(_WEEKDAYS.index(day) for day in data.get("weekdays", ())),
        cv.time(data["start"]) if "start" in data else None,
        cv.time(data["end"]) if "end" in data else None,
    )


def register_schedule_actions(hass):
    async def get_schedules(call):
        table = await run_command(controller_for(hass, call).async_get_schedules())
        return {"capacity": table.capacity, "schedules": [schedule_data(record) for record in table.records]}

    async def create_schedule(call):
        spec = _schedule_spec(call.data)
        record = await run_command(controller_for(hass, call).async_create_schedule(spec))
        return schedule_data(record) if call.return_response else None

    async def update_schedule(call):
        spec = _schedule_spec(call.data)
        record = await run_command(
            controller_for(hass, call).async_update_schedule(call.data["schedule_id"], spec)
        )
        return schedule_data(record) if call.return_response else None

    async def set_enabled(call):
        await run_command(controller_for(hass, call).async_set_schedule_enabled(
            call.data["schedule_id"], call.data["enabled"],
        ))

    async def delete_schedule(call):
        await run_command(controller_for(hass, call).async_delete_schedule(call.data["schedule_id"]))

    device = {probatio.Required("device_id"): cv.string}
    indexed = {**device, probatio.Required("schedule_id"): cv.positive_int}
    spec = {
        probatio.Required("enabled"): cv.boolean,
        probatio.Required("mode"): probatio.In(list(ScheduleMode)),
        probatio.Required("repeat"): probatio.In(list(Repeat)),
        probatio.Optional("weekdays"): [probatio.In(_WEEKDAYS)],
        probatio.Optional("start"): cv.string,
        probatio.Optional("end"): cv.string,
    }
    actions = (
        ("get_schedules", get_schedules, device, SupportsResponse.ONLY),
        ("create_schedule", create_schedule, {**device, **spec}, SupportsResponse.OPTIONAL),
        ("update_schedule", update_schedule, {**indexed, **spec}, SupportsResponse.OPTIONAL),
        ("set_schedule_enabled", set_enabled, {**indexed, probatio.Required("enabled"): cv.boolean},
         SupportsResponse.NONE),
        ("delete_schedule", delete_schedule, indexed, SupportsResponse.NONE),
    )
    for name, handler, fields, support in actions:
        hass.services.async_register(
            DOMAIN, name, handler, schema=probatio.Schema(fields), supports_response=support,
        )
