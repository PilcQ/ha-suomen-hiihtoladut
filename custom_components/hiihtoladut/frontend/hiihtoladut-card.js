/*
 * Suomen hiihtoladut card for Home Assistant.
 * Shipped with the hiihtoladut integration and loaded automatically.
 *
 *   type: custom:hiihtoladut-card
 *   title: Lähiladut            # optional
 *   entities:                   # status sensors of the integration
 *     - sensor.puijon_ensilumenlatu_1_5_km_status
 *   snow_entity: sensor.kuopio_snow_depth   # optional, found automatically
 *   weather_entity: weather.kuopio          # optional, found automatically
 *   uv_entity: sensor.kuopio_uv_index       # optional, found automatically
 *   uv_min: 3                               # optional, lowest UV index to warn about
 *   sort: false                             # optional, keep the order of the entities
 */
const CARD_VERSION = "1.2.4";

const TEXT = {
  fi: {
    groomed: "Kunnostettu", open: "Avoinna", closed: "Suljettu", unknown: "Tuntematon", unsure: "Epävarma",
    unsure_note: "Lähteen mukaan avoinna, mutta tietoa ei ole vahvistettu ja lumi on sulanut suojasäässä.",
    never: "Ei kunnostustietoa", ago: "sitten", now: "juuri nyt",
    min: "min", h: "h", d: "pv",
    classic: "Perinteinen", freestyle: "Vapaa", both: "Perinteinen + vapaa",
    lit: "Valaistu", snow: "Lunta", title: "Hiihtoladut",
    pick: "Ei vielä latuja. Valitse kortin asetuksista seuraamiesi latujen Tila-sensorit.",
    prepared: "Pohjustettu", no_tracks: "Ei latu-uraa", map: "Kartta", poor: "Huono kunto", none: "Ei tietoa", f_sort: "Avoimet ladut ensin",
    down: "Lähde ei vastaa.", down_data: "Näytetään tiedot, jotka haettiin", down_empty: "Tietoja ei ole vielä saatu.",
    missing: "Latua ei löydy", missing_tip: "Latu on poistettu tai sen tunnus on vaihtunut. Valitse latu uudelleen kortin asetuksista.",
    f_title: "Otsikko", f_entities: "Ladut (Tila-sensorit)", f_snow: "Lumensyvyys (valinnainen)",
    f_notes: "Näytä huomiot", f_weather: "Sää (valinnainen)",
    updated: "Tiedot haettu", weather_by: "Sää",
    f_uv: "UV-indeksi (valinnainen)", f_uv_min: "UV-varoituksen raja", f_show_uv: "Näytä UV-varoitus",
    uv: "UV-indeksi", uv_peak: "UV-indeksi tänään enintään", at: "klo", uv_low: "heikko", uv_moderate: "kohtalainen", uv_high: "voimakas", uv_very_high: "hyvin voimakas",
    uv_low_tip: "Lumi heijastaa säteilyä", uv_moderate_tip: "Aurinkolasit ja suojakerroin, lumi heijastaa säteilyä",
    uv_high_tip: "Suojaudu auringolta, lumi heijastaa säteilyä", uv_very_high_tip: "Vältä keskipäivän aurinkoa",
  },
  en: {
    groomed: "Groomed", open: "Open", closed: "Closed", unknown: "Unknown", unsure: "Uncertain",
    unsure_note: "Open according to the source, but not confirmed, and the snow has melted in mild weather.",
    never: "No grooming data", ago: "ago", now: "just now",
    min: "min", h: "h", d: "d",
    classic: "Classic", freestyle: "Freestyle", both: "Classic + freestyle",
    lit: "Lit", snow: "Snow", title: "Ski trails",
    pick: "No trails yet. Pick the Status sensors of your trails in the card settings.",
    prepared: "Base only", no_tracks: "No tracks yet", map: "Map", poor: "Poor", none: "No data", f_sort: "Open trails first",
    down: "The source does not answer.", down_data: "Showing the data fetched", down_empty: "No data has been received yet.",
    missing: "Not found", missing_tip: "The trail was removed or its entity ID changed. Pick the trail again in the card settings.",
    f_title: "Title", f_entities: "Trails (Status sensors)", f_snow: "Snow depth (optional)",
    f_notes: "Show notes", f_weather: "Weather (optional)",
    updated: "Data fetched", weather_by: "Weather",
    f_uv: "UV index (optional)", f_uv_min: "UV warning limit", f_show_uv: "Show UV warning",
    uv: "UV index", uv_peak: "UV index peaks today at", at: "around", uv_low: "low", uv_moderate: "moderate", uv_high: "high", uv_very_high: "very high",
    uv_low_tip: "Snow reflects UV", uv_moderate_tip: "Sunglasses and sunscreen, snow reflects UV",
    uv_high_tip: "Protect yourself from the sun, snow reflects UV", uv_very_high_tip: "Avoid the midday sun",
  },
};

const STATUS = {
  groomed: { color: "#00b860", icon: "mdi:check-decagram" },
  open: { color: "#2d8cf0", icon: "mdi:ski-cross-country" },
  prepared: { color: "#e08a00", icon: "mdi:snowflake-alert" },
  poor: { color: "#e08a00", icon: "mdi:alert" },
  closed: { color: "#e5484d", icon: "mdi:close-octagon" },
  unknown: { color: "#8a94a6", icon: "mdi:help-circle" },
};

// Order of the rows: what can be skied now, then the doubtful, then the closed.
const RANK = { groomed: 0, open: 0, prepared: 1, poor: 1, unknown: 2, closed: 3 };

// Hours after which a measurement in the header tells its age.
const OLD_WEATHER = 3;
const OLD_SNOW = 12;

// Freshness colours, same idea as the municipal maps.
const AGE = [
  { hours: 4, color: "#00b860" },
  { hours: 12, color: "#00a3a3" },
  { hours: 48, color: "#2d8cf0" },
  { hours: Infinity, color: "#8a94a6" },
];

const WEATHER_ICON = {
  "clear-night": "mdi:weather-night", cloudy: "mdi:weather-cloudy", exceptional: "mdi:alert-circle-outline",
  fog: "mdi:weather-fog", hail: "mdi:weather-hail", lightning: "mdi:weather-lightning",
  "lightning-rainy": "mdi:weather-lightning-rainy", partlycloudy: "mdi:weather-partly-cloudy",
  pouring: "mdi:weather-pouring", rainy: "mdi:weather-rainy", snowy: "mdi:weather-snowy",
  "snowy-rainy": "mdi:weather-snowy-rainy", sunny: "mdi:weather-sunny", windy: "mdi:weather-windy",
  "windy-variant": "mdi:weather-windy-variant",
};

const UV_LEVELS = [[8, "very_high"], [6, "high"], [3, "moderate"], [0, "low"]];

// UV index and its level, or null when it is below the limit or missing.
// Before the day's peak, today's highest index warns already in the morning.
function uvInfo(st, min) {
  if (!st || ["unknown", "unavailable", ""].includes(st.state)) return null;
  let value = Math.round(Number(st.state));
  if (!Number.isFinite(value)) return null;
  let peakTime = null;
  if (value < min) {
    const time = new Date(st.attributes?.peak_time ?? NaN);
    if (!(time.getTime() > Date.now())) return null;
    value = Math.round(Number(st.attributes.peak_today));
    if (!Number.isFinite(value) || value < min) return null;
    peakTime = time;
  }
  return { value, peakTime, level: UV_LEVELS.find(([limit]) => value >= limit)?.[1] || "low" };
}

// Time of day in the format and time zone chosen in the user's profile.
function clock(date, hass) {
  const locale = hass.locale || {};
  const options = { hour: "numeric", minute: "2-digit" };
  if (locale.time_format === "12") options.hour12 = true;
  if (locale.time_format === "24") options.hourCycle = "h23";
  if (locale.time_zone === "server" && hass.config?.time_zone) options.timeZone = hass.config.time_zone;
  const language = locale.time_format === "system" ? undefined : locale.language || hass.language;
  return date.toLocaleTimeString(language, options);
}

const lang = (hass) => ((hass && hass.language) || "en").startsWith("fi") ? "fi" : "en";

function ageText(iso, t) {
  if (!iso) return { text: t.never, hours: null };
  const ms = Date.now() - new Date(iso).getTime();
  if (Number.isNaN(ms)) return { text: t.never, hours: null };
  const mins = Math.max(0, Math.round(ms / 60000));
  const hours = ms / 3600000;
  let text;
  if (mins < 2) text = t.now;
  else if (mins < 60) text = `${mins} ${t.min} ${t.ago}`;
  else if (hours < 24) text = `${Math.round(hours)} ${t.h} ${t.ago}`;
  else text = `${Math.round(hours / 24)} ${t.d} ${t.ago}`;
  return { text, hours };
}

// What the row shows: an open trail without tracks or in poor condition is not plain "open".
function rowStatus(st) {
  const limitation = st?.attributes?.limitation;
  if (["open", "groomed"].includes(st?.state) && STATUS[limitation]) return limitation;
  return STATUS[st?.state] ? st.state : "unknown";
}

// Whether the trail's name already tells its length ("Latu 5,1 km").
function nameHasLength(name, km) {
  return [...name.matchAll(/(\d+(?:[.,]\d+)?)\s*km\b/gi)].some((m) => Math.abs(Number(m[1].replace(",", ".")) - km) <= 0.2);
}

// Age of an old measurement, or nothing when it is recent or has no time.
function oldAge(st, limit, t) {
  const age = ageText(st?.attributes?.observed, t);
  return age.hours != null && age.hours > limit ? `<small>${esc(age.text)}</small>` : "";
}

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Text of the source, with every address as a link that shows only the site.
function linked(text) {
  return String(text).split(/(https?:\/\/[^\s<>"()]+)/i).map((part, i) => {
    if (i % 2 === 0) return esc(part);
    const end = part.match(/[.,;:!?]*$/)[0]; // punctuation of the sentence, not of the address
    const address = end ? part.slice(0, -end.length) : part;
    let site;
    try { site = new URL(address).hostname.replace(/^www\./, ""); } catch { return esc(part); }
    return `<a href="${esc(address)}" target="_blank" rel="noreferrer">${esc(site)}</a>${esc(end)}`;
  }).join("");
}

// Text as it appears in an entity id, by the same rules as Home Assistant.
const slug = (text) => String(text ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
  .replace(/(\d),(?=\d)/g, "$1").replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");

// Status sensor whose id used to be the given one, or null when none or several fit.
function renamedTrail(id, hass, statusIds) {
  const only = (ids) => (ids.length === 1 ? ids[0] : null);
  // The integration remembers the earlier ids of its sensors.
  const known = statusIds.filter((s) => hass.states[s]?.attributes?.previous_entity_ids?.includes(id));
  if (known.length) return only(known);
  // Renamed before it did: Home Assistant builds the id from the area (since 2026.8), the
  // trail and the sensor. Any other beginning may belong to another trail, so it does not fit.
  const areas = new Set(["", ...Object.values(hass.areas || {}).map((a) => `${slug(a.name)}_`)]);
  return only(statusIds.filter((s) => {
    const device = hass.devices?.[hass.entities[s].device_id];
    return [device?.name, device?.name_by_user].filter(Boolean).some((name) =>
      ["status", "tila"].some((key) => {
        const end = `${slug(name)}_${key}`;
        const object = String(id).replace(/^sensor\./, "");
        return object.endsWith(end) && areas.has(object.slice(0, -end.length));
      }));
  }));
}

class HiihtoladutCard extends HTMLElement {
  static getConfigForm() {
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        {
          name: "entities",
          required: true,
          selector: { entity: { multiple: true, filter: { integration: "hiihtoladut", domain: "sensor", device_class: "enum" } } },
        },
        { name: "snow_entity", selector: { entity: { filter: { integration: "hiihtoladut", device_class: "distance" } } } },
        { name: "weather_entity", selector: { entity: { domain: "weather" } } },
        { name: "sort", selector: { boolean: {} } },
        { name: "show_notes", selector: { boolean: {} } },
        { name: "show_uv", selector: { boolean: {} } },
        { name: "uv_entity", selector: { entity: { filter: { domain: "sensor" } } } },
        { name: "uv_min", selector: { number: { min: 1, max: 11, step: 1, mode: "box" } } },
      ],
      computeLabel: (s) => {
        const t = TEXT[lang(document.querySelector("home-assistant")?.hass)];
        return { title: t.f_title, entities: t.f_entities, snow_entity: t.f_snow, weather_entity: t.f_weather, sort: t.f_sort, show_notes: t.f_notes, show_uv: t.f_show_uv, uv_entity: t.f_uv, uv_min: t.f_uv_min }[s.name];
      },
    };
  }

  static getStubConfig(hass) {
    // Weather and snow depth come from the trails' own area automatically.
    // Entity ids follow the language of Home Assistant (_status, _tila), so they tell nothing.
    const isStatus = (s) => {
      const entry = hass.entities?.[s.entity_id];
      if (entry?.platform) return entry.platform === "hiihtoladut" && entry.translation_key === "status";
      return s.entity_id.startsWith("sensor.") && "last_groomed" in s.attributes && "style" in s.attributes;
    };
    const trails = Object.values(hass.states)
      .filter(isStatus)
      .slice(0, 3)
      .map((s) => s.entity_id);
    return { entities: trails, show_notes: true };
  }

  _area(kind) {
    // Explicit config wins while it exists; otherwise use the area of the first trail that has one.
    const configured = this._config?.[`${kind}_entity`];
    if (configured && this._hass?.states[configured]) return configured;
    for (const id of this._trails || []) {
      const hint = this._hass?.states[id]?.attributes?.[`area_${kind}_entity`];
      if (hint) return hint;
    }
    return undefined;
  }

  // Sensors that tell when each area of the card was last fetched.
  _fetchedIds() {
    const ids = (this._trails || []).map((id) => this._hass?.states[id]?.attributes?.area_fetched_entity);
    return [...new Set(ids.filter(Boolean))];
  }

  // The configured trails by their present ids: a renamed sensor is found by its old id.
  _findTrails() {
    const hass = this._hass;
    if (this._registry !== hass.entities) {
      this._registry = hass.entities;
      this._statusIds = Object.values(hass.entities || {})
        .filter((e) => e.platform === "hiihtoladut" && e.translation_key === "status").map((e) => e.entity_id);
    }
    const ids = this._config.entities.map((id) => (hass.states[id] ? id : renamedTrail(id, hass, this._statusIds) ?? id));
    return [...new Set(ids)];
  }

  // Everything the card shows from Home Assistant; it draws again only when one of these changes.
  _inputs() {
    const { states, language, locale, config } = this._hass;
    const ids = [...this._trails, this._area("snow"), this._area("weather"), this._area("uv"), ...this._fetchedIds()];
    return [language, locale, config?.time_zone, ...ids, ...ids.map((id) => states[id])];
  }

  _sorted() {
    const ids = this._trails;
    if (!this._config.sort) return ids;
    const key = (id) => {
      const st = this._hass.states[id];
      return [RANK[rowStatus(st)], -(new Date(st?.attributes?.last_groomed ?? 0).getTime() || 0)];
    };
    return ids.map((id) => [id, key(id)]).sort(([, a], [, b]) => a[0] - b[0] || a[1] - b[1]).map(([id]) => id);
  }

  setConfig(config) {
    // An empty list is fine: a new card has none, and then the card tells what to do.
    if (!config || (config.entities != null && !Array.isArray(config.entities))) {
      throw new Error("entities must be a list");
    }
    this._config = { sort: true, show_notes: true, show_uv: true, uv_min: 3, ...config, entities: config.entities || [] };
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    if (this._hass) this._trails = this._findTrails();
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._config) return;
    this._trails = this._findTrails();
    const inputs = this._inputs();
    const changed = inputs.length !== this._shown?.length || inputs.some((value, i) => value !== this._shown[i]);
    this._shown = inputs;
    if (changed) this._render();
  }

  getCardSize() {
    return 1 + (this._config?.entities?.length || 1) * 2;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  connectedCallback() {
    // Keep "x h ago" fresh between state changes.
    this._timer = setInterval(() => this._render(), 60000);
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  _moreInfo(entityId) {
    this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }));
  }

  _row(id, t) {
    const st = this._hass.states[id];
    if (!st) return this._missingRow(id, t);
    const a = st.attributes;
    const status = rowStatus(st);
    const s = STATUS[status];
    const name = (a.friendly_name || id).replace(/\s+(Tila|Status)$/i, "").replace(/(\d) km\b/g, "$1\u00a0km");
    const age = ageText(a.last_groomed, t);
    const ageColor = age.hours == null ? AGE[3].color : AGE.find((x) => age.hours <= x.hours).color;
    const chips = [];
    if (a.length_km != null && !nameHasLength(name, Number(a.length_km))) chips.push(`<span class="chip"><ha-icon icon="mdi:map-marker-distance"></ha-icon>${Number(a.length_km).toLocaleString(this._hass.language, { maximumFractionDigits: 1 })} km</span>`);
    if (a.style && a.style !== "unknown" && t[a.style]) chips.push(`<span class="chip"><ha-icon icon="mdi:ski-cross-country"></ha-icon>${esc(t[a.style])}</span>`);
    if (a.lit) chips.push(`<span class="chip"><ha-icon icon="mdi:lightbulb-on-outline"></ha-icon>${esc(t.lit)}</span>`);
    // The status already tells a limitation, so only what it leaves out is added.
    if (status === "prepared") chips.push(`<span class="chip"><ha-icon icon="mdi:snowflake-off"></ha-icon>${esc(t.no_tracks)}</span>`);
    else if (status !== "poor" && a.condition && a.condition.toLowerCase() !== t[status].toLowerCase()) chips.push(`<span class="chip"><ha-icon icon="mdi:snowflake"></ha-icon>${esc(a.condition)}</span>`);
    if (/^https?:\/\//i.test(a.map_url || "")) {
      chips.push(`<a class="chip map" href="${esc(a.map_url)}" target="_blank" rel="noreferrer" aria-label="${esc(`${t.map}: ${name}`)}"><ha-icon icon="mdi:map-outline"></ha-icon>${esc(t.map)}</a>`);
    }
    const notes = this._config.show_notes && a.notes ? `<div class="notes">${linked(a.notes)}</div>` : "";
    // The source says open, but the integration found no recent proof of it.
    const closed = status === "closed"; // one line: nothing to ski there
    const unsure = status === "unknown" && a.source_status;
    const doubt = unsure ? `<div class="notes">${esc(t.unsure_note)}</div>` : "";
    return `
      <div class="row ${status}" data-entity="${esc(id)}">
        <div class="badge" style="--c:${s.color}"><ha-icon icon="${s.icon}"></ha-icon></div>
        <div class="main">
          <div class="top">
            <span class="name" tabindex="0" role="button">${esc(name)}</span>
            <span class="status" style="--c:${s.color}">${esc(unsure ? t.unsure : st.state === "unavailable" ? t.none : t[status])}</span>
          </div>
          ${closed ? "" : `<div class="age"><span class="dot" style="background:${ageColor}"></span>${esc(age.text)}</div>`}
          ${chips.length && !closed ? `<div class="chips">${chips.join("")}</div>` : ""}
          ${doubt}
          ${notes}
        </div>
      </div>`;
  }

  _missingRow(id, t) {
    const words = String(id).replace(/^[^.]*\./, "").replace(/_(tila|status)(_\d+)?$/, "").replace(/_/g, " ").trim();
    const name = words.charAt(0).toUpperCase() + words.slice(1);
    return `
      <div class="row missing" title="${esc(id)}">
        <div class="badge" style="--c:${STATUS.unknown.color}"><ha-icon icon="${STATUS.unknown.icon}"></ha-icon></div>
        <div class="main">
          <div class="top">
            <span class="name">${esc(name)}</span>
            <span class="status" style="--c:${STATUS.unknown.color}">${esc(t.missing)}</span>
          </div>
          <div class="age">${esc(t.missing_tip)}</div>
        </div>
      </div>`;
  }

  _render() {
    if (!this.shadowRoot || !this._config || !this._hass) return;
    const t = TEXT[lang(this._hass)];
    const snowId = this._area("snow");
    const weatherId = this._area("weather");
    const snow = snowId && this._hass.states[snowId];
    const snowHtml = snow && !["unavailable", "unknown"].includes(snow.state)
      ? `<div class="snow"><ha-icon icon="mdi:snowflake-variant"></ha-icon>${esc(t.snow)} <b>${esc(Math.round(Number(snow.state)))} cm</b>${oldAge(snow, OLD_SNOW, t)}</div>`
      : "";
    const w = weatherId && this._hass.states[weatherId];
    const wOk = w && !["unavailable", "unknown"].includes(w.state);
    const temp = wOk && w.attributes.temperature != null ? Math.round(Number(w.attributes.temperature)) : null;
    const weatherHtml = wOk
      ? `<div class="pill weather" title="${esc(w.state)}"><ha-icon icon="${WEATHER_ICON[w.state] || "mdi:weather-cloudy"}"></ha-icon>${temp != null ? `<b>${temp}</b><sup>${esc(w.attributes.temperature_unit || "°C")}</sup>` : ""}${oldAge(w, OLD_WEATHER, t)}</div>`
      : "";
    const uvId = this._area("uv");
    const uv = this._config.show_uv ? uvInfo(this._hass.states[uvId], Number(this._config.uv_min) || 3) : null;
    const uvText = !uv ? ""
      : uv.peakTime ? `${t.uv_peak} ${uv.value}, ${t[`uv_${uv.level}`]}, ${t.at} ${clock(uv.peakTime, this._hass)}`
      : `${t.uv} ${uv.value}, ${t[`uv_${uv.level}`]}`;
    const uvPill = uv
      ? `<div class="uv ${uv.level}" data-entity="${esc(uvId)}" title="${esc(uvText)}"><ha-icon icon="mdi:sun-wireless"></ha-icon>UV <b>${uv.value}</b></div>`
      : "";
    const uvNote = uv
      ? `<div class="uvnote ${uv.level}" data-entity="${esc(uvId)}" tabindex="0" role="button"><ha-icon icon="mdi:sun-wireless"></ha-icon><span><b>${esc(uvText)}.</b> ${esc(t[`uv_${uv.level}_tip`])}.</span></div>`
      : "";
    // The card is as old as its oldest area.
    const areas = this._fetchedIds().map((id) => this._hass.states[id]).filter(Boolean);
    const times = areas.map((st) => new Date(st.state).getTime()).filter(Number.isFinite);
    const updated = times.length ? ageText(new Date(Math.min(...times)).toISOString(), t).text : null;
    const down = areas.some((st) => st.attributes.source_ok === false);
    const downNote = down
      ? `<div class="down" role="status"><ha-icon icon="mdi:cloud-off-outline"></ha-icon><span><b>${esc(t.down)}</b> ${esc(updated ? `${t.down_data} ${updated}.` : t.down_empty)}</span></div>`
      : "";
    const source = wOk ? String(w.attributes.attribution || "").replace(/^Sää:\s*/, "").replace(/\s*\(CC BY 4\.0\)/, "") : "";
    const footer = [updated && !down ? `${t.updated} ${updated}` : "", source ? `${t.weather_by}: ${source}` : ""].filter(Boolean).join(" · ");
    // Open-Meteo's licence asks for a link next to the data.
    const uvSource = !uv ? ""
      : this._hass.states[uvId].attributes?.source === "open_meteo"
        ? `UV: <a href="https://open-meteo.com/" target="_blank" rel="noreferrer">Open-Meteo.com</a> (CAMS)`
        : this._hass.states[uvId].attributes?.source === "fmi_station" ? "UV: Ilmatieteen laitos" : "";
    const title = this._config.title ?? t.title;
    // Drawing again every minute must not drop the keyboard focus.
    const active = this.shadowRoot.activeElement;
    const focused = active?.closest("[data-entity]")?.dataset.entity;
    const focusedPart = active?.matches(".map") ? ".map" : "[tabindex]";
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { overflow: hidden; }
        .header {
          position: relative; padding: 16px 16px 30px; color: #fff;
          background: linear-gradient(160deg, #0a2e66 0%, #2c78c4 100%);
        }
        .header::after {
          content: ""; position: absolute; left: -10%; right: -10%; bottom: -22px; height: 40px;
          background: var(--ha-card-background, var(--card-background-color, #fff)); border-radius: 50% 50% 0 0;
        }
        .htop { display: flex; align-items: center; justify-content: space-between; gap: 8px; position: relative; z-index: 1; }
        .title { font-size: 1.25rem; font-weight: 600; letter-spacing: .2px; display: flex; align-items: center; gap: 8px; }
        .title ha-icon { --mdc-icon-size: 22px; color: #ffd65c; }
        .pills { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; align-items: center; }
        .pill.weather { display: flex; align-items: center; gap: 4px; background: rgba(255,255,255,.16); border-radius: 999px; padding: 3px 10px; font-size: 1rem; white-space: nowrap; }
        .pill.weather ha-icon { --mdc-icon-size: 20px; }
        .pill.weather sup { font-size: .65rem; margin-left: -2px; }
        .footer { padding: 2px 16px 12px; font-size: .75rem; color: var(--secondary-text-color); }
        .footer a { color: inherit; }
        .snow { display: flex; align-items: center; gap: 4px; background: rgba(255,255,255,.16); border-radius: 999px; padding: 4px 10px; font-size: .85rem; white-space: nowrap; }
        .snow ha-icon { --mdc-icon-size: 16px; }
        .uv { display: flex; align-items: center; gap: 4px; border-radius: 999px; padding: 4px 10px; font-size: .85rem; white-space: nowrap; cursor: pointer; }
        .uv ha-icon { --mdc-icon-size: 16px; }
        .uv.low { background: rgba(255,255,255,.16); }
        .uv.moderate { background: #fff3c4; color: #4a3500; }
        .uv.high { background: #ff9800; color: #2e1600; }
        .uv.very_high { background: #d32f2f; color: #fff; }
        .uvnote { --c: #8a94a6; display: flex; align-items: center; gap: 10px; margin: 2px 16px 6px; padding: 8px 12px; border-radius: 12px; font-size: .85rem;
                  position: relative; z-index: 1; cursor: pointer; color: var(--primary-text-color); background: color-mix(in srgb, var(--c) 16%, transparent); }
        .down { display: flex; align-items: center; gap: 10px; margin: 2px 16px 6px; padding: 8px 12px; border-radius: 12px; font-size: .85rem;
        position: relative; z-index: 1; color: var(--primary-text-color); background: color-mix(in srgb, #8a94a6 20%, transparent); }
      .down ha-icon { flex: none; --mdc-icon-size: 20px; color: var(--secondary-text-color); }
      .empty { padding: 12px 8px; color: var(--secondary-text-color); }
      .pills small { font-size: .7rem; opacity: .85; }
      .uvnote.moderate { --c: #f29900; }
        .uvnote.high { --c: #ef6c00; }
        .uvnote.very_high { --c: #d32f2f; }
        .uvnote ha-icon { flex: none; --mdc-icon-size: 20px; color: var(--c); }
        .rows { padding: 4px 8px 8px; position: relative; z-index: 1; }
        .row { display: flex; gap: 12px; padding: 10px 8px; border-radius: 12px; cursor: pointer; outline: none; }
        .row:hover, .row:has(:focus-visible) { background: var(--secondary-background-color, rgba(0,0,0,.04)); }
        .row + .row { border-top: 1px solid var(--divider-color, rgba(0,0,0,.08)); border-radius: 0; }
        .badge { flex: none; width: 40px; height: 40px; border-radius: 50%; display: grid; place-items: center;
                 background: color-mix(in srgb, var(--c) 16%, transparent); color: var(--c); }
        .badge ha-icon { --mdc-icon-size: 22px; }
        .main { flex: 1; min-width: 0; }
        .top { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
        .name { font-weight: 600; color: var(--primary-text-color); overflow: hidden; overflow-wrap: anywhere;
        display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; }
        .status { flex: none; font-size: .78rem; font-weight: 600; background: color-mix(in srgb, var(--c) 14%, transparent);
        color: color-mix(in srgb, var(--c) 50%, var(--primary-text-color)); /* readable in light and dark themes */
                  padding: 2px 8px; border-radius: 999px; text-transform: uppercase; letter-spacing: .4px; }
        .age { display: flex; align-items: center; gap: 6px; font-size: .9rem; color: var(--secondary-text-color); margin-top: 2px; }
        .dot { width: 8px; height: 8px; border-radius: 50%; flex: none; }
        .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
        .chip { display: inline-flex; align-items: center; gap: 4px; font-size: .78rem; color: var(--primary-text-color);
                background: var(--secondary-background-color, rgba(0,0,0,.05)); border-radius: 8px; padding: 3px 8px; }
        /* The row takes the chips' own colour when pointed at, so they need another. */
      .row:hover .chip, .row:has(:focus-visible) .chip { background: var(--ha-card-background, var(--card-background-color, #fff)); }
      .chip.map { color: var(--primary-color, #2c78c4); font-weight: 500; text-decoration: none; padding: 5px 10px; margin: -2px 0; }
      .chip.map ha-icon { color: inherit; }
      .name:focus-visible, .chip.map:focus-visible { outline: 2px solid var(--primary-color, #2c78c4); outline-offset: 1px; }
      .chip ha-icon { --mdc-icon-size: 14px; color: var(--secondary-text-color); }
        .notes { margin-top: 8px; font-size: .85rem; color: var(--secondary-text-color); border-left: 3px solid #2c78c4; padding: 2px 0 2px 8px;
          white-space: pre-line; overflow-wrap: anywhere; }
        .notes a { color: var(--primary-color, #2c78c4); }
        .row.closed { padding: 6px 8px; align-items: center; }
      .row.closed .badge { width: 28px; height: 28px; margin: 0 6px; }
      .row.closed .badge ha-icon { --mdc-icon-size: 18px; }
      .row.closed .notes { margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .missing { cursor: default; }
      </style>
      <ha-card>
        <div class="header">
          <div class="htop">
            <div class="title"><ha-icon icon="mdi:ski-cross-country"></ha-icon>${esc(title)}</div>
            <div class="pills">${weatherHtml}${snowHtml}${uvPill}</div>
          </div>
        </div>
        ${downNote}
        ${uvNote}
        <div class="rows">${this._sorted().map((id) => this._row(id, t)).join("") || `<div class="empty">${esc(t.pick)}</div>`}</div>
        ${footer || uvSource ? `<div class="footer">${esc(footer)}${footer && uvSource ? " · " : ""}${uvSource}</div>` : ""}
      </ha-card>`;
    this.shadowRoot.querySelectorAll("[data-entity]").forEach((el) => {
      const open = (e) => {
        if (e.target.closest?.("a")) return; // the map link opens the map, not the history
        e.preventDefault();
        this._moreInfo(el.dataset.entity);
      };
      el.addEventListener("click", open);
      el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") open(e); });
    });
    if (focused) {
      const part = [...this.shadowRoot.querySelectorAll(`[data-entity="${CSS.escape(focused)}"]`)]
        .map((el) => (focusedPart === "[tabindex]" && el.matches(focusedPart) ? el : el.querySelector(focusedPart))).find(Boolean);
      part?.focus({ preventScroll: true });
    }
  }
}

const registerCard = () => {
  if (customElements.get("hiihtoladut-card")) return;
  customElements.define("hiihtoladut-card", HiihtoladutCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "hiihtoladut-card",
    name: "Suomen hiihtoladut",
    description: "Ski trail status, last grooming, weather, snow depth and UV warning.",
    preview: true,
    documentationURL: "https://github.com/PilcQ/ha-suomen-hiihtoladut#dashboard-card",
  });
  console.info(`%c HIIHTOLADUT-CARD %c ${CARD_VERSION} `, "color:#fff;background:#0a2e66;font-weight:700", "color:#0a2e66;background:#ffd65c");
};

// Home Assistant swaps window.customElements for its own registry while it starts, and a
// card defined before that is lost ("Custom element doesn't exist"). So wait for the app.
if (document.querySelector("home-assistant") && !customElements.get("home-assistant")) {
  customElements.whenDefined("home-assistant").then(registerCard);
} else {
  registerCard();
}
