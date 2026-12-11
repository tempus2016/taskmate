const assert = require("node:assert/strict");
const { test } = require("node:test");

const { loadCard, render, localize } = require("./harness.cjs");

// #1323: a child picks which pet the card shows. The choice is display only:
// the growth line, the egg and the level stay with the growing pet.

const sandbox = {
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  setTimeout: () => 0,
  clearTimeout: () => {},
  DOMParser: class {
    parseFromString(markup) {
      const node = { cloneNode: () => node, toString: () => markup };
      return { documentElement: node };
    }
  },
};
const ENTITY = "sensor.taskmate_overview";
const petMod = loadCard("taskmate-pet-card.js", { sandbox });
const PetCard = petMod.get("taskmate-pet-card");

const plain = (o) => JSON.parse(JSON.stringify(o));
const artOf = (markup) => [...markup.matchAll(/src="?data:image\/svg\+xml;charset=utf-8,([^"\s>]*)/g)]
  .map(m => decodeURIComponent(m[1])).join("");

const FAMILY = [
  { species: "dragon", name: "Sparky", legendary: true },
  { species: "bunny", name: "Hop", legendary: false },
];
const PET = { adopted: true, name: "Bean", species: "cat", stage: "kid", chores: 20, xp: 220, mood: "happy",
  accessories: ["bow"], goal: { kind: "stage", from: 200, at: 600 }, family: FAMILY };

function petCard(pet, config = {}) {
  const calls = [];
  const card = new PetCard();
  card.setConfig({ entity: ENTITY, child_id: "malia", ...config });
  card.hass = {
    locale: { language: "en" },
    states: { [ENTITY]: { state: "ok", attributes: { children: [{ id: "malia", name: "Malia", points: 5, level: 4, pet }] } } },
    callService: async (domain, service, data) => { calls.push({ domain, service, data }); },
  };
  card._applyDesign = () => {};
  return { card, calls };
}

test("no shown pet: the card is exactly what it was", () => {
  const { card } = petCard(PET);
  const { markup } = render(card.render());
  assert.ok(markup.includes(localize("pet.cuddle", { name: "Bean" })));
  assert.ok(markup.includes(localize("pet.mood_happy", { name: "Bean" })));
  assert.ok(!markup.includes(localize("pet.growing_name", { name: "Bean" })));
  assert.match(markup, /stage-kid/);
  assert.match(markup, /class="pt-grow"/);
  assert.match(markup, /pt-hd-title">Bean</);
  // The growing pet is not offered while it is the one shown.
  assert.ok(!markup.includes(localize("pet.show_pet", { name: "Bean" })));
});

test("a shown family pet takes the stage, mood line and header; growth stays with the growing pet", () => {
  const { card } = petCard({ ...PET, shown: 0 });
  const { markup } = render(card.render());
  assert.ok(markup.includes(localize("pet.cuddle", { name: "Sparky" })));
  assert.ok(markup.includes(localize("pet.mood_happy", { name: "Sparky" })));
  assert.match(markup, /pt-hd-title">Sparky</);
  assert.ok(markup.includes(localize("pet.stage_legendary", { species: localize("pet.species_dragon") })));
  assert.match(markup, /stage-grown/);
  assert.match(markup, /pt-stage[^"]*legendary/);
  assert.ok(markup.includes(localize("pet.growing_name", { name: "Bean" })));
  assert.ok(markup.includes(localize("pet.goal_stage", { percent: 5, stage: localize("pet.stage_teen", { species: localize("pet.species_cat") }) })));
  // The art is the grown family pet, not the growing one.
  const { petScene } = petMod.window.__taskmate_pet_art;
  const grownDragon = petScene("dragon", "grown", { legendary: true, accessories: ["bow"] });
  assert.ok(artOf(markup).includes(grownDragon.pet));
});

test("an explicit title still wins", () => {
  const { card } = petCard({ ...PET, shown: 1 }, { title: "My pets" });
  assert.match(render(card.render()).markup, /pt-hd-title">My pets</);
});

test("no new-egg layer on a family pet; the hatch box still names the growing pet", () => {
  const { card } = petCard({ ...PET, egg_ready: true, shown: 1 });
  const { markup } = render(card.render());
  assert.doesNotMatch(markup, /tm-new-egg/);
  assert.ok(markup.includes(localize("pet.egg_ready", { name: "Bean" })));
});

test("compact mode (the kiosk tile) draws the shown pet and its name", () => {
  const { card } = petCard({ ...PET, shown: 1, pet_level: 3 }, { compact: true });
  const { markup } = render(card.render());
  assert.match(markup, /pt-compact-name">🐾 Hop/);
  assert.ok(markup.includes(localize("pet.cuddle", { name: "Hop" })));
  assert.doesNotMatch(markup, /pt-family"/);
});

test("an out-of-range shown index is ignored", () => {
  const { card } = petCard({ ...PET, shown: 5 });
  const { markup } = render(card.render());
  assert.ok(markup.includes(localize("pet.cuddle", { name: "Bean" })));
});

test("tapping a family pet calls show_pet with its index", async () => {
  const { card, calls } = petCard(PET);
  const view = render(card.render());
  const hop = view.control(localize("pet.show_pet", { name: "Hop" }));
  assert.equal(hop.tag, "button");
  assert.match(hop.attrs, /aria-pressed="false"/);
  await hop.click();
  assert.deepEqual(plain(calls), [{ domain: "taskmate", service: "show_pet", data: { child_id: "malia", family_index: 1 } }]);
});

test("while a family pet is shown, the growing pet comes first and tapping it goes back", async () => {
  const { card, calls } = petCard({ ...PET, shown: 0 });
  const view = render(card.render());
  const buttons = view.controls.filter(c => /pt-family-pet/.test(c.attrs));
  assert.deepEqual(buttons.map(b => b.text), ["Bean", "Sparky", "Hop"]);
  assert.match(buttons[1].attrs, /aria-pressed="true"/);
  assert.match(buttons[1].attrs, /pt-family-pet[^"]* on/);
  await buttons[0].click();
  assert.deepEqual(plain(calls), [{ domain: "taskmate", service: "show_pet", data: { child_id: "malia" } }]);
});

test("a refused show_pet shows the error", async () => {
  const { card } = petCard(PET);
  card.hass.callService = async () => { throw new Error("nope"); };
  await render(card.render()).control(localize("pet.show_pet", { name: "Sparky" })).click();
  assert.match(render(card.render()).markup, /pt-err[^>]*>nope/);
});
