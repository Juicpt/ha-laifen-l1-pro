const domain = "laifen_l1_pro";
const pageTag = "ha-config-device-page";
const controlLabel = "ui.panel.config.devices.entities.control";
const lightingLabels = { "zh-Hans": "灯光", "zh-Hant": "燈光" };

function findControlCard(page) {
  const { hass, deviceId } = page;
  const identifiers = hass?.devices?.[deviceId]?.identifiers;
  if (!identifiers?.some(([integration]) => integration === domain)) return;

  const heading = hass.localize(controlLabel);
  return Array.from(
    page.renderRoot?.querySelectorAll("ha-device-entities-card") ?? [],
  ).find((card) => card.header === heading && Array.isArray(card.entities));
}

function buildLayout(page, control, source, createCardElement) {
  const find = (key, prefix) =>
    source.find((entry) =>
      entry.platform === domain &&
      entry.device_id === page.deviceId &&
      entry.translation_key === key &&
      entry.entity_id.startsWith(prefix) &&
      !entry.disabled_by &&
      !entry.hidden_by
    );
  const master = find("master", "light.");
  const zones = [find("upper", "light."), find("lower", "light.")].filter(Boolean);
  const shared = [find("color_temperature", "number."), find("scene", "select.")]
    .filter(Boolean);
  if (!master && !zones.length && !shared.length) return;

  const controls = source.filter((entry) =>
    entry !== master && !zones.includes(entry) && !shared.includes(entry),
  );
  if (master) controls.unshift(master);

  const cards = zones.map(({ entity_id: entity, stateName: name }) =>
    createCardElement({
      type: "tile",
      entity,
      name,
      tap_action: { action: "more-info" },
      icon_tap_action: { action: "toggle" },
      features: [{ type: "light-brightness" }],
    }),
  );
  if (shared.length) {
    cards.push(createCardElement({
      type: "entities",
      show_header_toggle: false,
      entities: shared.map(({ entity_id, stateName }) => ({
        entity: entity_id,
        name: stateName,
      })),
    }));
  }
  if (cards.some((card) => card.localName === "hui-error-card")) return;

  let panel;
  if (cards.length) {
    const document = page.ownerDocument;
    panel = document.createElement("ha-card");
    panel.setAttribute("outlined", "");
    const body = document.createElement("div");
    body.className = "card-content";
    body.style.setProperty("display", "grid");
    body.style.setProperty("gap", "var(--ha-space-2, 8px)");
    for (const card of cards) {
      card.style.setProperty("--ha-card-border-width", "0px");
      card.style.setProperty("--ha-card-box-shadow", "none");
      card.style.setProperty("--ha-card-background", "transparent");
    }
    body.append(...cards);
    panel.append(body);
  }

  return { control, source, controls, panel, cards };
}

function restoreLayout(layout) {
  if (!layout) return;
  layout.panel?.remove();
  if (layout.control.entities === layout.controls) {
    layout.control.entities = layout.source;
  }
}

export function installDevicePageLayout(DevicePage, loadCardHelpers) {
  const nativeUpdated = DevicePage.prototype.updated;
  if (typeof nativeUpdated !== "function") return;

  const layouts = new WeakMap();
  const waiting = new WeakSet();
  let cardHelpers;
  let createCardElement;

  // Let Home Assistant write its native cards first. Only modify the controls
  // card for the matching device, with the entity registry as the source.
  DevicePage.prototype.updated = function (changedProperties) {
    nativeUpdated.call(this, changedProperties);

    let layout = layouts.get(this);
    try {
      const control = findControlCard(this);
      if (layout && layout.control !== control) {
        restoreLayout(layout);
        layouts.delete(this);
        layout = undefined;
      }
      if (!control) return;

      if (!createCardElement) {
        if (waiting.has(this)) return;
        waiting.add(this);
        cardHelpers ??= Promise.resolve()
          .then(loadCardHelpers)
          .catch(() => undefined);
        cardHelpers.then((helpers) => {
          if (typeof helpers?.createCardElement !== "function") return;
          createCardElement = helpers.createCardElement;
          if (this.isConnected) this.requestUpdate();
        });
        return;
      }

      const source = layout && control.entities === layout.controls
        ? layout.source
        : control.entities;
      if (source !== layout?.source) {
        restoreLayout(layout);
        layouts.delete(this);
        layout = buildLayout(this, control, source, createCardElement);
        if (!layout) return;
        layouts.set(this, layout);
      }

      if (layout.panel) {
        layout.panel.header = lightingLabels[this.hass.locale.language] ?? "Lighting";
        for (const card of layout.cards) card.hass = this.hass;
        if (layout.panel.previousElementSibling !== control) control.after(layout.panel);
      }
      if (control.entities !== layout.controls) control.entities = layout.controls;
    } catch {
      restoreLayout(layout);
      layouts.delete(this);
    }
  };
}

if (globalThis.customElements) {
  customElements.whenDefined(pageTag).then((DevicePage) => {
    installDevicePageLayout(DevicePage, () => globalThis.loadCardHelpers?.());
  });
}
