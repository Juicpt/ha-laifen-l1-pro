"""Readback-verified lamp operations shared by all HA platforms."""
import asyncio
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, time
from enum import StrEnum

from . import protocol as p
from .client import LampClient, LampError, LampIdentity, LampSessionChanged, LampUnavailable


class Zone(StrEnum):
    UPPER = "upper"
    LOWER = "lower"


def master_brightness(lighting: p.Lighting) -> int:
    """Off zones can retain a level that must not affect the master slider."""
    return max(
        lighting.upper_pct if lighting.upper_on else 0,
        lighting.lower_pct if lighting.lower_on else 0,
    )


@dataclass(frozen=True, slots=True)
class MasterOptions:
    brightness_pct: int | None = None
    kelvin: int | None = None
    scene: p.Scene | None = None

    def target(self, lighting: p.Lighting) -> p.Lighting:
        if self.kelvin is not None:
            lighting = replace(lighting, kelvin=self.kelvin)
        brightness = self.brightness_pct
        if brightness is None:
            return lighting

        peak = master_brightness(lighting)

        def scale(value: int) -> int:
            if not peak:
                return brightness
            return max(1, round(value * brightness / peak))

        return replace(
            lighting,
            upper_pct=scale(lighting.upper_pct) if lighting.upper_on else lighting.upper_pct,
            lower_pct=scale(lighting.lower_pct) if lighting.lower_on else lighting.lower_pct,
        )


class Setting(StrEnum):
    SEAT_ENABLED = "seat_enabled"
    SEAT_DISTANCE = "seat_distance"
    SEAT_HOLD_SECONDS = "seat_hold_seconds"
    KEY_SOUND = "key_sound"
    AUTO_BRIGHTNESS = "auto_brightness"
    DAYLIGHT = "daylight"
    NIGHT_ENABLED = "night_enabled"
    NIGHT_START = "night_start"
    NIGHT_END = "night_end"
    DELAY_ENABLED = "delay_enabled"
    DELAY_MINUTES = "delay_minutes"


_SWITCH_WRITES = {
    Setting.SEAT_ENABLED: p.SEAT,
    Setting.KEY_SOUND: p.KEY_SOUND,
    Setting.AUTO_BRIGHTNESS: p.AUTO_BRIGHTNESS,
    Setting.DAYLIGHT: p.DAYLIGHT,
}


_RADAR_WRITES = {
    Setting.SEAT_DISTANCE: (p.SEAT_DISTANCE, 1),
    Setting.SEAT_HOLD_SECONDS: (p.SEAT_HOLD, 2),
}


class _UnconfirmedState(LampError):
    """The lamp acknowledged the write but kept reporting a different state."""


class ScheduleChangeUnconfirmed(LampUnavailable):
    """A schedule write was sent but its result could not be verified."""

    def __init__(self) -> None:
        super().__init__("the schedule change could not be confirmed by the lamp")


class LampCoordinator:
    def __init__(self, client: LampClient, clock: Callable[[], datetime] = datetime.now) -> None:
        self.client = client
        self._clock = clock
        self.identity: LampIdentity | None = None
        self.faults: p.Faults | None = None
        # Original mix and last confirmed result of proportional dimming.
        self._dimming: tuple[p.Lighting, p.Lighting] | None = None
        self._listeners: set[Callable[[], None]] = set()
        client.on_state = self._state_changed

    @property
    def state(self) -> p.LampState | None:
        return self.client.state

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    def _state_changed(self, state: p.LampState | None) -> None:
        if self._dimming is not None and (
            state is None or not state.power or state.scene != p.Scene.FREE
            or state.lighting != replace(self._dimming[1], kelvin=state.kelvin)
        ):
            self._dimming = None
        for listener in tuple(self._listeners):
            listener()

    async def initialize(self) -> None:
        self.identity = await self.client.identify()

    async def _read_status(self) -> p.LampState:
        return p.parse_status(await self.client.request(p.READ_STATUS, b"", p.STATUS_REPLY))

    async def async_refresh(self, *, include_faults: bool = False) -> p.LampState:
        async with self.client.transaction():
            state = await self._read_status()
            if include_faults:
                with suppress(LampUnavailable, ValueError):
                    await self._read_faults()
            return state

    async def async_poll_status(self) -> p.LampState | None:
        async with self.client.transaction(skip_if_busy=True) as link:
            return await self._read_status() if link is not None else None

    async def _ack(self, wire: int, data: bytes) -> None:
        reply = await self.client.request(wire, data, wire | 0xC000)
        if reply.payload[:1] != b"\x00":
            raise LampError(f"lamp rejected {wire:04X} ({reply.payload.hex() or 'empty reply'})")

    async def _confirm(self, wire: int, predicate: Callable[[p.LampState], bool]) -> p.LampState:
        # The FL71 can report intermediate channel levels while a scene changes.
        delays = (0, 0.12, 0.25, 0.50)
        if wire in (p.SEAT_DISTANCE, p.SEAT_HOLD):
            # Radar updates can take several seconds to reach the lamp status.
            delays += (1.0, 1.5, 2.0)
        for delay in delays:
            if delay:
                await asyncio.sleep(delay)
            actual = await self._read_status()
            if predicate(actual):
                return actual
        raise _UnconfirmedState(f"lamp state did not confirm {wire:04X}")

    async def _mutate(self, wire: int, data: bytes, predicate) -> p.LampState:
        await self._ack(wire, data)
        try:
            return await self._confirm(wire, predicate)
        except _UnconfirmedState:
            current = self.state
            if wire != p.SEAT_HOLD or current is None:
                raise
            if predicate(current):
                return current
            distance = current.seat_distance
            if not current.power or not current.seat_enabled or distance not in p.DISTANCES:
                raise

            # Some firmware applies a pending hold time when it receives the range again.
            await self._ack(p.SEAT_DISTANCE, bytes((distance,)))
            return await self._confirm(wire, lambda s: predicate(s) and s.seat_distance == distance)

    async def _set_master(self, on: bool, *, wait_for_zones: bool = False) -> p.LampState:
        return await self._mutate(
            p.MASTER, bytes((on,)),
            lambda s: s.power == on and (not wait_for_zones or s.upper_on or s.lower_on),
        )

    async def async_set_master(
        self, on: bool | None, options: MasterOptions = MasterOptions(), *,
        resolve_toggle: Callable[[], MasterOptions] | None = None,
    ) -> None:
        async with self.client.transaction():
            state = await self._read_status()
            if on is None:
                on = not state.power
                if on and resolve_toggle is not None:
                    options = resolve_toggle()
            if not on or options.brightness_pct == 0:
                if state.power:
                    await self._set_master(False)
                return
            if options.brightness_pct is not None:
                self._brightness(options.brightness_pct)
            if options.kelvin is not None:
                self._kelvin(options.kelvin)

            if options == MasterOptions():
                if not state.power:
                    await self._set_master(True)
                return

            preset = p.PRESETS.get(options.scene)
            if not state.power:
                # Powered-off status clears both zone flags. Scale only after restoration.
                state = await self._set_master(True, wait_for_zones=preset is None)
            if preset is None and not (state.upper_on or state.lower_on):
                raise LampError("no active lamp zone was reported after power-on")

            base = preset or state.lighting
            if preset is None and options.brightness_pct is not None and self._dimming is not None:
                base = replace(self._dimming[0], kelvin=state.kelvin)
            target = options.target(base)
            scene = options.scene if options.scene is not None and preset == target else p.Scene.FREE
            if target != state.lighting or (options.scene is not None and state.scene != scene):
                await self._apply_scene(scene, target)
            # Distinct mixes can both round to 1% / 1%. Keep the requested
            # ratio even if the readback already matched and no write was needed.
            confirmed = self.state
            if (
                options.brightness_pct is not None and confirmed is not None and confirmed.power
                and confirmed.scene == p.Scene.FREE and confirmed.lighting == target
            ):
                self._dimming = (base, target)

    @staticmethod
    def _brightness(value: int) -> None:
        if not 1 <= value <= 100:
            raise ValueError("brightness must be from 1 to 100 percent")

    @staticmethod
    def _kelvin(value: int) -> None:
        if not p.MIN_KELVIN <= value <= p.MAX_KELVIN or value % p.KELVIN_STEP:
            raise ValueError("color temperature must be 2900–5700 K in 10 K steps")

    async def _apply_scene(self, scene: p.Scene, target: p.Lighting) -> None:
        def matches(s: p.LampState) -> bool:
            return (
                s.scene == scene and s.upper_on == target.upper_on and s.lower_on == target.lower_on
                and (not target.upper_on or s.upper_pct == target.upper_pct)
                and (not target.lower_on or s.lower_pct == target.lower_pct)
                and s.kelvin == target.kelvin
            )
        await self._mutate(p.SET_SCENE, p.build_scene_payload(scene, target), matches)

    async def async_set_zone(
        self, zone: Zone, on: bool | None, brightness_pct: int | None = None, *,
        resolve_toggle_brightness: Callable[[], int | None] | None = None,
    ) -> None:
        if brightness_pct is not None:
            self._brightness(brightness_pct)
        upper = zone is Zone.UPPER
        async with self.client.transaction():
            s = await self._read_status()
            current_on = s.upper_on if upper else s.lower_on
            if on is None:
                on = not (s.power and current_on)
                if on and resolve_toggle_brightness is not None:
                    brightness_pct = resolve_toggle_brightness()
                    if brightness_pct == 0:
                        return
            if not s.power and not on:
                return
            current_pct = s.upper_pct if upper else s.lower_pct
            brightness = brightness_pct if brightness_pct is not None else current_pct or 100
            target = replace(
                s.lighting,
                **({"upper_on": on, "upper_pct": brightness} if upper
                   else {"lower_on": on, "lower_pct": brightness}),
            )
            if not s.power:
                await self._set_master(True)
                target = replace(target, **({"lower_on": False} if upper else {"upper_on": False}))
                await self._apply_scene(p.Scene.FREE, target)
                return
            if s.scene != p.Scene.FREE:
                await self._apply_scene(p.Scene.FREE, target)
                return
            if current_on != on:
                await self._mutate(
                    p.UPPER_POWER if upper else p.LOWER_POWER, bytes((on,)),
                    lambda new: (new.upper_on if upper else new.lower_on) == on,
                )
            if on and (brightness_pct is not None or not current_pct):
                await self._mutate(
                    p.UPPER_BRIGHTNESS if upper else p.LOWER_BRIGHTNESS, bytes((brightness,)),
                    lambda new: (new.upper_pct if upper else new.lower_pct) == brightness,
                )

    async def async_set_color_temp(self, kelvin: int) -> None:
        self._kelvin(kelvin)
        async with self.client.transaction():
            s = await self._read_status()
            if s.kelvin == kelvin:
                return
            if s.power and s.scene != p.Scene.FREE:
                await self._apply_scene(p.Scene.FREE, replace(s.lighting, kelvin=kelvin))
            else:
                await self._mutate(
                    p.COLOR_TEMPERATURE, kelvin.to_bytes(2, "big"), lambda new: new.kelvin == kelvin,
                )

    async def async_select_scene(self, scene: p.Scene) -> None:
        async with self.client.transaction():
            s = await self._read_status()
            if scene is p.Scene.FREE:
                if s.scene != scene:
                    await self._apply_scene(scene, s.lighting)
                return
            target = p.PRESETS[scene]
            if not s.power:
                await self._set_master(True)
            await self._apply_scene(scene, target)

    async def async_apply_lighting(self, target: p.Lighting) -> None:
        for on, percent in ((target.upper_on, target.upper_pct), (target.lower_on, target.lower_pct)):
            if on or percent:
                self._brightness(percent)
        self._kelvin(target.kelvin)
        async with self.client.transaction():
            s = await self._read_status()
            if not s.power and (target.upper_on or target.lower_on):
                await self._set_master(True)
            await self._apply_scene(p.Scene.FREE, target)

    async def _sync_clock(self) -> None:
        await self._ack(p.SYNC_CLOCK, p.encode_clock(self._clock()))

    async def async_set_setting(self, field: Setting, value: bool | int | time | None) -> None:
        expects_bool = field in _SWITCH_WRITES or field in (Setting.NIGHT_ENABLED, Setting.DELAY_ENABLED)
        if expects_bool and value is not None and type(value) is not bool:
            raise ValueError("a switch requires an on or off value")
        if field in (Setting.NIGHT_START, Setting.NIGHT_END):
            if not isinstance(value, time):
                raise ValueError("night light requires a local time")
            p.encode_time(value)
        if field is Setting.DELAY_MINUTES and (type(value) is not int or not p.MIN_DELAY <= value <= p.MAX_DELAY):
            raise ValueError("delay must be from 5 to 60 minutes")
        if field is Setting.SEAT_DISTANCE and (type(value) is not int or value not in p.DISTANCES):
            raise ValueError("seat-sensing distance must be 100, 150 or 200 cm")
        if field is Setting.SEAT_HOLD_SECONDS and (
            type(value) is not int or not p.MIN_HOLD <= value <= p.MAX_HOLD
        ):
            raise ValueError("seat-sensing hold time must be from 10 to 300 seconds")

        async with self.client.transaction():
            s = await self._read_status()
            current = getattr(s, field.value)
            if value is None:
                value = not current
            if current == value:
                return
            target = replace(s, **{field.value: value})
            if field in _SWITCH_WRITES:
                wire, payload, fields = _SWITCH_WRITES[field], bytes((value,)), (field.value,)
            elif field in _RADAR_WRITES:
                if not s.power or not s.seat_enabled:
                    raise ValueError("Turn on lamp power and seat sensing before changing radar settings")
                wire, width = _RADAR_WRITES[field]
                payload, fields = value.to_bytes(width, "big"), (field.value,)
            elif field in (Setting.NIGHT_ENABLED, Setting.NIGHT_START, Setting.NIGHT_END):
                await self._sync_clock()
                wire = p.NIGHT_LIGHT
                fields = ("night_enabled", "night_start", "night_end")
                payload = bytes((target.night_enabled,)) + p.encode_time(target.night_start) + p.encode_time(target.night_end)
            else:
                wire, fields = p.DELAY_OFF, ("delay_enabled", "delay_minutes")
                payload = bytes((target.delay_enabled, target.delay_minutes))
            await self._mutate(wire, payload, lambda new: all(
                getattr(new, item) == getattr(target, item) for item in fields
            ))

    async def _read_faults(self) -> p.Faults:
        result = p.parse_faults(await self.client.request(p.READ_FAULTS, b"", p.FAULTS_REPLY))
        if self.faults != result:
            self.faults = result
            self._state_changed(self.state)
        return result

    async def async_read_faults(self) -> p.Faults:
        async with self.client.transaction():
            return await self._read_faults()

    async def _read_schedules(self, *, reconcile: bool = False) -> p.ScheduleTable:
        try:
            reply = await self.client.request(p.READ_SCHEDULES, b"\xff", p.SCHEDULES_REPLY, reconcile=reconcile)
        except LampUnavailable as err:
            if reconcile:
                raise ScheduleChangeUnconfirmed from err
            raise
        return p.parse_schedules(reply)

    async def async_get_schedules(self) -> p.ScheduleTable:
        async with self.client.transaction():
            return await self._read_schedules()

    @staticmethod
    def _find_schedule(table: p.ScheduleTable, schedule_id: int) -> p.Schedule:
        schedule = table.by_id(schedule_id)
        if schedule is None:
            raise ValueError("schedule not found or its ID is ambiguous")
        return schedule

    async def _write_schedule(self, before, schedule_id, wire, payload, desired):
        # Check the actual slot instead of resending a write after losing its link.
        short = self.client.disconnect_on_idle
        reconnecting = False
        try:
            await self._ack(wire, payload)
        except LampSessionChanged:
            raise
        except LampUnavailable:
            reconnecting = True
        protected = sorted(record.raw for record in before.records if record.id != schedule_id)
        for delay in (0, 0.12, 0.25):
            if delay:
                await asyncio.sleep(delay)
            try:
                after = await self._read_schedules(reconcile=not short or reconnecting)
            except LampUnavailable:
                if not short or reconnecting:
                    raise
                reconnecting = True
                after = await self._read_schedules(reconcile=True)
            other = sorted(record.raw for record in after.records if record.id != schedule_id)
            if before.capacity != after.capacity or protected != other:
                raise LampError("other schedules changed during the operation")
            actual = after.by_id(schedule_id)
            if desired is None:
                if not any(record.id == schedule_id for record in after.records):
                    return None
            elif actual is not None and actual.spec == desired:
                return actual
            if short and reconnecting:
                break
        raise ScheduleChangeUnconfirmed

    async def _save_schedule(self, before, schedule_id, spec):
        payload = spec.encode(schedule_id)
        canonical = replace(spec, weekdays=tuple(sorted(set(spec.weekdays))))
        await self._sync_clock()
        return await self._write_schedule(before, schedule_id, p.WRITE_SCHEDULE, payload, canonical)

    async def async_create_schedule(self, spec: p.ScheduleSpec) -> p.Schedule:
        async with self.client.transaction():
            before = await self._read_schedules()
            schedule_id = before.first_free_id()
            if schedule_id is None:
                raise ValueError("the lamp schedule table is full")
            return await self._save_schedule(before, schedule_id, spec)

    async def async_update_schedule(self, schedule_id: int, spec: p.ScheduleSpec) -> p.Schedule:
        async with self.client.transaction():
            before = await self._read_schedules()
            self._find_schedule(before, schedule_id)
            return await self._save_schedule(before, schedule_id, spec)

    async def async_set_schedule_enabled(self, schedule_id: int, enabled: bool) -> None:
        async with self.client.transaction():
            before = await self._read_schedules()
            current = self._find_schedule(before, schedule_id).spec
            if current is None:
                raise ValueError("this schedule type cannot be enabled or disabled safely")
            if current.enabled == enabled:
                return
            if enabled:
                await self._sync_clock()
            await self._write_schedule(
                before, schedule_id, p.ENABLE_SCHEDULE, bytes((schedule_id, enabled)),
                replace(current, enabled=enabled),
            )

    async def async_delete_schedule(self, schedule_id: int) -> None:
        async with self.client.transaction():
            before = await self._read_schedules()
            self._find_schedule(before, schedule_id)
            await self._write_schedule(before, schedule_id, p.DELETE_SCHEDULE, bytes((schedule_id,)), None)
