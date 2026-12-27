/* Dashboard card: energy and costs per RFID card, period selectable with buttons.
 * Loaded automatically by the integration, see dashboard_card.py. */
(() => {
  const TYPE = "amperfied-wallbox-usage-card";
  if (customElements.get(TYPE)) return;

  const PREFIX = "amperfied_wallbox:";
  const REFRESH_MS = 10 * 60 * 1000;
  // Period of the statistics -> how many days to look back
  const PERIODS = { day: 30, week: 84, month: 365, year: 1825 };
  const DEFAULT_PERIOD = "month";
  const COLORS = {
    energy: ["#4fa8d8", "#66bb6a", "#ab7fd0", "#e57373", "#c0a040"],
    cost: ["#f0a040", "#9ccc65", "#ec6f9b", "#7e8fd6", "#4db6ac"],
  };
  const UNASSIGNED_COLOR = "#90a4ae";

  const TEXTS = {
    en: {
      name: "Wallbox usage per card",
      description: "Energy and costs per RFID card by day, week, month or year",
      period: "Period",
      default_period: "Preselected period",
      day: "Day",
      week: "Week",
      month: "Month",
      year: "Year",
      energy: "Energy per {period}",
      cost: "Costs per {period}",
      period_in_title: { day: "day", week: "week", month: "month", year: "year" },
      empty: "No wallbox statistics yet. They appear shortly after the first start.",
      error: "The statistics could not be loaded.",
      names: {},
    },
    de: {
      name: "Wallbox-Verbrauch pro Karte",
      description: "Energie und Kosten pro RFID-Karte nach Tag, Woche, Monat oder Jahr",
      period: "Zeitraum",
      default_period: "Vorausgewählter Zeitraum",
      day: "Tag",
      week: "Woche",
      month: "Monat",
      year: "Jahr",
      energy: "Verbrauch pro {period}",
      cost: "Kosten pro {period}",
      period_in_title: { day: "Tag", week: "Woche", month: "Monat", year: "Jahr" },
      empty: "Noch keine Statistiken der Wallbox. Sie erscheinen kurz nach dem ersten Start.",
      error: "Die Statistiken konnten nicht geladen werden.",
      names: { "Not assigned": "Nicht zugeordnet", "Web interface": "Weboberfläche" },
    },
  };
  const textsFor = (language) => TEXTS[(language || "en").split("-")[0]] || TEXTS.en;

  const STYLE = `
    :host { display: block; }
    .periods {
      display: flex; gap: 4px; padding: 4px; margin-bottom: 8px;
      border-radius: var(--ha-card-border-radius, 12px);
      background: var(--secondary-background-color);
    }
    button {
      all: unset; box-sizing: border-box; flex: 1; padding: 10px 4px; text-align: center;
      cursor: pointer; border-radius: calc(var(--ha-card-border-radius, 12px) - 4px);
      color: var(--secondary-text-color); font-size: 14px; font-weight: 500;
      font-family: var(--ha-font-family-body, inherit);
    }
    button[aria-pressed="true"] {
      color: var(--primary-text-color);
      background: rgba(var(--rgb-primary-text-color, 127, 127, 127), 0.14);
    }
    button:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
    .charts {
      display: grid; gap: 8px;
      grid-template-columns: repeat(auto-fit, minmax(min(300px, 100%), 1fr));
    }
    .charts > * { min-width: 0; }
    .message { padding: 16px; color: var(--secondary-text-color); }
  `;

  class AmperfiedWallboxUsageCard extends HTMLElement {
    static getStubConfig() {
      return { period: DEFAULT_PERIOD };
    }

    static getConfigForm() {
      const texts = textsFor(document.querySelector("home-assistant")?.hass?.language);
      const options = Object.keys(PERIODS).map((value) => ({ value, label: texts[value] }));
      return {
        schema: [
          { name: "period", selector: { select: { mode: "dropdown", options } } },
        ],
        computeLabel: () => texts.default_period,
      };
    }

    setConfig(config) {
      if (config.period && !(config.period in PERIODS)) {
        throw new Error(`period must be one of: ${Object.keys(PERIODS).join(", ")}`);
      }
      this._period = config.period || DEFAULT_PERIOD;
      this._configured = true;
      if (this._hass) this._build();
    }

    set hass(hass) {
      const first = !this._hass;
      this._hass = hass;
      (this._charts || []).forEach((chart) => { chart.hass = hass; });
      if (first && this._configured) this._build();
    }

    getCardSize() {
      return 8;
    }

    getGridOptions() {
      return { columns: "full", rows: "auto" };
    }

    connectedCallback() {
      // Picks up renamed and new cards while the dashboard stays open
      this._timer = setInterval(() => this._load(), REFRESH_MS);
      if (this._loaded) this._load();
    }

    disconnectedCallback() {
      clearInterval(this._timer);
    }

    get _texts() {
      return textsFor(this._hass.language);
    }

    async _build() {
      if (!this.shadowRoot) this.attachShadow({ mode: "open" });
      const style = document.createElement("style");
      style.textContent = STYLE;
      const periods = document.createElement("div");
      periods.className = "periods";
      periods.setAttribute("role", "group");
      periods.setAttribute("aria-label", this._texts.period);
      this._buttons = Object.keys(PERIODS).map((period) => {
        const button = document.createElement("button");
        button.textContent = this._texts[period];
        button.dataset.period = period;
        button.addEventListener("click", () => {
          this._period = period;
          this._markPeriod();
          if (this._statistics) this._draw();
        });
        return button;
      });
      periods.append(...this._buttons);
      this._container = document.createElement("div");
      this._container.className = "charts";
      this.shadowRoot.replaceChildren(style, periods, this._container);
      this._markPeriod();
      this._loaded = undefined;
      await this._load();
    }

    _markPeriod() {
      this._buttons.forEach((button) => {
        button.setAttribute("aria-pressed", String(button.dataset.period === this._period));
      });
    }

    async _load() {
      if (!this._container) return;
      let all;
      try {
        all = await this._hass.callWS({
          type: "recorder/list_statistic_ids",
          statistic_type: "sum",
        });
      } catch (err) {
        // Keep what is shown already, the next refresh tries again
        if (!this._loaded) this._showMessage(this._texts.error);
        return;
      }
      const statistics = all
        .filter(({ statistic_id: id }) => id.startsWith(PREFIX))
        .map(({ statistic_id: id, name }) => ({ id, name: this._displayName(name || id) }))
        .sort((a, b) => this._isUnassigned(a) - this._isUnassigned(b) || a.id.localeCompare(b.id));
      const loaded = JSON.stringify(statistics);
      if (loaded === this._loaded) return;
      this._loaded = loaded;
      this._statistics = statistics;
      await this._draw();
    }

    _isUnassigned({ id }) {
      return id.includes("_unassigned_");
    }

    _displayName(name) {
      const label = name.replace(/^Wallbox: /, "").replace(/ \(cost\)$/, "");
      return this._texts.names[label] || label;
    }

    _showMessage(text) {
      const message = document.createElement("div");
      message.className = "message";
      message.textContent = text;
      this._charts = [];
      this._container.replaceChildren(message);
    }

    async _draw() {
      if (!this._statistics.length) {
        this._showMessage(this._texts.empty);
        return;
      }
      const run = (this._run = (this._run || 0) + 1);
      const helpers = await window.loadCardHelpers();
      if (run !== this._run) return; // another period was chosen meanwhile
      this._charts = ["energy", "cost"]
        .map((kind) => this._chartConfig(kind))
        .filter((config) => config.entities.length)
        .map((config) => {
          const chart = helpers.createCardElement(config);
          chart.hass = this._hass;
          return chart;
        });
      this._container.replaceChildren(...this._charts);
    }

    _chartConfig(kind) {
      let next = 0;
      return {
        type: "statistics-graph",
        title: this._texts[kind].replace("{period}", this._texts.period_in_title[this._period]),
        chart_type: "bar",
        period: this._period,
        days_to_show: PERIODS[this._period],
        stat_types: ["change"],
        entities: this._statistics
          .filter(({ id }) => id.endsWith(`_${kind}`))
          .map((statistic) => ({
            entity: statistic.id,
            name: statistic.name,
            color: this._isUnassigned(statistic)
              ? UNASSIGNED_COLOR
              : COLORS[kind][next++ % COLORS[kind].length],
          })),
      };
    }
  }

  customElements.define(TYPE, AmperfiedWallboxUsageCard);
  const texts = textsFor(navigator.language);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: TYPE,
    name: texts.name,
    description: texts.description,
    documentationURL: "https://github.com/prodigy7/ha_amperfied_wallbox_mqtt#dashboard-card",
  });
})();
