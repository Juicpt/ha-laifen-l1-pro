"""Wire encoding for the Laifen FL71 FF02 characteristic."""
from dataclasses import dataclass
from datetime import datetime, time
from enum import IntEnum, StrEnum
from functools import reduce
from operator import xor

SERVICE_UUID = "0000ff01-0000-1000-8000-00805f9b34fb"
CHARACTERISTIC_UUID = "0000ff02-0000-1000-8000-00805f9b34fb"
MODEL = b"\x03\x71"

READ_MODEL, MODEL_REPLY = 0x4102, 0xC102
READ_STATUS, STATUS_REPLY = 0x4103, 0x8103
READ_VERSION, VERSION_REPLY = 0x4104, 0xC104
READ_SCHEDULES, SCHEDULES_REPLY = 0x4311, 0x8311
READ_FAULTS, FAULTS_REPLY = 0x7005, 0xB005
SYNC_CLOCK, MASTER = 0x0105, 0x0108
UPPER_POWER, UPPER_BRIGHTNESS = 0x0301, 0x0302
LOWER_POWER, LOWER_BRIGHTNESS = 0x0303, 0x0304
COLOR_TEMPERATURE, SET_SCENE = 0x0305, 0x0306
SEAT, SEAT_DISTANCE, SEAT_HOLD = 0x0308, 0x0309, 0x030A
KEY_SOUND, AUTO_BRIGHTNESS, DAYLIGHT = 0x030B, 0x030C, 0x030D
NIGHT_LIGHT, DELAY_OFF = 0x030F, 0x0310
WRITE_SCHEDULE, ENABLE_SCHEDULE, DELETE_SCHEDULE = 0x0311, 0x0312, 0x0313

MIN_KELVIN, MAX_KELVIN, KELVIN_STEP = 2900, 5700, 10
MIN_DELAY, MAX_DELAY = 5, 60
MIN_HOLD, MAX_HOLD = 10, 300
DISTANCES = (100, 150, 200)


@dataclass(frozen=True, slots=True)
class Frame:
    wire: int
    sequence: int
    payload: bytes


@dataclass(frozen=True, slots=True)
class Lighting:
    upper_on: bool
    upper_pct: int
    lower_on: bool
    lower_pct: int
    kelvin: int


class Scene(IntEnum):
    FREE = 0
    READING = 1
    SCREEN_READING = 2
    FOCUS = 3
    DRAWING = 4
    STORY_TIME = 5


PRESETS = {
    Scene.READING: Lighting(True, 100, True, 50, 4000),
    Scene.SCREEN_READING: Lighting(True, 100, True, 12, 4000),
    Scene.FOCUS: Lighting(False, 0, True, 50, 5000),
    Scene.DRAWING: Lighting(True, 100, True, 60, 5000),
    Scene.STORY_TIME: Lighting(True, 100, True, 25, 3000),
}


@dataclass(frozen=True, slots=True)
class LampState:
    name: str
    address: str
    power: bool
    upper_on: bool
    upper_pct: int
    lower_on: bool
    lower_pct: int
    kelvin: int
    seat_enabled: bool
    seat_distance: int
    seat_hold_seconds: int
    auto_brightness: bool
    daylight: bool
    night_enabled: bool
    night_start: time
    night_end: time
    delay_enabled: bool
    delay_minutes: int
    scene: int
    key_sound: bool

    @property
    def lighting(self) -> Lighting:
        return Lighting(self.upper_on, self.upper_pct, self.lower_on, self.lower_pct, self.kelvin)


class ScheduleMode(StrEnum):
    WINDOW = "window"
    TURN_ON = "turn_on"
    TURN_OFF = "turn_off"


class Repeat(StrEnum):
    ONCE = "once"
    DAILY = "daily"
    WEEKLY = "weekly"


SCHEDULE_MODES = (ScheduleMode.WINDOW, ScheduleMode.TURN_ON, ScheduleMode.TURN_OFF)


@dataclass(frozen=True, slots=True)
class ScheduleSpec:
    enabled: bool
    mode: ScheduleMode
    repeat: Repeat
    weekdays: tuple[int, ...] = ()
    start: time | None = None
    end: time | None = None

    def encode(self, schedule_id: int) -> bytes:
        needs_start = self.mode is not ScheduleMode.TURN_OFF
        needs_end = self.mode is not ScheduleMode.TURN_ON
        if (self.start is not None) != needs_start or (self.end is not None) != needs_end:
            raise ValueError("schedule times do not match the selected mode")
        mask = 0
        if self.repeat is Repeat.WEEKLY:
            if not self.weekdays or any(day not in range(7) for day in self.weekdays):
                raise ValueError("weekly schedules need weekdays from Monday to Sunday")
            mask = sum(1 << day for day in set(self.weekdays))
        elif self.weekdays:
            raise ValueError("weekdays only apply to weekly schedules")
        elif self.repeat is Repeat.DAILY:
            mask = 0x80
        return bytes((schedule_id, self.enabled, SCHEDULE_MODES.index(self.mode), mask)) + (
            encode_time(self.start or time()) + encode_time(self.end or time())
        )


@dataclass(frozen=True, slots=True)
class Schedule:
    id: int
    raw: bytes
    spec: ScheduleSpec | None


@dataclass(frozen=True, slots=True)
class ScheduleTable:
    capacity: int
    records: tuple[Schedule, ...]

    def first_free_id(self) -> int | None:
        used = {task.id for task in self.records}
        if len(self.records) >= self.capacity:
            return None
        return next((slot for slot in range(1, self.capacity + 1) if slot not in used), None)

    def by_id(self, schedule_id: int) -> Schedule | None:
        matches = [record for record in self.records if record.id == schedule_id]
        return matches[0] if len(matches) == 1 else None


@dataclass(frozen=True, slots=True)
class Faults:
    code: int
    light_sensor: bool
    radar: bool


def encode_request(wire: int, payload: bytes = b"") -> bytes:
    body = b"\xaa" + wire.to_bytes(2, "big") + b"\x00" + len(payload).to_bytes(2, "big") + payload
    return body + bytes((reduce(xor, body),))


def decode_notification(data: bytes) -> Frame:
    if len(data) < 7 or data[0] != 0x5A:
        raise ValueError("invalid notification header")
    if len(data) != 7 + int.from_bytes(data[4:6], "big"):
        raise ValueError("invalid notification length")
    if reduce(xor, data):
        raise ValueError("invalid notification checksum")
    return Frame(int.from_bytes(data[1:3], "big"), data[3], data[6:-1])


def parse_status(frame: Frame) -> LampState:
    p = frame.payload
    if frame.wire != STATUS_REPLY or len(p) != 43:
        raise ValueError("invalid complete status")
    return LampState(
        p[:15].split(b"\x00", 1)[0].decode("ascii"),
        p[15:21].hex(":").upper(),
        bool(p[21]), bool(p[22]), p[23], bool(p[24]), p[25], int.from_bytes(p[26:28], "big"),
        bool(p[28]), p[29], int.from_bytes(p[30:32], "big"),
        bool(p[32]), bool(p[33]), bool(p[34]), time(p[35], p[36]), time(p[37], p[38]),
        bool(p[39]), p[40], p[41], bool(p[42]),
    )


def parse_faults(frame: Frame) -> Faults:
    if frame.wire != FAULTS_REPLY or len(frame.payload) != 3:
        raise ValueError("invalid faults reply")
    code, light, radar = frame.payload
    return Faults(code, bool(light), bool(radar))


def _decode_schedule(record: bytes) -> ScheduleSpec | None:
    _, enabled, raw_mode, mask, sh, sm, eh, em = record
    if enabled not in (0, 1) or raw_mode >= len(SCHEDULE_MODES) or mask > 0x80:
        return None
    mode = SCHEDULE_MODES[raw_mode]
    repeat = Repeat.DAILY if mask == 0x80 else Repeat.WEEKLY if mask else Repeat.ONCE
    days = tuple(day for day in range(7) if mask & (1 << day))
    try:
        start = None if mode is ScheduleMode.TURN_OFF else time(sh, sm)
        end = None if mode is ScheduleMode.TURN_ON else time(eh, em)
    except ValueError:
        return None
    return ScheduleSpec(bool(enabled), mode, repeat, days, start, end)


def parse_schedules(frame: Frame) -> ScheduleTable:
    data = frame.payload
    if frame.wire != SCHEDULES_REPLY or not data or len(data) != 1 + 8 * data[0]:
        raise ValueError("invalid schedule table")
    records = []
    for offset in range(1, len(data), 8):
        record = data[offset:offset + 8]
        if record[0]:
            records.append(Schedule(record[0], record, _decode_schedule(record)))
    return ScheduleTable(data[0], tuple(records))


def encode_clock(value: datetime) -> bytes:
    return value.year.to_bytes(2, "big") + bytes(
        (value.month, value.day, value.hour, value.minute, value.second)
    )


def encode_time(value: time) -> bytes:
    if value.second or value.microsecond:
        raise ValueError("lamp times have minute resolution")
    return bytes((value.hour, value.minute))


def build_scene_payload(scene: Scene, lighting: Lighting | None = None) -> bytes:
    target = lighting if scene is Scene.FREE else PRESETS[scene]
    if target is None:
        raise ValueError("free mode requires current or requested lighting")
    return bytes((scene, target.upper_on, target.upper_pct, target.lower_on, target.lower_pct)) + (
        target.kelvin.to_bytes(2, "big")
    )
