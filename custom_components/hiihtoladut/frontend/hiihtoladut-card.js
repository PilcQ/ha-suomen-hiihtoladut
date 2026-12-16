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
 */
const CARD_VERSION = "0.4.1";

const TEXT = {
  fi: {
    groomed: "Kunnostettu", open: "Avoinna", closed: "Suljettu", unknown: "Tuntematon",
    never: "Ei kunnostustietoa", ago: "sitten", now: "juuri nyt",
    min: "min", h: "h", d: "pv",
    classic: "Perinteinen", freestyle: "Vapaa", both: "Perinteinen + vapaa",
    lit: "Valaistu", snow: "Lunta", title: "Hiihtoladut",
    pick: "Valitse vähintään yksi latu (Tila-sensori).",
    missing: "Entiteettiä ei löydy",
    f_title: "Otsikko", f_entities: "Ladut (Tila-sensorit)", f_snow: "Lumensyvyys (valinnainen)",
    f_notes: "Näytä huomiot", f_weather: "Sää (valinnainen)",
    updated: "Päivitetty", weather_by: "Sää",
  },
  en: {
    groomed: "Groomed", open: "Open", closed: "Closed", unknown: "Unknown",
    never: "No grooming data", ago: "ago", now: "just now",
    min: "min", h: "h", d: "d",
    classic: "Classic", freestyle: "Freestyle", both: "Classic + freestyle",
    lit: "Lit", snow: "Snow", title: "Ski trails",
    pick: "Pick at least one trail (Status sensor).",
    missing: "Entity not found",
    f_title: "Title", f_entities: "Trails (Status sensors)", f_snow: "Snow depth (optional)",
    f_notes: "Show notes", f_weather: "Weather (optional)",
    updated: "Updated", weather_by: "Weather",
  },
};

const STATUS = {
  groomed: { color: "#00b860", icon: "mdi:check-decagram" },
  open: { color: "#2d8cf0", icon: "mdi:ski-cross-country" },
  closed: { color: "#e5484d", icon: "mdi:close-octagon" },
  unknown: { color: "#8a94a6", icon: "mdi:help-circle" },
};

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

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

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
        { name: "show_notes", selector: { boolean: {} } },
      ],
      computeLabel: (s) => {
        const t = TEXT[lang(document.querySelector("home-assistant")?.hass)];
        return { title: t.f_title, entities: t.f_entities, snow_entity: t.f_snow, weather_entity: t.f_weather, show_notes: t.f_notes }[s.name];
      },
    };
  }

  static getStubConfig(hass) {
    // Weather and snow depth come from the trails' own area automatically.
    const trails = Object.values(hass.states)
      .filter((s) => s.entity_id.startsWith("sensor.") && s.entity_id.endsWith("_status") && "last_groomed" in s.attributes)
      .slice(0, 3)
      .map((s) => s.entity_id);
    return { entities: trails, show_notes: true };
  }

  _area(kind) {
    // Explicit config wins; otherwise use the area of the first trail that has one.
    const configured = this._config?.[`${kind}_entity`];
    if (configured) return configured;
    for (const id of this._config?.entities || []) {
      const hint = this._hass?.states[id]?.attributes?.[`area_${kind}_entity`];
      if (hint) return hint;
    }
    return undefined;
  }

  setConfig(config) {
    if (!config || !Array.isArray(config.entities) || config.entities.length === 0) {
      throw new Error(TEXT.en.pick);
    }
    this._config = { show_notes: true, ...config };
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this._render();
  }

  set hass(hass) {
    const prev = this._hass;
    this._hass = hass;
    const ids = [...(this._config?.entities || []), this._area("snow"), this._area("weather")].filter(Boolean);
    this._hass = prev;
    const changed = !this._hass || ids.some((id) => this._hass.states[id] !== hass.states[id]) || this._hass.language !== hass.language;
    this._hass = hass;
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
    if (!st) return `<div class="row missing">${esc(t.missing)}: ${esc(id)}</div>`;
    const a = st.attributes;
    const status = STATUS[st.state] ? st.state : "unknown";
    const s = STATUS[status];
    const name = (a.friendly_name || id).replace(/\s+(Tila|Status)$/i, "");
    const age = ageText(a.last_groomed, t);
    const ageColor = age.hours == null ? AGE[3].color : AGE.find((x) => age.hours <= x.hours).color;
    const chips = [];
    if (a.length_km != null) chips.push(`<span class="chip"><ha-icon icon="mdi:map-marker-distance"></ha-icon>${Number(a.length_km).toLocaleString(this._hass.language, { maximumFractionDigits: 1 })} km</span>`);
    if (a.style && a.style !== "unknown" && t[a.style]) chips.push(`<span class="chip"><ha-icon icon="mdi:ski"></ha-icon>${esc(t[a.style])}</span>`);
    if (a.lit) chips.push(`<span class="chip"><ha-icon icon="mdi:lightbulb-on-outline"></ha-icon>${esc(t.lit)}</span>`);
    if (a.condition) chips.push(`<span class="chip"><ha-icon icon="mdi:snowflake"></ha-icon>${esc(a.condition)}</span>`);
    const notes = this._config.show_notes && a.notes ? `<div class="notes">${esc(a.notes)}</div>` : "";
    return `
      <div class="row" data-entity="${esc(id)}" tabindex="0" role="button">
        <div class="badge" style="--c:${s.color}"><ha-icon icon="${s.icon}"></ha-icon></div>
        <div class="main">
          <div class="top">
            <span class="name">${esc(name)}</span>
            <span class="status" style="--c:${s.color}">${esc(t[status])}</span>
          </div>
          <div class="age"><span class="dot" style="background:${ageColor}"></span>${esc(age.text)}</div>
          ${chips.length ? `<div class="chips">${chips.join("")}</div>` : ""}
          ${notes}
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
      ? `<div class="snow"><ha-icon icon="mdi:snowflake-variant"></ha-icon>${esc(t.snow)} <b>${esc(Math.round(Number(snow.state)))} cm</b></div>`
      : "";
    const w = weatherId && this._hass.states[weatherId];
    const wOk = w && !["unavailable", "unknown"].includes(w.state);
    const temp = wOk && w.attributes.temperature != null ? Math.round(Number(w.attributes.temperature)) : null;
    const weatherHtml = wOk
      ? `<div class="pill weather" title="${esc(w.state)}"><ha-icon icon="${WEATHER_ICON[w.state] || "mdi:weather-cloudy"}"></ha-icon>${temp != null ? `<b>${temp}</b><sup>${esc(w.attributes.temperature_unit || "°C")}</sup>` : ""}</div>`
      : "";
    const stamps = [...this._config.entities, weatherId]
      .map((id) => this._hass.states[id]?.last_updated).filter(Boolean).map((d) => new Date(d).getTime());
    const updated = stamps.length ? ageText(new Date(Math.max(...stamps)).toISOString(), t).text : null;
    const source = wOk ? String(w.attributes.attribution || "").replace(/^Sää:\s*/, "").replace(/\s*\(CC BY 4\.0\)/, "") : "";
    const footer = [updated ? `${t.updated} ${updated}` : "", source ? `${t.weather_by}: ${source}` : ""].filter(Boolean).join(" · ");
    const title = this._config.title ?? t.title;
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
        .pills { display: flex; gap: 6px; align-items: center; }
        .pill.weather { display: flex; align-items: center; gap: 4px; background: rgba(255,255,255,.16); border-radius: 999px; padding: 3px 10px; font-size: 1rem; white-space: nowrap; }
        .pill.weather ha-icon { --mdc-icon-size: 20px; }
        .pill.weather sup { font-size: .65rem; margin-left: -2px; }
        .footer { padding: 2px 16px 12px; font-size: .75rem; color: var(--secondary-text-color); }
        .snow { display: flex; align-items: center; gap: 4px; background: rgba(255,255,255,.16); border-radius: 999px; padding: 4px 10px; font-size: .85rem; white-space: nowrap; }
        .snow ha-icon { --mdc-icon-size: 16px; }
        .rows { padding: 4px 8px 8px; position: relative; z-index: 1; }
        .row { display: flex; gap: 12px; padding: 10px 8px; border-radius: 12px; cursor: pointer; outline: none; }
        .row:hover, .row:focus-visible { background: var(--secondary-background-color, rgba(0,0,0,.04)); }
        .row + .row { border-top: 1px solid var(--divider-color, rgba(0,0,0,.08)); border-radius: 0; }
        .badge { flex: none; width: 40px; height: 40px; border-radius: 50%; display: grid; place-items: center;
                 background: color-mix(in srgb, var(--c) 16%, transparent); color: var(--c); }
        .badge ha-icon { --mdc-icon-size: 22px; }
        .main { flex: 1; min-width: 0; }
        .top { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
        .name { font-weight: 600; color: var(--primary-text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .status { flex: none; font-size: .78rem; font-weight: 600; color: var(--c); background: color-mix(in srgb, var(--c) 14%, transparent);
                  padding: 2px 8px; border-radius: 999px; text-transform: uppercase; letter-spacing: .4px; }
        .age { display: flex; align-items: center; gap: 6px; font-size: .9rem; color: var(--secondary-text-color); margin-top: 2px; }
        .dot { width: 8px; height: 8px; border-radius: 50%; flex: none; }
        .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
        .chip { display: inline-flex; align-items: center; gap: 4px; font-size: .78rem; color: var(--primary-text-color);
                background: var(--secondary-background-color, rgba(0,0,0,.05)); border-radius: 8px; padding: 3px 8px; }
        .chip ha-icon { --mdc-icon-size: 14px; color: var(--secondary-text-color); }
        .notes { margin-top: 8px; font-size: .85rem; color: var(--secondary-text-color); border-left: 3px solid #2c78c4; padding: 2px 0 2px 8px; }
        .missing { color: var(--error-color, #e5484d); cursor: default; }
      </style>
      <ha-card>
        <div class="header">
          <div class="htop">
            <div class="title"><ha-icon icon="mdi:ski-cross-country"></ha-icon>${esc(title)}</div>
            <div class="pills">${weatherHtml}${snowHtml}</div>
          </div>
        </div>
        <div class="rows">${this._config.entities.map((id) => this._row(id, t)).join("")}</div>
        ${footer ? `<div class="footer">${esc(footer)}</div>` : ""}
      </ha-card>`;
    this.shadowRoot.querySelectorAll(".row[data-entity]").forEach((el) => {
      const open = () => this._moreInfo(el.dataset.entity);
      el.addEventListener("click", open);
      el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } });
    });
  }
}

if (!customElements.get("hiihtoladut-card")) {
  customElements.define("hiihtoladut-card", HiihtoladutCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "hiihtoladut-card",
    name: "Suomen hiihtoladut",
    description: "Ski trail status, last grooming, weather and snow depth.",
    preview: true,
    documentationURL: "https://github.com/PilcQ/ha-suomen-hiihtoladut#dashboard-card",
  });
  console.info(`%c HIIHTOLADUT-CARD %c ${CARD_VERSION} `, "color:#fff;background:#0a2e66;font-weight:700", "color:#0a2e66;background:#ffd65c");
}
