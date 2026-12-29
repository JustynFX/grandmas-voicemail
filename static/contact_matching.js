(function (root) {
  const relationshipTerms = new Set([
    "aunt", "aunty", "auntie", "uncle", "mom", "mommy", "mummy", "mother",
    "dad", "daddy", "papa", "father", "nani", "nana", "dadi", "dada",
    "grandma", "grandmother", "grandpa", "grandfather", "mama", "mami",
    "mausi", "masi", "chacha", "chachi", "bua", "fufa", "ma", "brother",
  ]);

  function normalizedTokens(name) {
    return String(name || "")
      .normalize("NFKD")
      .replace(/\p{M}/gu, "")
      .toLowerCase()
      .replace(/[^\p{L}\p{N}]+/gu, " ")
      .trim()
      .split(/\s+/u)
      .filter(Boolean);
  }

  function baseTokens(name) {
    const tokens = normalizedTokens(name);
    while (tokens.length > 1 && relationshipTerms.has(tokens[0])) {
      tokens.shift();
    }
    while (tokens.length > 1 && relationshipTerms.has(tokens[tokens.length - 1])) {
      tokens.pop();
    }
    return tokens;
  }

  function findContactSuggestions(name, contacts) {
    const currentTokens = normalizedTokens(name);
    if (currentTokens.length === 0) {
      return [];
    }
    const currentName = currentTokens.join(" ");
    const currentBase = baseTokens(name);
    if (currentBase.length === 0) {
      return [];
    }

    const suggestions = [];
    const seenNames = new Set();
    for (const contact of contacts) {
      const contactName = typeof contact.name === "string" ? contact.name.trim() : "";
      const contactId = typeof contact.id === "string" ? contact.id : "";
      const contactTokens = normalizedTokens(contactName);
      const normalizedContact = contactTokens.join(" ");
      if (
        !contactId ||
        !normalizedContact ||
        normalizedContact === currentName ||
        seenNames.has(normalizedContact)
      ) {
        continue;
      }
      const contactBase = baseTokens(contactName);
      if (contactBase.length > 0 && contactBase[0] === currentBase[0]) {
        suggestions.push({ id: contactId, name: contactName });
        seenNames.add(normalizedContact);
        if (suggestions.length === 3) {
          break;
        }
      }
    }
    return suggestions;
  }

  root.findContactSuggestions = findContactSuggestions;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { findContactSuggestions };
  }
})(globalThis);
