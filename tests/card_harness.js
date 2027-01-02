// Runs the dashboard card without a browser: node card_harness.js <card.js> < scenario.json
// Prints the HTML after each step and how many times the card was drawn.
const fs = require("fs");
const vm = require("vm");

let Card;
globalThis.HTMLElement = class {
  attachShadow() {
    let html = "";
    this.draws = 0;
    const card = this;
    this.shadowRoot = {
      get innerHTML() { return html; },
      set innerHTML(value) { html = value; card.draws += 1; },
      querySelectorAll: () => [],
      activeElement: null,
    };
  }
};
globalThis.window = globalThis;
globalThis.document = { querySelector: () => null };
globalThis.customElements = { get: () => undefined, define: (_, cls) => { Card = cls; } };
console.info = () => {};
vm.runInThisContext(fs.readFileSync(process.argv[2], "utf8"));

const { config, steps } = JSON.parse(fs.readFileSync(0, "utf8"));
const card = new Card();
card.setConfig(config);
// Like Home Assistant, every step gives a new object where only the changed parts are new.
let hass = {};
const out = steps.map((step) => {
  hass = { ...hass, ...step, states: { ...hass.states, ...step.states } };
  for (const id of step.remove || []) delete hass.states[id];
  card.hass = hass;
  return { html: card.shadowRoot.innerHTML.replace(/<style>[\s\S]*?<\/style>/, ""), draws: card.draws };
});
console.log(JSON.stringify(out));
