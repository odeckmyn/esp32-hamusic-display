"""Les deux entités du contrat d'affichage. Chacune porte un seul attribut `doc` (JSON)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .engine import HamusicEngine


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    engine: HamusicEngine = entry.runtime_data
    async_add_entities([NowSensor(engine, entry), PresetsSensor(engine, entry)])


class _Base(SensorEntity):
    _attr_should_poll = False
    _attr_has_entity_name = False
    # Documents techniques, refaits à chaque changement : inutile de les garder dans l'historique
    _unrecorded_attributes = frozenset({"doc"})
    _key = ""

    def __init__(self, engine: HamusicEngine, entry: ConfigEntry) -> None:
        self.engine = engine
        self._attr_unique_id = f"{entry.entry_id}_{self._key}"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.engine.add_listener(self.async_write_ha_state))


class NowSensor(_Base):
    """sensor.hamusic_now : ce qui joue, prêt à afficher."""

    _key = "now"
    _attr_name = "HAMusic now"
    _attr_icon = "mdi:music-box"

    @property
    def native_value(self) -> str:
        return self.engine.now.state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"doc": self.engine.now_doc}


class PresetsSensor(_Base):
    """sensor.hamusic_presets : la grille des stations. L'état est la révision du document."""

    _key = "presets"
    _attr_name = "HAMusic presets"
    _attr_icon = "mdi:radio"

    @property
    def native_value(self) -> str:
        return self.engine.presets_rev

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"doc": self.engine.presets_doc, "count": len(self.engine.stations)}
