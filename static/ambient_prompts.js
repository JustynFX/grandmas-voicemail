(function (root) {
  const prompts = Object.freeze([
    Object.freeze({
      id: "book",
      title: "A book you finished",
      message: "I finished the book you lent me, and the ending surprised me. What have you been reading lately?",
    }),
    Object.freeze({
      id: "receipt",
      title: "A little reminder",
      message: "I found a receipt that reminded me of our last outing. What was your favorite part?",
    }),
    Object.freeze({
      id: "workout-pr",
      title: "Workout PR",
      message: "I hit a new personal best today and wanted to tell you. How have you been feeling lately?",
    }),
    Object.freeze({
      id: "cooking",
      title: "Something from the kitchen",
      message: "I tried making a new dish today and thought of your cooking. What have you been making lately?",
    }),
    Object.freeze({
      id: "commute",
      title: "A moment on the way",
      message: "Something on my way home reminded me of you. How has your week been going?",
    }),
    Object.freeze({
      id: "family-memory",
      title: "A family memory",
      message: "I was remembering one of our family get-togethers and it made me smile. Which one do you remember best?",
    }),
    Object.freeze({
      id: "weather",
      title: "Weather where you are",
      message: "The weather changed so much here today. What is it like where you are?",
    }),
    Object.freeze({
      id: "movie-show",
      title: "A movie or show",
      message: "I watched something good last night and wondered what you have been watching lately.",
    }),
    Object.freeze({
      id: "weekend-plan",
      title: "Looking ahead",
      message: "I am thinking about the weekend. Is there anything nice you are looking forward to?",
    }),
  ]);

  function hashSeed(seed) {
    let hash = 2166136261;
    for (const character of String(seed)) {
      hash ^= character.codePointAt(0);
      hash = Math.imul(hash, 16777619);
    }
    return hash >>> 0 || 0x9e3779b9;
  }

  function keepOrderChanging(ordered, previousIds) {
    const currentIds = ordered.map((prompt) => prompt.id);
    if (
      currentIds.length > 1 &&
      previousIds.length === currentIds.length &&
      currentIds.every((id, index) => id === previousIds[index])
    ) {
      ordered.push(ordered.shift());
    }
    return ordered;
  }

  function seededAmbientPromptOrder(seed, previousIds = []) {
    let state = hashSeed(seed);
    const nextRandom = () => {
      state = (state + 0x6d2b79f5) >>> 0;
      let value = state;
      value = Math.imul(value ^ (value >>> 15), value | 1);
      value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
      return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
    };
    const ordered = prompts.slice();
    for (let index = ordered.length - 1; index > 0; index -= 1) {
      const swapIndex = Math.floor(nextRandom() * (index + 1));
      [ordered[index], ordered[swapIndex]] = [ordered[swapIndex], ordered[index]];
    }

    return keepOrderChanging(ordered, previousIds);
  }

  function randomAmbientPromptOrder(previousIds = [], random = Math.random) {
    const ordered = prompts.slice();
    for (let index = ordered.length - 1; index > 0; index -= 1) {
      const swapIndex = Math.floor(random() * (index + 1));
      [ordered[index], ordered[swapIndex]] = [ordered[swapIndex], ordered[index]];
    }
    return keepOrderChanging(ordered, previousIds);
  }

  root.AMBIENT_PROMPTS = prompts;
  root.seededAmbientPromptOrder = seededAmbientPromptOrder;
  root.randomAmbientPromptOrder = randomAmbientPromptOrder;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      AMBIENT_PROMPTS: prompts,
      seededAmbientPromptOrder,
      randomAmbientPromptOrder,
    };
  }
})(globalThis);
