const replyButtons = document.querySelector("#reply-buttons");
const replyStatus = document.querySelector("#reply-status");

if (replyButtons) {
  replyButtons.addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-reply]");
    if (!button || !replyButtons.contains(button)) {
      return;
    }

    button.disabled = true;
    try {
      const response = await fetch("/api/reply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          interaction_id: replyButtons.dataset.interactionId,
          reply: button.dataset.reply,
        }),
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.detail || `Reply failed (${response.status}).`);
      }
      replyStatus.textContent = `Thanks for replying: ${result.reply_label}.`;
      replyButtons.replaceChildren();
    } catch (error) {
      button.disabled = false;
      replyStatus.textContent = error.message;
      replyStatus.classList.add("status-error");
    }
  });
}
