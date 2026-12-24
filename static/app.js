const relayForm = document.querySelector("#relay-form");
const relayStatus = document.querySelector("#relay-status");
const ledgerContent = document.querySelector("#ledger-content");

async function loadLedger() {
  const response = await fetch("/api/ledger");
  if (!response.ok) {
    throw new Error(`Could not load the ledger (${response.status}).`);
  }

  const ledger = await response.json();
  const entries = Array.isArray(ledger.entries) ? ledger.entries : [];
  if (entries.length === 0) {
    ledgerContent.innerHTML = '<p class="empty-state">Your first little moment will live here.</p>';
    return;
  }

  const list = document.createElement("ul");
  list.className = "ledger-list";
  for (const entry of entries) {
    const item = document.createElement("li");
    item.textContent = entry.summary || "A moment shared";
    list.append(item);
  }
  ledgerContent.replaceChildren(list);
}

relayForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  relayStatus.textContent = "Preparing your message…";
  relayStatus.classList.remove("status-error");

  try {
    const response = await fetch("/api/relay", {
      method: "POST",
      body: new FormData(relayForm),
    });
    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.detail || `Request failed (${response.status}).`);
    }
    relayStatus.textContent = "Your message is ready.";
  } catch (error) {
    relayStatus.textContent = error.message;
    relayStatus.classList.add("status-error");
  }
});

loadLedger().catch((error) => {
  ledgerContent.textContent = error.message;
});
