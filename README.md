# Suomen hiihtoladut for Home Assistant

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="images/dark_logo.png">
    <img src="images/logo.png" alt="Suomen hiihtoladut" width="480">
  </picture>
</p>

[![Validate](https://github.com/PilcQ/ha-suomen-hiihtoladut/actions/workflows/validate.yml/badge.svg)](https://github.com/PilcQ/ha-suomen-hiihtoladut/actions/workflows/validate.yml)
[![Tests](https://github.com/PilcQ/ha-suomen-hiihtoladut/actions/workflows/tests.yml/badge.svg)](https://github.com/PilcQ/ha-suomen-hiihtoladut/actions/workflows/tests.yml)
[![Marketplace](https://img.shields.io/badge/Marketplace-Default-41BDF5.svg?logo=homeassistant&logoColor=white)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=PilcQ&repository=ha-suomen-hiihtoladut&category=integration)
[![Release](https://img.shields.io/github/v/release/PilcQ/ha-suomen-hiihtoladut)](https://github.com/PilcQ/ha-suomen-hiihtoladut/releases)
[![License](https://img.shields.io/github/license/PilcQ/ha-suomen-hiihtoladut)](LICENSE)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.11%2B-blue.svg?logo=homeassistant)](https://www.home-assistant.io/)
[![Installations](https://img.shields.io/badge/dynamic/json?color=41BDF5&logo=home-assistant&label=installations&cacheSeconds=15600&url=https://analytics.home-assistant.io/custom_integrations.json&query=$.hiihtoladut.total)](https://analytics.home-assistant.io/)
[![Downloads](https://img.shields.io/github/downloads/PilcQ/ha-suomen-hiihtoladut/total?label=downloads)](https://github.com/PilcQ/ha-suomen-hiihtoladut/releases)
[![Last commit](https://img.shields.io/github/last-commit/PilcQ/ha-suomen-hiihtoladut)](https://github.com/PilcQ/ha-suomen-hiihtoladut/commits/main)
[![Issues](https://img.shields.io/github/issues/PilcQ/ha-suomen-hiihtoladut)](https://github.com/PilcQ/ha-suomen-hiihtoladut/issues)
[![Stars](https://img.shields.io/github/stars/PilcQ/ha-suomen-hiihtoladut?style=flat)](https://github.com/PilcQ/ha-suomen-hiihtoladut/stargazers)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-pilcq-FFDD00?logo=buymeacoffee&logoColor=black)](https://www.buymeacoffee.com/pilcq)

Follow the condition of Finnish cross-country ski trails in Home Assistant: is the trail open, when was it last groomed, and which style it is groomed for. Get a notification on your phone as soon as your local trail has been groomed.

> **Suomeksi:** Integraatio tuo kotikuntasi latujen kunnon ja viimeisimmän kunnostusajan Home Assistantiin, jotta saat ilmoituksen heti, kun lähilatu on ajettu. Löydät sen Home Assistantin Marketplacesta nimellä **Suomen hiihtoladut**.

> 🌐 **Suomeksi, kuvien kanssa:** [mitä integraatio tekee ja miten saat sen käyttöön](https://www.kulppalabs.fi/home-assistant/suomen-hiihtoladut/) · *Introduction in Finnish at Kulppa Labs*

## Data sources

The integration is modular: every data source is a provider behind one shared interface.

| Source | Coverage | Status |
| --- | --- | --- |
| Ulkoliikunta.fi / Palvelukartta API | Helsinki, Espoo, Vantaa, Kirkkonummi, Vihti, Tuusula, Inkoo | ✅ Supported |
| Fluent Outdoors | 45 municipalities and resorts, e.g. Oulu, Jyväskylä, Kuopio, Rovaniemi, Kuusamo (Ruka), Sotkamo (Vuokatti), Joensuu, Mikkeli, Kouvola, Hyvinkää | ✅ Supported (unofficial endpoints) |
| Municipal Tekla (Trimble) OGC WFS map services | Riihimäki (trail segments in use / not in use, updated hourly); other towns using the same service can be added with a few lines | ✅ Supported |
| Finnish Meteorological Institute | Snow depth, current weather, hourly forecast and measured UV index (as a backup) | ✅ Supported |
| [Open-Meteo](https://open-meteo.com/) (Copernicus CAMS) | UV index forecast. No API key. The area's approximate coordinates are sent to the service, a few times a day | ✅ Supported |

Data is fetched straight from each source, by default every 30 minutes (hourly for the map services, which update once an hour), so the services are not loaded needlessly.

The last successful answer of every source is kept on disk. Home Assistant shows it at once when it starts and fetches new data in the background, so a slow source never delays the start. When a source does not answer, the last known data stays visible, and the **Data fetched** sensor and the card tell how old it is. Only the UV index disappears when its forecast is over a day old and no measurement is available.

The map services report each short trail segment separately. A trail counts as open when at least 60 % of its length, or at least 2 km, is in use, so a single stray segment does not flip the status.

### When an open trail is shown as unknown

Some sources leave a trail "in use" for weeks, or do not tell when it was last checked. The integration therefore compares every open trail with the measurements of the nearest Finnish Meteorological Institute station. The status becomes `unknown` when all of these are true:

- there is no natural snow left at the station
- the average temperature of the last three days is above zero
- the source has not reported grooming or a checked condition within three days

The trail is not shown as closed, because artificial snow can outlast natural snow. What the source says is kept in the `source_status` attribute, and the card shows the trail as *Uncertain*. The status returns by itself when the weather or the source's data changes.

## Entities

Each followed trail becomes a device with these sensors:

| Sensor | Description |
| --- | --- |
| Status | `groomed` (maintained in the last 24 h), `open`, `closed` or `unknown`. Attributes: `last_groomed`, `style`, `length_km`, `lit`, `condition`, `condition_updated`, `notes`, `description`, `map_url`, `maintenance_source`, `limitation` (`prepared`: base laid but no tracks yet, `poor`: poor condition; the trail is still open), `source_status` (only when [the status is in doubt](#when-an-open-trail-is-shown-as-unknown)) |
| Last groomed | Timestamp of the latest grooming, ready for automations |
| In use (binary sensor) | `on` when the trail is open or groomed, `off` when closed. Attributes: `open_km`, `length_km`, `area_weather_entity` |
| Open km | Kilometres of the trail in use now (counted per segment where the source reports segments, otherwise the whole length of an open trail) |
| Last opened | When the trail last changed from closed to open. The sources do not report this, so it is inferred from status changes and kept over restarts; it stays unknown until an opening is seen |

Each area also gets a **Data fetched** sensor (when the trail source last answered; its `source_ok` attribute is `false` when the latest attempt failed), a **Trails open km** sensor (sum over the followed trails, with `trails_open` and `trails_total` attributes), a **Snow depth** sensor (cm; if the local station does not measure snow, the nearest one within 60 km is used) and a **weather** entity (temperature, wind, humidity, condition and a 24 h hourly forecast) from Finnish Meteorological Institute open data.

The **UV index** sensor shows the UV index of the moment as a whole number, forecast for the area's own coordinates with clouds included. Attributes: `level` (`low`, `moderate` from 3, `high` from 6, `very_high` from 8), `peak_today`, `peak_time` and `source`. The forecast is the Copernicus (CAMS) model from [Open-Meteo](https://open-meteo.com/), whose grid is about 45 km, so it describes the area rather than a single trail. If it cannot be fetched, the sensor uses the latest measurement of the nearest of FMI's five UV stations (at most 300 km away), and tells its `station`, `distance_km` and `observed`.

Compared with the measurements of those five stations in 2026, the forecast was closer than the nearest other station: the average error was 0.25 instead of 0.28 in March–April and 0.49 instead of 0.77 in May–July. In the same spring the index reached 3 in Southern Finland from mid-April, but not at all in Sodankylä before May. Snow reflects UV, so your real exposure on a trail is higher than the index suggests.

### Notices when a source breaks

Some of the sources have no official API, so they can change in the middle of the season. The last known data stays visible. When a problem has lasted for at least three hours, a notice appears in **Settings → Repairs**:

| Notice | Meaning |
| --- | --- |
| Trail data cannot be fetched | The service does not answer. Usually a temporary outage |
| The trail data has changed | The service answers, but in a form the integration does not know. An update of the integration is needed |
| A followed trail is missing | The source has renamed or removed a trail you follow |

The notices disappear by themselves when the data is fine again. Short outages raise no notice.

### Blueprint: notify when a trail opens

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FPilcQ%2Fha-suomen-hiihtoladut%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fhiihtoladut%2Flatu_avattu.yaml)

Pick the trails (their *In use* sensors) and your phone, and you get a notification such as **"Riuttan kuntorata, tykkilatu auki, −4 °C"** when a trail opens. The temperature comes from the trail area's FMI weather entity unless you choose another one. Source: [`blueprints/automation/hiihtoladut/latu_avattu.yaml`](blueprints/automation/hiihtoladut/latu_avattu.yaml).

### Blueprint: UV warning

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FPilcQ%2Fha-suomen-hiihtoladut%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fhiihtoladut%2Fuv_varoitus.yaml)

Pick the area's *UV index* sensor and your phone, and you get a notification in the morning (at 8:00 by default) if the index is forecast to reach your limit (default 3) that day. If it reaches the limit unexpectedly later, you are notified then. At most one notification a day. You can also limit it to days when one of your trails is in use. Source: [`blueprints/automation/hiihtoladut/uv_varoitus.yaml`](blueprints/automation/hiihtoladut/uv_varoitus.yaml).

### Blueprint: notify when a trail is groomed

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FPilcQ%2Fha-suomen-hiihtoladut%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fhiihtoladut%2Flatu_kunnostettu.yaml)

Pick the trails (their *Last groomed* sensors) and your phone, and you get a notification when a newer grooming time appears. Source: [`blueprints/automation/hiihtoladut/latu_kunnostettu.yaml`](blueprints/automation/hiihtoladut/latu_kunnostettu.yaml).

The same as a plain automation, if you want to edit it yourself:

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
show_notes: true
```

When Home Assistant is in Finnish, the entity IDs are Finnish too: `sensor.puijon_ensilumenlatu_1_5_km_tila`.

| Option | Description |
| --- | --- |
| `entities` | **Required.** Status sensors of the trails to show. If a sensor's entity ID changes later, the card finds it by itself |
| `sort` | Show open trails first, the latest groomed on top, and closed trails last (default `true`). `false` keeps your own order |
| `title` | Card title (default "Hiihtoladut" / "Ski trails") |
| `snow_entity` | Snow depth sensor shown in the header (default: the first trail's area) |
| `weather_entity` | Weather entity shown in the header (default: the first trail's area; any weather entity works) |
| `show_notes` | Show maintenance notes (default `true`) |
| `show_uv` | Show the UV warning (default `true`) |
| `uv_entity` | UV index sensor (default: the first trail's area) |
| `uv_min` | Lowest UV index to warn about (default `3`). The card shows nothing about UV when neither the current index nor today's coming peak reaches it |

The dot next to the grooming time shows freshness: green within 4 h, teal within 12 h, blue within 48 h, grey after that. Tap a trail for its history, or **Map** to open it on the map of the source (for Riihimäki, the city map at the trail, with the ski trails turned on). An open trail without tracks or in poor condition is shown in orange as *Base only* or *Poor*. When a source does not answer, the card says so and tells the age of the data it shows.

When the UV index is at least 3, or will be later today, the header shows it in yellow (3–5), orange (6–7) or red (8+), and a short note under the header tells how to protect yourself.

<p align="center"><img src="images/card-uv.png" alt="Hiihtoladut card with a UV warning: today's highest UV index is 4 at 13:00" width="420"></p>

## Installation

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=PilcQ&repository=ha-suomen-hiihtoladut&category=integration)

The integration is in the default catalog of the Home Assistant Marketplace, so no custom repository is needed. The Marketplace is built into Home Assistant 2026.11 and later.

1. Click the button above, or in Home Assistant go to **Settings → Marketplace** and search for **Suomen hiihtoladut**.
2. Install the integration.
3. Go to **Settings → Devices & services → Add integration** and pick **Suomen hiihtoladut**, or click:

   [![Open your Home Assistant instance and start setting up the integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=hiihtoladut)

4. Choose your municipality or resort (type to search; the data source follows from it) and tick the trails you want to follow.

You can change the followed trails and the update interval later from the integration's **Configure** menu.

To switch to another municipality or source, open the menu (⋮) of the area and pick **Reconfigure**. The weather, snow depth and *Trails open km* entities keep their entity IDs. The trails of the old area are removed, so update the automations and cards that use them. To follow several areas, add the integration again instead.

### Manual installation

Download `hiihtoladut.zip` from the [latest release](https://github.com/PilcQ/ha-suomen-hiihtoladut/releases/latest), unzip it into `config/custom_components/hiihtoladut/` and restart Home Assistant. The dashboard card is included in the zip.

## Troubleshooting

| Problem | What to do |
| --- | --- |
| "Could not reach the data source" | The municipality's service may be down. Try again later. |
| A notice in **Settings → Repairs** | See [Notices when a source breaks](#notices-when-a-source-breaks). If the trail data has changed, update the integration, or report the problem with the diagnostics. |
| The card says the source does not answer | The last known data is shown until the service works again. You do not need to do anything. |
| A municipality is missing from the setup list | Its service does not answer now; the form names the service. Try again later. |
| A trail is `unknown` | The source does not report a status for it at the moment, or its "open" [is in doubt after a thaw](#when-an-open-trail-is-shown-as-unknown). |
| A followed trail is missing | The source has removed or renamed it. Pick the trails again under **Configure**. The missing trail is dropped when you save. |
| **Configure** says the area is not loaded | The source did not answer when the area was added. Setup is retried automatically; try again when the area works. |
| **Configure** says the source lists no trails | The source returned an empty list, often only for a while. Your followed trails are kept; try again later. |
| The card says a trail is not found | The trail was removed, or its entity ID changed in a way the card cannot follow. Pick the trail again in the card settings. |
| An automation stopped after an entity ID changed | The card follows a changed ID, but automations do not. Pick the sensor again in the automation. |
| The card does not show up | Reload the page without the cache (Ctrl+F5), or restart the mobile app. |

When you report a problem, you can attach the diagnostics: the menu (⋮) of the area → **Download diagnostics**. It also works when the source is down. The file names the area and the trails you follow, tells when the source last worked and describes the structure of its latest responses, but holds no coordinates.

## Removal

1. Remove the trail cards from your dashboards.
2. **Settings → Devices & services → Suomen hiihtoladut**: delete each area from its menu (⋮).
3. Remove the integration in the Marketplace. If you installed it by hand, delete the folder `config/custom_components/hiihtoladut`.
4. Restart Home Assistant.

## Development

```bash
pip install -r requirements_test.txt
pytest
ruff check . && ruff format --check .
```

A new data source is a class that subclasses `TrailProvider` in `custom_components/hiihtoladut/providers/` and is registered with `@register`. Pull requests for new municipalities are welcome.

## Data licences

- UV index forecast: [Weather data by Open-Meteo.com](https://open-meteo.com/), [CC BY 4.0](https://open-meteo.com/en/licence). Generated using Copernicus Atmosphere Monitoring Service information 2026. The value of the moment is interpolated between the hours and rounded. Open-Meteo's free service is for non-commercial use, such as home automation.
- Snow depth, weather and UV measurements: Finnish Meteorological Institute open data, CC BY 4.0.

## Disclaimer

This is a community project. It is not affiliated with the municipalities or the services whose data it reads. Trail data is only as up to date as the source.

## Support

More integrations and phone apps for Finland: [Kulppa Labs](https://www.kulppalabs.fi/home-assistant/).

If you run into a problem or want support for your municipality, please [open an issue](https://github.com/PilcQ/ha-suomen-hiihtoladut/issues).

If this integration is useful to you, you can support its development:

<a href="https://www.buymeacoffee.com/pilcq"><img src="https://img.buymeacoffee.com/button-api/?text=Buy me a coffee&emoji=☕&slug=pilcq&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff" alt="Buy me a coffee" /></a>
