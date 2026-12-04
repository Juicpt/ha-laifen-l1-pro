import assert from "node:assert/strict";
import { setImmediate } from "node:timers/promises";
import test from "node:test";

import { installDevicePageLayout } from "../custom_components/laifen_l1_pro/frontend/device-page.js";

const domain = "laifen_l1_pro";
const entry = (entity_id, translation_key, options = {}) => ({
  device_id: "lamp",
  platform: domain,
  entity_id,
  translation_key,
  disabled_by: null,
  hidden_by: null,
  ...options,
});

function setup({ errorCard = false } = {}) {
  class DevicePage {
    updated() {}

    requestUpdate() {
      this.updated();
    }
  }

  const entries = [
    entry("switch.auto_brightness", "auto_brightness"),
    entry("number.shared_kelvin", "color_temperature"),
    entry("light.shelf", "lower"),
    entry("light.renamed_power", "master"),
    entry("select.lamp_mode", "scene"),
    entry("switch.occupancy", "seat_sensing"),
    entry("light.ceiling", "upper"),
  ];
  const control = {
    header: "Control",
    entities: entries,
    after(panel) {
      this.lighting = panel;
      panel.previousElementSibling = this;
    },
  };
  const page = Object.assign(new DevicePage(), {
    isConnected: true,
    deviceId: "lamp",
    hass: {
      devices: {
        lamp: { identifiers: [[domain, "example-lamp"]] },
        other: { identifiers: [["another_integration", "other-device"]] },
      },
      locale: { language: "en" },
      localize: () => "Control",
    },
    renderRoot: { querySelectorAll: () => [control] },
    ownerDocument: {
      createElement(tag) {
        return {
          tag,
          children: [],
          style: { setProperty() {} },
          setAttribute() {},
          append(...children) {
            this.children.push(...children);
          },
          remove() {
            if (this.previousElementSibling) {
              delete this.previousElementSibling.lighting;
              this.previousElementSibling = undefined;
            }
          },
        };
      },
    },
  });
  installDevicePageLayout(DevicePage, async () => ({
    createCardElement: (config) => ({
      config,
      localName: errorCard ? "hui-error-card" : `hui-${config.type}-card`,
      style: { setProperty() {} },
    }),
  }));
  return { page, control, entries };
}

test("the renamed master is first and the lighting card has two dimmers and the shared controls", async () => {
  const { page, control } = setup();
  page.updated();
  await setImmediate();

  assert.deepEqual(control.entities.map(({ entity_id }) => entity_id), [
    "light.renamed_power",
    "switch.auto_brightness",
    "switch.occupancy",
  ]);
  assert.equal(control.lighting.header, "Lighting");
  const [upper, lower, shared] = control.lighting.children[0].children;
  assert.deepEqual(upper.config.features, [{ type: "light-brightness" }]);
  assert.equal(upper.config.entity, "light.ceiling");
  assert.deepEqual(lower.config.features, [{ type: "light-brightness" }]);
  assert.equal(lower.config.entity, "light.shelf");
  assert.deepEqual(shared.config.entities.map(({ entity }) => entity), [
    "number.shared_kelvin",
    "select.lamp_mode",
  ]);
});

test("state and language updates reuse the lighting card and refresh the native controls", async () => {
  const { page, control } = setup();
  page.updated();
  await setImmediate();
  const lighting = control.lighting;
  page.hass = { ...page.hass, locale: { language: "zh-Hans" }, states: {} };
  page.updated();

  assert.ok(lighting);
  assert.equal(control.lighting, lighting);
  assert.equal(lighting.header, "灯光");
  assert.ok(lighting.children[0].children.every((card) => card.hass === page.hass));
});

test("disabled lights stay in the native list when the registry changes", async () => {
  const { page, control, entries } = setup();
  page.updated();
  await setImmediate();
  control.entities = entries.map((entity) =>
    entity.translation_key === "lower" ? { ...entity, disabled_by: "user" } : entity
  );
  page.updated();

  assert.ok(control.entities.some(({ entity_id }) => entity_id === "light.shelf"));
  assert.deepEqual(control.lighting.children[0].children.map(({ config }) => config.entity), [
    "light.ceiling",
    undefined,
  ]);
});

test("opening another device removes the enhancement from a reused native page", async () => {
  const { page, control } = setup();
  page.updated();
  await setImmediate();
  const otherControls = [entry("switch.another_device", "seat_sensing", { device_id: "other" })];
  control.entities = otherControls;
  page.deviceId = "other";
  page.updated();

  assert.equal(control.lighting, undefined);
  assert.equal(control.entities, otherControls);
});

test("an unknown native card shape leaves the original device list accessible", () => {
  const { page, control, entries } = setup();
  control.header = "Unexpected";
  page.updated();

  assert.equal(control.lighting, undefined);
  assert.equal(control.entities, entries);
});

test("native card factory errors leave all light controls accessible", async () => {
  const { page, control, entries } = setup({ errorCard: true });
  page.updated();
  await setImmediate();

  assert.equal(control.lighting, undefined);
  assert.equal(control.entities, entries);
});
