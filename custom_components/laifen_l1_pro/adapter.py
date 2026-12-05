"""Resolve and connect the lamp through Home Assistant Bluetooth."""
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from .client import LampClient, LampUnavailable


def create_client(
    hass: HomeAssistant, address: str, *, disconnect_on_idle: bool = False, known_lamp: bool = False,
) -> LampClient:
    async def connect(disconnected):
        device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
        if device is None:
            try:
                advertisement = await bluetooth.async_process_advertisements(
                    hass,
                    lambda info: info.address.upper() == address.upper(),
                    {"address": address, "connectable": True},
                    bluetooth.BluetoothScanningMode.ACTIVE,
                    8,
                )
            except TimeoutError as err:
                raise LampUnavailable("no connectable advertisement for the lamp") from err
            device = advertisement.device
        return await establish_connection(
            BleakClientWithServiceCache,
            device,
            device.name or address,
            max_attempts=2,
            # FL71 needs BlueZ service discovery to finish before subscribing.
            use_services_cache=False,
            disconnected_callback=disconnected,
        )

    return LampClient(address, connect, disconnect_on_idle=disconnect_on_idle, known_lamp=known_lamp)
