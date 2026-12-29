const relayForm = document.querySelector("#relay-form");
const relayStatus = document.querySelector("#relay-status");
const relayAudio = document.querySelector("#relay-audio");
const shareLink = document.querySelector("#share-link");
const ledgerContent = document.querySelector("#ledger-content");
const promptField = document.querySelector("#prompt-message");
const promptStatus = document.querySelector("#prompt-status");
const ambientPrompts = document.querySelector("#ambient-prompts");
const shufflePromptsButton = document.querySelector("#shuffle-prompts");
const contactInput = document.querySelector("#contact-name");
const contactHint = document.querySelector("#contact-hint");
const voiceInput = document.querySelector("#voice-note");
const recordButton = document.querySelector("#record-button");
const stopButton = document.querySelector("#stop-button");
const previewButton = document.querySelector("#preview-button");
const submitButton = document.querySelector("#submit-relay");
const recordingPreview = document.querySelector("#recording-preview");
const recordingStatus = document.querySelector("#recording-status");

let mediaRecorder = null;
let mediaStream = null;
let recordedChunks = [];
let recordedBlob = null;
let recordingPreviewUrl = null;
let pageIsClosing = false;
let knownContacts = [];
let promptShuffleRound = 0;
let selectedContactId = null;
const promptSeed = new URLSearchParams(window.location.search).get("prompt_seed");
const recordingSupported =
  typeof window.MediaRecorder === "function" &&
  Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);

const replyOptions = [
  { value: "loved_hearing_this", label: "I loved hearing this" },
  { value: "tell_me_more", label: "Tell me more" },
];

function setStatus(element, message, isError = false) {
  element.textContent = message;
  element.classList.toggle("status-error", isError);
}

function stopRecordingTracks() {
  if (mediaStream) {
    for (const track of mediaStream.getTracks()) {
      track.stop();
    }
    mediaStream = null;
  }
}

function releaseRecordingPreview() {
  recordingPreview.pause();
  if (recordingPreviewUrl) {
    URL.revokeObjectURL(recordingPreviewUrl);
    recordingPreviewUrl = null;
  }
  recordingPreview.removeAttribute("src");
  recordingPreview.hidden = true;
  previewButton.disabled = true;
}

function encodeMonoWav(audioBuffer) {
  const sampleCount = audioBuffer.length;
  const dataSize = sampleCount * 2;
  const buffer = new ArrayBuffer(44 + dataSize);
  const view = new DataView(buffer);
  const writeText = (offset, text) => {
    for (let index = 0; index < text.length; index += 1) {
      view.setUint8(offset + index, text.charCodeAt(index));
    }
  };

  writeText(0, "RIFF");
  view.setUint32(4, 36 + dataSize, true);
  writeText(8, "WAVE");
  writeText(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, audioBuffer.sampleRate, true);
  view.setUint32(28, audioBuffer.sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeText(36, "data");
  view.setUint32(40, dataSize, true);

  const channels = Array.from(
    { length: audioBuffer.numberOfChannels },
    (_, channel) => audioBuffer.getChannelData(channel),
  );
  for (let index = 0; index < sampleCount; index += 1) {
    let sample = 0;
    for (const channel of channels) {
      sample += channel[index] || 0;
    }
    sample /= channels.length;
    sample = Math.max(-1, Math.min(1, sample));
    view.setInt16(
      44 + index * 2,
      sample < 0 ? sample * 0x8000 : sample * 0x7fff,
      true,
    );
  }
  return new Blob([buffer], { type: "audio/wav" });
}

async function convertRecordingToWav(blob) {
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) {
    throw new Error("This browser cannot convert recordings to WAV.");
  }
  const audioContext = new AudioContextClass();
  try {
    const audioBuffer = await audioContext.decodeAudioData(await blob.arrayBuffer());
    return encodeMonoWav(audioBuffer);
  } finally {
    await audioContext.close();
  }
}

function initializeRecorder() {
  if (!recordingSupported) {
    recordButton.disabled = true;
    setStatus(
      recordingStatus,
      "Recording is not available in this browser. Upload a WAV file instead.",
    );
    return;
  }

  recordButton.addEventListener("click", async () => {
    recordButton.disabled = true;
    submitButton.disabled = true;
    setStatus(recordingStatus, "Requesting microphone access…");
    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      recordedChunks = [];
      recordedBlob = null;
      releaseRecordingPreview();
      mediaRecorder = new MediaRecorder(mediaStream);
      let recordingFailed = false;

      mediaRecorder.addEventListener("dataavailable", (event) => {
        if (event.data.size > 0) {
          recordedChunks.push(event.data);
        }
      });
      mediaRecorder.addEventListener("error", () => {
        recordingFailed = true;
        stopRecordingTracks();
        stopButton.disabled = true;
        voiceInput.disabled = false;
        recordButton.disabled = true;
        submitButton.disabled = false;
        setStatus(recordingStatus, "Recording failed. You can try again or upload a WAV file.", true);
      });
      mediaRecorder.addEventListener("stop", async () => {
        stopRecordingTracks();
        stopButton.disabled = true;
        if (recordingFailed || pageIsClosing) {
          mediaRecorder = null;
          recordedChunks = [];
          voiceInput.disabled = false;
          recordButton.disabled = !recordingSupported || pageIsClosing;
          submitButton.disabled = pageIsClosing;
          return;
        }
        submitButton.disabled = true;
        setStatus(recordingStatus, "Preparing a WAV preview…");
        try {
          if (recordedChunks.length === 0) {
            throw new Error("The recording was empty. Please try again.");
          }
          const sourceBlob = new Blob(recordedChunks, {
            type: mediaRecorder.mimeType || "application/octet-stream",
          });
          const wavBlob = await convertRecordingToWav(sourceBlob);
          if (pageIsClosing) {
            return;
          }
          recordedBlob = wavBlob;
          recordingPreviewUrl = URL.createObjectURL(recordedBlob);
          recordingPreview.src = recordingPreviewUrl;
          recordingPreview.hidden = false;
          previewButton.disabled = false;
          setStatus(recordingStatus, "Recording ready as WAV. Preview it or submit the note.");
        } catch (error) {
          recordedBlob = null;
          setStatus(recordingStatus, error.message, true);
        } finally {
          mediaRecorder = null;
          recordedChunks = [];
          voiceInput.disabled = false;
          recordButton.disabled = false;
          submitButton.disabled = false;
        }
      });

      mediaRecorder.start();
      stopButton.disabled = false;
      voiceInput.disabled = true;
      submitButton.disabled = true;
      setStatus(recordingStatus, "Recording… Select Stop when you’re done.");
    } catch (error) {
      stopRecordingTracks();
      mediaRecorder = null;
      recordButton.disabled = false;
      voiceInput.disabled = false;
      submitButton.disabled = false;
      setStatus(
        recordingStatus,
        `Could not start recording: ${error.message}`,
        true,
      );
    }
  });

  stopButton.addEventListener("click", () => {
    if (mediaRecorder && mediaRecorder.state === "recording") {
      stopButton.disabled = true;
      mediaRecorder.stop();
    }
  });

  previewButton.addEventListener("click", async () => {
    if (!recordingPreviewUrl) {
      return;
    }
    try {
      await recordingPreview.play();
    } catch (error) {
      setStatus(recordingStatus, `Could not play the preview: ${error.message}`, true);
    }
  });

  voiceInput.addEventListener("change", () => {
    if (voiceInput.files.length > 0) {
      recordedBlob = null;
      releaseRecordingPreview();
      setStatus(recordingStatus, "Using the selected WAV upload.");
    }
  });
}

async function requestJson(url, options) {
  const response = await fetch(url, options);
  const contentType = response.headers.get("content-type") || "";
  if (!contentType.includes("application/json")) {
    const text = (await response.text()).trim();
    throw new Error(
      `Request failed (${response.status}): ${text || response.statusText || "Non-JSON response"}`,
    );
  }
  const result = await response.json();
  if (!response.ok) {
    throw new Error(
      result.detail || result.error || `Request failed (${response.status}).`,
    );
  }
  return result;
}

function appendReplyButtons(container, entry) {
  const buttonGroup = document.createElement("div");
  buttonGroup.className = "reply-buttons";
  for (const option of replyOptions) {
    const button = document.createElement("button");
    button.className = "button-secondary";
    button.type = "button";
    button.textContent = option.label;
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const reply = await requestJson("/api/reply", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            interaction_id: entry.id,
            reply: option.value,
          }),
        });
        setStatus(
          promptStatus,
          `${reply.contact_name} replied: ${reply.reply_label}.`,
        );
        await loadLedger();
      } catch (error) {
        button.disabled = false;
        setStatus(promptStatus, error.message, true);
      }
    });
    buttonGroup.append(button);
  }
  container.append(buttonGroup);
}

function renderContacts(contacts) {
  const section = document.createElement("section");
  section.className = "contact-list";
  const heading = document.createElement("h3");
  heading.textContent = "Your people";
  section.append(heading);

  for (const contact of contacts) {
    const card = document.createElement("article");
    card.className = "contact-card";
    const title = document.createElement("h4");
    title.textContent = contact.name;
    card.append(title);

    const signals = document.createElement("p");
    signals.className = "contact-signals";
    signals.textContent =
      `${contact.relay_count} relays · ${contact.replies_received} replies · ` +
      `${contact.follow_ups_asked} follow-ups asked · ` +
      `${contact.follow_ups_received} received`;
    card.append(signals);

    const lastCall = document.createElement("p");
    lastCall.className = "contact-last-call";
    lastCall.textContent = contact.last_live_call
      ? `Last live call: ${new Date(contact.last_live_call).toLocaleDateString()}`
      : "No live call recorded yet";
    card.append(lastCall);

    if (contact.escalation_nudge) {
      const nudge = document.createElement("div");
      nudge.className = "call-nudge";
      const nudgeText = document.createElement("p");
      nudgeText.textContent = "You’ve shared three or more notes since your last live call. Want to call them?";
      nudge.append(nudgeText);
      const callButton = document.createElement("button");
      callButton.className = "button-secondary";
      callButton.type = "button";
      callButton.textContent = "We had a live call";
      callButton.addEventListener("click", async () => {
        callButton.disabled = true;
        try {
          await requestJson("/api/live-call", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ contact_id: contact.id }),
          });
          setStatus(promptStatus, `Recorded a live call with ${contact.name}.`);
          await loadLedger();
        } catch (error) {
          callButton.disabled = false;
          setStatus(promptStatus, error.message, true);
        }
      });
      nudge.append(callButton);
      card.append(nudge);
    }

    section.append(card);
  }
  return section;
}

function renderEntries(entries) {
  const section = document.createElement("section");
  section.className = "interaction-list";
  const heading = document.createElement("h3");
  heading.textContent = "Recent moments";
  section.append(heading);

  for (const entry of entries.slice().reverse()) {
    const card = document.createElement("article");
    card.className = "interaction-card";
    const summary = document.createElement("p");
    summary.className = "interaction-summary";
    summary.textContent = `${entry.contact_name}: ${entry.summary || "A moment shared"}`;
    card.append(summary);

    const details = document.createElement("p");
    details.className = "interaction-details";
    details.textContent = entry.follow_up_asked
      ? "A follow-up question was asked."
      : "No follow-up question marked.";
    card.append(details);

    if (entry.reply_received) {
      const reply = document.createElement("p");
      reply.className = "reply-received";
      reply.textContent = `Reply received: ${entry.reply_label}`;
      card.append(reply);
    } else {
      appendReplyButtons(card, entry);
    }
    section.append(card);
  }
  return section;
}

function updateContactHint() {
  const suggestions = window.findContactSuggestions(
    contactInput.value,
    knownContacts,
  );
  contactHint.replaceChildren();
  contactHint.hidden = suggestions.length === 0;
  if (suggestions.length === 0) {
    return;
  }

  const message = document.createElement("p");
  message.textContent = suggestions.length === 1
    ? `Did you mean “${suggestions[0].name}”? Choose it to reuse that contact.`
    : "Did you mean one of these contacts? Choose one to reuse it; otherwise this stays separate.";
  contactHint.append(message);
  const buttons = document.createElement("div");
  buttons.className = "contact-suggestion-buttons";
  for (const suggestion of suggestions) {
    const button = document.createElement("button");
    button.className = "button-secondary";
    button.type = "button";
    button.textContent = `Use ${suggestion.name}`;
    button.addEventListener("click", () => {
      selectedContactId = suggestion.id;
      contactInput.value = suggestion.name;
      updateContactHint();
      contactInput.focus();
    });
    buttons.append(button);
  }
  contactHint.append(buttons);
}

async function loadLedger() {
  const ledger = await requestJson("/api/ledger");
  const contacts = Array.isArray(ledger.contacts) ? ledger.contacts : [];
  const entries = Array.isArray(ledger.entries) ? ledger.entries : [];
  knownContacts = contacts;
  updateContactHint();
  if (contacts.length === 0 && entries.length === 0) {
    ledgerContent.innerHTML =
      '<div class="empty-state">' +
      '<p class="empty-state-title">Your first moment will live here</p>' +
      '<p class="empty-state-copy">Send a voice note to see replies, follow-ups, and real calls side by side.</p>' +
      '</div>';
    return;
  }

  ledgerContent.replaceChildren();
  if (contacts.length > 0) {
    ledgerContent.append(renderContacts(contacts));
  }
  if (entries.length > 0) {
    ledgerContent.append(renderEntries(entries));
  }
}

const VISIBLE_PROMPT_COUNT = 2;

function renderAmbientPrompts(prompts = window.AMBIENT_PROMPTS) {
  ambientPrompts.replaceChildren();
  for (const prompt of prompts.slice(0, VISIBLE_PROMPT_COUNT)) {
    const button = document.createElement("button");
    button.className = "prompt-button";
    button.type = "button";
    button.dataset.promptId = prompt.id;
    const title = document.createElement("strong");
    title.textContent = prompt.title;
    const message = document.createElement("span");
    message.textContent = prompt.message;
    button.append(title, message);
    button.addEventListener("click", () => {
      promptField.value = prompt.message;
      relayForm.elements.follow_up_asked.checked = true;
      promptStatus.textContent = `${prompt.title} added as a thought-starter.`;
      promptField.focus();
    });
    ambientPrompts.append(button);
  }
}

shufflePromptsButton.addEventListener("click", () => {
  promptShuffleRound += 1;
  const previousIds = Array.from(ambientPrompts.children, (button) => (
    button.dataset.promptId
  ));
  let prompts = promptSeed
    ? window.seededAmbientPromptOrder(
      `${promptSeed}:${promptShuffleRound}`,
      previousIds,
    )
    : window.randomAmbientPromptOrder(previousIds);
  if (!promptSeed) {
    const freshPrompts = prompts.filter((prompt) => !previousIds.includes(prompt.id));
    if (freshPrompts.length >= VISIBLE_PROMPT_COUNT) {
      prompts = freshPrompts;
    }
  }
  renderAmbientPrompts(prompts);
  setStatus(
    promptStatus,
    promptSeed
      ? `Showing 2 fresh starters. Seed: ${promptSeed}.`
      : "Showing 2 fresh starters.",
  );
});

contactInput.addEventListener("input", () => {
  selectedContactId = null;
  updateContactHint();
});

relayForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (mediaRecorder && mediaRecorder.state === "recording") {
    setStatus(recordingStatus, "Stop the recording before preparing your message.", true);
    stopButton.focus();
    return;
  }
  const uploadedFile = voiceInput.files[0];
  if (!recordedBlob && !uploadedFile) {
    setStatus(recordingStatus, "Record a voice note or upload a WAV file.", true);
    recordButton.focus();
    return;
  }
  if (!recordedBlob && !uploadedFile.name.toLowerCase().endsWith(".wav")) {
    setStatus(recordingStatus, "The relay accepts WAV uploads. Record a note or choose a .wav file.", true);
    return;
  }
  setStatus(relayStatus, "Preparing your message…");
  relayAudio.replaceChildren();
  shareLink.replaceChildren();

  try {
    const formData = new FormData(relayForm);
    if (selectedContactId) {
      formData.set("contact_id", selectedContactId);
    }
    if (recordedBlob) {
      formData.set("voice_note", recordedBlob, "recorded-note.wav");
    }
    const result = await requestJson("/api/relay", {
      method: "POST",
      body: formData,
    });
    const escalationMessage = result.escalation_nudge
      ? " Want to call them?"
      : "";
    setStatus(
      relayStatus,
      `Your message is ready for ${result.contact_name}.${escalationMessage}`,
    );
    if (result.audio_url) {
      const audio = document.createElement("audio");
      audio.controls = true;
      audio.src = result.audio_url;
      audio.setAttribute("aria-label", "Prepared relay audio");
      relayAudio.append(audio);
    }
    if (result.share_url) {
      const shareUrl = new URL(result.share_url, window.location.origin);
      if (shareUrl.origin === window.location.origin && shareUrl.pathname.startsWith("/share/")) {
        const link = document.createElement("a");
        link.className = "button-secondary share-view-link";
        link.href = shareUrl.pathname;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = "Share link / Recipient’s view";
        shareLink.append(link);
      }
    }
    await loadLedger();
  } catch (error) {
    setStatus(relayStatus, error.message, true);
  }
});

window.addEventListener("pagehide", () => {
  pageIsClosing = true;
  stopRecordingTracks();
  if (mediaRecorder && mediaRecorder.state === "recording") {
    voiceInput.disabled = false;
    mediaRecorder.stop();
  }
  releaseRecordingPreview();
});

initializeRecorder();
renderAmbientPrompts();
updateContactHint();
loadLedger().catch((error) => {
  ledgerContent.textContent = error.message;
});
