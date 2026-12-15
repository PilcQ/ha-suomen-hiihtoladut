# Suomen hiihtoladut for Home Assistant

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/dark_logo.png">
    <img src="images/logo.png" alt="Suomen hiihtoladut" width="480">
  </picture>
</p>

[![Validate](https://github.com/PilcQ/ha-suomen-hiihtoladut/actions/workflows/validate.yml/badge.svg)](https://github.com/PilcQ/ha-suomen-hiihtoladut/actions/workflows/validate.yml)
[![Tests](https://github.com/PilcQ/ha-suomen-hiihtoladut/actions/workflows/tests.yml/badge.svg)](https://github.com/PilcQ/ha-suomen-hiihtoladut/actions/workflows/tests.yml)
[![Marketplace](https://img.shields.io/badge/Home%20Assistant-Marketplace-41BDF5.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=PilcQ&repository=ha-suomen-hiihtoladut&category=integration)
[![Release](https://img.shields.io/github/v/release/PilcQ/ha-suomen-hiihtoladut)](https://github.com/PilcQ/ha-suomen-hiihtoladut/releases)
[![License](https://img.shields.io/github/license/PilcQ/ha-suomen-hiihtoladut)](LICENSE)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.11%2B-blue.svg?logo=homeassistant)](https://www.home-assistant.io/)
[![Installations](https://img.shields.io/badge/dynamic/json?color=41BDF5&logo=home-assistant&label=installations&cacheSeconds=15600&url=https://analytics.home-assistant.io/custom_integrations.json&query=$.hiihtoladut.total)](https://analytics.home-assistant.io/)
[![Last commit](https://img.shields.io/github/last-commit/PilcQ/ha-suomen-hiihtoladut)](https://github.com/PilcQ/ha-suomen-hiihtoladut/commits/main)
[![Issues](https://img.shields.io/github/issues/PilcQ/ha-suomen-hiihtoladut)](https://github.com/PilcQ/ha-suomen-hiihtoladut/issues)
[![Stars](https://img.shields.io/github/stars/PilcQ/ha-suomen-hiihtoladut?style=flat)](https://github.com/PilcQ/ha-suomen-hiihtoladut/stargazers)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-pilcq-FFDD00?logo=buymeacoffee&logoColor=black)](https://www.buymeacoffee.com/pilcq)

Follow the condition of Finnish cross-country ski trails in Home Assistant: is the trail open, when was it last groomed, and which style it is groomed for. Get a notification on your phone as soon as your local trail has been groomed.

> **Suomeksi:** Integraatio tuo kotikuntasi latujen kunnon ja viimeisimmän kunnostusajan Home Assistantiin, jotta saat ilmoituksen heti, kun lähilatu on ajettu.

## Data sources

The integration is modular: every data source is a provider behind one shared interface.

| Source | Coverage | Status |
| --- | --- | --- |
| Ulkoliikunta.fi / Palvelukartta API | Helsinki, Espoo, Vantaa, Kirkkonummi, Vihti, Tuusula, Inkoo | ✅ Supported |
| Fluent Outdoors | 45 municipalities and resorts, e.g. Oulu, Jyväskylä, Kuopio, Rovaniemi, Kuusamo (Ruka), Sotkamo (Vuokatti), Joensuu, Mikkeli, Kouvola, Hyvinkää | ✅ Supported (unofficial endpoints) |
| Riihimäki map service | Riihimäki | Waiting for the city's seasonal maintenance layer |
| Finnish Meteorological Institute | Snow depth, current weather and hourly forecast | ✅ Supported |

Data is fetched straight from each source, by default every 30 minutes, so the services are not loaded needlessly.

## Entities

Each followed trail becomes a device with these sensors:

| Sensor | Description |
| --- | --- |
| Status | `groomed` (maintained in the last 24 h), `open`, `closed` or `unknown`. Attributes: `last_groomed`, `style`, `length_km`, `lit`, `condition`, `condition_updated`, `notes`, `description`, `maintenance_source` |
| Last groomed | Timestamp of the latest grooming, ready for automations |

Each area also gets a **Snow depth** sensor (cm) and a **weather** entity (temperature, wind, humidity, condition and a 24 h hourly forecast) from Finnish Meteorological Institute open data.

### Example automation

```yaml
automation:
  - alias: "Local trail groomed"
    triggers:
      - trigger: state
        entity_id: sensor.paloheina_5_km_last_groomed
    actions:
      - action: notify.mobile_app_phone
        data:
          message: "The trail was groomed at {{ trigger.to_state.state | as_timestamp | timestamp_custom('%H:%M') }}"
```

## Dashboard card

The integration ships its own dashboard card, loaded automatically: no separate install and no resource to add.

<p align="center"><img src="images/card.png" alt="Hiihtoladut card" width="420"></p>

Add it from the dashboard editor (**Add card → Suomen hiihtoladut**) and pick the trails in the visual editor, or use YAML:

```yaml
type: custom:hiihtoladut-card
title: Lähiladut
entities:
  - sensor.puijon_ensilumenlatu_1_5_km_status
  - sensor.malmin_lentokentan_latu_5_1_km_status
snow_entity: sensor.kuopio_snow_depth
weather_entity: weather.kuopio
show_notes: true
```

| Option | Description |
| --- | --- |
| `entities` | **Required.** Status sensors of the trails to show |
| `title` | Card title (default "Hiihtoladut" / "Ski trails") |
| `snow_entity` | Snow depth sensor shown in the header |
| `weather_entity` | Weather entity whose symbol and temperature are shown in the header (any weather entity works) |
| `show_notes` | Show maintenance notes (default `true`) |

The dot next to the grooming time shows freshness: green within 4 h, teal within 12 h, blue within 48 h, grey after that. Tap a trail for its history.

## Installation

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=PilcQ&repository=ha-suomen-hiihtoladut&category=integration)

1. Click the button above, or in Home Assistant go to **Settings → Marketplace** and search for **Suomen hiihtoladut**.
2. Install the integration.
3. Go to **Settings → Devices & services → Add integration** and pick **Suomen hiihtoladut**, or click:

   [![Open your Home Assistant instance and start setting up the integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hiihtoladut)

4. Choose the data source, your municipality or resort, and tick the trails you want to follow.

You can change the followed trails and the update interval later from the integration's **Configure** menu.

### Manual installation

Copy `custom_components/hiihtoladut` into your Home Assistant `config/custom_components/` folder and restart Home Assistant.

## Development

```bash
pip install -r requirements_test.txt
pytest
ruff check . && ruff format --check .
```

A new data source is a class that subclasses `TrailProvider` in `custom_components/hiihtoladut/providers/` and is registered with `@register`. Pull requests for new municipalities are welcome.

## Disclaimer

This is a community project. It is not affiliated with the municipalities or the services whose data it reads. Trail data is only as up to date as the source.

## Support

If you run into a problem or want support for your municipality, please [open an issue](https://github.com/PilcQ/ha-suomen-hiihtoladut/issues).

If this integration is useful to you, you can support its development:

<a href="https://www.buymeacoffee.com/pilcq"><img src="https://img.buymeacoffee.com/button-api/?text=Buy me a coffee&emoji=☕&slug=pilcq&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff" alt="Buy me a coffee" /></a>
