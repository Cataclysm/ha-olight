"""Olight for Home Assistant (unofficial) — the Ostation 2 Pro over the local network.

One config entry is one station. No cloud, no vendor app running in the background: the station is
a Tuya protocol 3.5 device and everything happens on the LAN.
"""

from __future__ import annotations

from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_track_time_interval

from .const import CONF_DEVICE_ID, CONF_LOCAL_KEY, DOMAIN
from .coordinator import OstationCoordinator
from .entity import station_device_fields
from .protocol import SLOT_LABELS
from .tuya_client import HEARTBEAT_INTERVAL, OstationClient

# Debug-only entities that earlier versions created. Removed from the registry on setup so they
# don't linger as "no longer provided" after an update.
_RETIRED_KEYS = ("diagnostic", "telemetry_raw")
_RETIRED_SLOT_KEYS = ("byte12",)


def _remove_retired_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    registry = er.async_get(hass)
    dev = entry.data[CONF_DEVICE_ID]
    unique_ids = [f"{dev}_{k}" for k in _RETIRED_KEYS]
    unique_ids += [f"{dev}_slot{slot}_{k}" for slot in SLOT_LABELS for k in _RETIRED_SLOT_KEYS]
    for uid in unique_ids:
        if entity_id := registry.async_get_entity_id("sensor", DOMAIN, uid):
            registry.async_remove(entity_id)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.TIME,
]

type OlightConfigEntry = ConfigEntry[OstationCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: OlightConfigEntry) -> bool:
    """Set up one station."""
    client = OstationClient(
        entry.data[CONF_DEVICE_ID], entry.data[CONF_HOST], entry.data[CONF_LOCAL_KEY]
    )
    coordinator = OstationCoordinator(hass, client, entry.title)
    # Fail setup loudly if the station never answers: unlike a cloud outage this is almost always a
    # wrong local key or a changed IP, and the user needs to be told rather than left with a
    # silently empty device.
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    _remove_retired_entities(hass, entry)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    # The bays link to the station by its registry id, so the station has to exist before any
    # platform registers a bay.
    coordinator.station_device_id = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, **station_device_fields(entry)
    ).id
    # The station drops a quiet socket well inside the poll interval; a keep-alive on HA's own
    # timer stops with the entry, unlike a thread.
    entry.async_on_unload(async_track_time_interval(
        hass, coordinator.async_heartbeat, timedelta(seconds=HEARTBEAT_INTERVAL)))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OlightConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        coordinator = hass.data[DOMAIN].pop(entry.entry_id, None)
        if coordinator is not None:
            await coordinator.async_shutdown()
    return ok
