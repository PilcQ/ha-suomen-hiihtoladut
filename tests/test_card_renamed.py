"""The card finds trails whose entity ID has changed. Runs the real card in Node."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

import pytest

from custom_components.hiihtoladut import CARD_PATH

HARNESS = Path(__file__).parent / "card_harness.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="needs Node.js")

OLD = "sensor.aa_kajaanin_sailolumilatu_tila"
NEW = "sensor.suomi_aa_kajaanin_sailolumilatu_tila"


def _hass(trails: dict[str, str], **attributes: Any) -> dict[str, Any]:
    """Home Assistant with status sensors, given as entity ID and device name."""
    return {
        "language": "fi",
        "areas": {"suomi": {"name": "Suomi"}, "piha": {"name": "Piha"}},
        "devices": {name: {"name": name, "name_by_user": None} for name in trails.values()},
        "entities": {
            entity_id: {
                "entity_id": entity_id,
                "platform": "hiihtoladut",
                "translation_key": "status",
                "device_id": name,
            }
            for entity_id, name in trails.items()
        },
        "states": {
            entity_id: {
                "state": "groomed",
                "attributes": {"friendly_name": f"{name} Tila", **attributes},
            }
            for entity_id, name in trails.items()
        },
    }


def _run(config: dict[str, Any], *steps: dict[str, Any]) -> list[dict[str, Any]]:
    result = subprocess.run(
        [NODE, str(HARNESS), str(CARD_PATH)],
        input=json.dumps({"config": config, "steps": steps}),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=True,
    )
    return json.loads(result.stdout)


def _html(config: dict[str, Any], *steps: dict[str, Any]) -> str:
    return _run(config, *steps)[-1]["html"]


@pytest.mark.parametrize(
    ("old", "new", "name"),
    [
        (OLD, NEW, "AA Kajaanin säilölumilatu"),  # the area was added to the ID
        (NEW, OLD, "AA Kajaanin säilölumilatu"),  # and removed
        (
            "sensor.piha_usmin_lenkki_90_km_p_tila",
            "sensor.suomi_usmin_lenkki_90_km_p_tila",
            "Usmin lenkki 9,0 km (P)",
        ),
        ("sensor.latu_5_1_km_status", "sensor.suomi_latu_5_1_km_tila", "Latu 5.1 km"),
    ],
)
def test_finds_trail_by_its_name(old: str, new: str, name: str) -> None:
    html = _html({"entities": [old]}, _hass({new: name}))
    assert f'data-entity="{new}"' in html
    assert "Latua ei löydy" not in html


def test_finds_trail_by_remembered_id() -> None:
    hass = _hass({"sensor.oma_latu": "Peltosaari"}, previous_entity_ids=["sensor.vanha"])
    assert 'data-entity="sensor.oma_latu"' in _html({"entities": ["sensor.vanha"]}, hass)


def test_does_not_guess_another_trail() -> None:
    """Showing the wrong trail would be worse than showing none."""
    # "Latu" is the end of "Iso latu", and "Piha iso" is not an area.
    html = _html({"entities": ["sensor.piha_iso_latu_tila"]}, _hass({"sensor.latu_tila": "Latu"}))
    assert "Latua ei löydy" in html
    # The same name in two municipalities.
    two = _hass({"sensor.suomi_latu_tila": "Latu", "sensor.piha_latu_tila": "Latu"})
    assert "Latua ei löydy" in _html({"entities": ["sensor.latu_tila"]}, two)


def test_missing_trail_is_explained() -> None:
    html = _html({"entities": [OLD]}, _hass({}))
    assert "Aa kajaanin sailolumilatu" in html
    assert "Valitse latu uudelleen kortin asetuksista" in html
    assert "Entiteettiä ei löydy" not in html


def test_old_and_new_id_give_one_row() -> None:
    html = _html({"entities": [OLD, NEW]}, _hass({NEW: "AA Kajaanin säilölumilatu"}))
    assert html.count('class="row ') == 1


def test_renamed_snow_sensor_falls_back_to_the_area() -> None:
    hass = _hass({NEW: "AA Kajaanin säilölumilatu"}, area_snow_entity="sensor.suomi_lumi")
    hass["states"]["sensor.suomi_lumi"] = {"state": "27", "attributes": {}}
    assert "27 cm" in _html({"entities": [OLD], "snow_entity": "sensor.lumi"}, hass)


def test_follows_a_rename_and_draws_only_when_needed() -> None:
    name = "AA Kajaanin säilölumilatu"
    renamed = _hass({NEW: name})
    before, unrelated, missing, found, again = _run(
        {"entities": [OLD]},
        _hass({OLD: name}),
        {"states": {"light.other": {"state": "on", "attributes": {}}}},
        {"remove": [OLD]},
        {"states": renamed["states"], "entities": renamed["entities"]},
        {"states": {"light.other": {"state": "off", "attributes": {}}}},
    )
    assert f'data-entity="{OLD}"' in before["html"]
    assert unrelated["draws"] == before["draws"]
    assert "Latua ei löydy" in missing["html"]
    assert f'data-entity="{NEW}"' in found["html"]
    assert again["draws"] == found["draws"]
