const assert = require("node:assert/strict");
const {
  AMBIENT_PROMPTS,
  seededAmbientPromptOrder,
  randomAmbientPromptOrder,
} = require("../static/ambient_prompts.js");
const { findContactSuggestions } = require("../static/contact_matching.js");

const promptIds = AMBIENT_PROMPTS.map((prompt) => prompt.id);
assert.equal(promptIds.length, 9);
assert.equal(new Set(promptIds).size, promptIds.length);
assert.ok(["book", "receipt", "workout-pr"].every((id) => promptIds.includes(id)));

const firstOrder = seededAmbientPromptOrder("demo:1", promptIds).map(
  (prompt) => prompt.id,
);
const repeatedOrder = seededAmbientPromptOrder("demo:1", promptIds).map(
  (prompt) => prompt.id,
);
assert.deepEqual(repeatedOrder, firstOrder);
assert.notDeepEqual(firstOrder, promptIds);
assert.deepEqual([...firstOrder].sort(), [...promptIds].sort());

const nextOrder = seededAmbientPromptOrder("demo:2", firstOrder).map(
  (prompt) => prompt.id,
);
assert.notDeepEqual(nextOrder, firstOrder);
assert.deepEqual([...nextOrder].sort(), [...promptIds].sort());

let randomDraws = 0;
const randomOrder = randomAmbientPromptOrder(promptIds, () => {
  randomDraws += 1;
  return 0.5;
}).map((prompt) => prompt.id);
assert.equal(randomDraws, promptIds.length - 1);
assert.notDeepEqual(randomOrder, promptIds);
assert.deepEqual([...randomOrder].sort(), [...promptIds].sort());

assert.deepEqual(
  findContactSuggestions("Aunt Maya", [
    { id: "maya", name: "Maya" },
    { id: "dad", name: "Dad" },
  ]),
  [{ id: "maya", name: "Maya" }],
);
assert.deepEqual(
  findContactSuggestions("JOSÉ", [
    { id: "jose", name: "José" },
    { id: "josie", name: "Josie" },
  ]),
  [],
);
assert.deepEqual(
  findContactSuggestions("Aunt José", [{ id: "jose", name: "Jose" }]),
  [{ id: "jose", name: "Jose" }],
);
assert.deepEqual(
  findContactSuggestions("Riya Shah", [
    { id: "riya", name: "Riya" },
    { id: "maya", name: "Maya" },
  ]),
  [{ id: "riya", name: "Riya" }],
);
assert.deepEqual(findContactSuggestions("  ", [{ id: "mom", name: "Mom" }]), []);
assert.deepEqual(
  findContactSuggestions("brother Sayu", [
    { id: "sayu", name: "Sayu" },
    { id: "sanya", name: "Sanya" },
  ]),
  [{ id: "sayu", name: "Sayu" }],
);
assert.deepEqual(
  findContactSuggestions("Sayu", [{ id: "sayu", name: "Sayu" }]),
  [],
);

console.log("Frontend helper tests passed.");
