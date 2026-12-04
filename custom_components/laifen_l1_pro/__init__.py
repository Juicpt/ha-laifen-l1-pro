"""Independent local Bluetooth integration for the Laifen L1 Pro."""

from pathlib import Path

DEVICE_PAGE_URL = "/laifen_l1_pro/device-page.js"


async def async_setup(hass, config):
    from .services import register_actions

    register_actions(hass)
    if "frontend" in hass.config.components:
        from homeassistant.components.frontend import add_extra_js_url
        from homeassistant.components.http import StaticPathConfig

        module = Path(__file__).parent / "frontend" / "device-page.js"
        await hass.http.async_register_static_paths(
            [StaticPathConfig(DEVICE_PAGE_URL, str(module), cache_headers=False)]
        )
        add_extra_js_url(hass, DEVICE_PAGE_URL)

    return True


async def async_setup_entry(hass, entry):
    from .runtime import setup_entry

    return await setup_entry(hass, entry)


async def async_unload_entry(hass, entry):
    from .runtime import unload_entry

    return await unload_entry(hass, entry)
