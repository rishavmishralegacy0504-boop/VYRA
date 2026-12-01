/* VYRA Voice-First Frontend Controller */

let currentState = null;
let discreetMode = false;
let lastBatchId = null;
let undoTimer = null;
let recognition = null;
let isListening = false;

const HTML_ESCAPE_MAP = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => HTML_ESCAPE_MAP[ch]);
}

function showErrorBanner(message) {
  els.assistantBanner.classList.remove("hidden");
  els.assistantBanner.classList.add("warning");
  els.replyPrivacyTag.classList.toggle("hidden", !discreetMode);
  els.assistantReplyText.textContent = message;
}

const els = {
  shopName: document.getElementById("shop-name"),
  engineStatus: document.getElementById("engine-status-text"),
  metricSales: document.getElementById("metric-sales"),
  metricExpense: document.getElementById("metric-expense"),
  metricUdhaar: document.getElementById("metric-udhaar"),
  restockBadge: document.getElementById("restock-badge"),
  customersList: document.getElementById("customers-list"),
  transactionsList: document.getElementById("transactions-list"),
  restockList: document.getElementById("restock-list"),
  dailyRecapCard: document.getElementById("daily-recap-card"),
  remindersList: document.getElementById("reminders-list"),
  sentRemindersList: document.getElementById("sent-reminders-list"),
  assistantBanner: document.getElementById("assistant-banner"),
  assistantReplyText: document.getElementById("assistant-reply-text"),
  replyPrivacyTag: document.getElementById("reply-privacy-tag"),
  clarificationBox: document.getElementById("clarification-box"),
  undoToast: document.getElementById("undo-toast"),
  undoText: document.getElementById("undo-text"),
  undoBtn: document.getElementById("undo-btn"),
  micBtn: document.getElementById("mic-btn"),
  micStateLabel: document.getElementById("mic-state-label"),
  manualInput: document.getElementById("manual-transcript"),
  sendTextBtn: document.getElementById("send-text-btn"),
  discreetToggle: document.getElementById("discreet-toggle"),
  discreetLabel: document.getElementById("discreet-label"),
  resetBtn: document.getElementById("reset-btn"),
};

function setMicState(state) {
  els.micBtn.className = `mic-btn state-${state}`;
  const labels = {
    idle: "Idle",
    listening: "Listening",
    processing: "Processing",
    clarify: "Clarify",
  };
  els.micStateLabel.textContent = labels[state] || "Idle";
}

function speakReply(text) {
  if (discreetMode) {
    if (navigator.vibrate) navigator.vibrate([40, 30, 40]);
    return;
  }
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = "hi-IN";
    utter.rate = 1.02;
    window.speechSynthesis.speak(utter);
  }
}

function showUndo(batchId) {
  if (!batchId) return;
  lastBatchId = batchId;
  els.undoToast.classList.remove("hidden");
  clearTimeout(undoTimer);
  undoTimer = setTimeout(() => {
    els.undoToast.classList.add("hidden");
    lastBatchId = null;
  }, 5500);
}

function renderState(state) {
  if (!state) return;
  currentState = state;
  els.shopName.textContent = state.shop_name;
  if (state.engine && state.engine.mode_label) {
    els.engineStatus.textContent = state.engine.mode_label;
  }

  els.metricSales.textContent = `₹${Number(state.summary.today_sales_inr) || 0}`;
  els.metricExpense.textContent = `₹${Number(state.summary.today_expenses_inr) || 0}`;
  els.metricUdhaar.textContent = `₹${Number(state.summary.total_udhaar_inr) || 0}`;
  els.restockBadge.textContent = String(Number(state.summary.pending_restocks) || 0);

  // Customers (XSS-safe)
  els.customersList.innerHTML = state.customers
    .map(
      (c) => `
      <div class="item-card">
        <div>
          <div class="item-title">${escapeHtml(c.name)}</div>
          <div class="item-meta">${escapeHtml(c.alias)} · ${escapeHtml(c.phone)}</div>
        </div>
        <div class="item-right">
          <span class="amount-pill">₹${Number(c.balance_inr) || 0}</span>
          <button class="action-btn" data-reminder-id="${escapeHtml(c.id)}">Send UPI Reminder</button>
        </div>
      </div>`
    )
    .join("");

  // Transactions (XSS-safe)
  els.transactionsList.innerHTML = state.transactions
    .slice(0, 8)
    .map(
      (t) => `
      <div class="item-card">
        <div>
          <div class="item-title">${escapeHtml(t.customer_name)} (${escapeHtml(String(t.type).replace("_", " "))})</div>
          <div class="item-meta">${(t.items || []).map(escapeHtml).join(", ")} · ${escapeHtml(t.timestamp)}</div>
        </div>
        <div class="item-right">
          <span class="amount-pill">₹${Number(t.amount_inr) || 0}</span>
          <span class="status-badge status-approved">${Math.round((Number(t.confidence) || 0) * 100)}% conf</span>
        </div>
      </div>`
    )
    .join("");

  // Restock Queue (XSS-safe)
  els.restockList.innerHTML = state.restock_queue
    .map((r) => {
      const isPending = r.status === "Pending Approval";
      return `
      <div class="item-card">
        <div>
          <div class="item-title">${escapeHtml(r.item_name)}</div>
          <div class="item-meta">${Number(r.qty) || 0} ${escapeHtml(r.unit)} · Added ${escapeHtml(r.timestamp)}</div>
        </div>
        <div class="item-right">
          <span class="status-badge ${isPending ? "status-pending" : "status-approved"}">${escapeHtml(r.status)}</span>
          ${isPending ? `<button class="action-btn" data-restock-id="${escapeHtml(r.id)}">Approve Order</button>` : ""}
        </div>
      </div>`;
    })
    .join("");

  // Daily Summary & Reminders (XSS-safe)
  els.dailyRecapCard.innerHTML = `
    <strong>Spoken Closing Recap:</strong><br/>
    Total Sales: <b>₹${Number(state.summary.today_sales_inr) || 0}</b> (Cash: ₹${Number(state.summary.today_cash_inr) || 0}) ·
    Expenses: <b>₹${Number(state.summary.today_expenses_inr) || 0}</b> ·
    Outstanding Udhaar: <b>₹${Number(state.summary.total_udhaar_inr) || 0}</b>
  `;

  els.remindersList.innerHTML =
    state.pending_reminders.length === 0
      ? `<div class="item-card"><div class="item-meta">No overdue reminders above ₹300.</div></div>`
      : state.pending_reminders
          .map(
            (rem) => `
          <div class="item-card">
            <div>
              <div class="item-title">${escapeHtml(rem.customer_name)} - ₹${Number(rem.amount_inr) || 0}</div>
              <div class="item-meta">"${escapeHtml(rem.upi_draft)}"</div>
            </div>
            <div class="item-right">
              <button class="action-btn" data-reminder-id="${escapeHtml(rem.customer_id)}">Approve &amp; Send</button>
            </div>
          </div>`
          )
          .join("");

  els.sentRemindersList.innerHTML =
    state.reminders_sent.length === 0
      ? `<div class="item-card"><div class="item-meta">No WhatsApp reminders sent yet today.</div></div>`
      : state.reminders_sent
          .map(
            (s) => `
          <div class="item-card">
            <div>
              <div class="item-title">${escapeHtml(s.customer_name)} (₹${Number(s.amount_inr) || 0})</div>
              <div class="item-meta">${escapeHtml(s.channel)} · ${escapeHtml(s.timestamp)}</div>
            </div>
            <span class="status-badge status-approved">Sent</span>
          </div>`
          )
          .join("");
}

function renderClarification(clar) {
  els.clarificationBox.innerHTML = "";
  if (!clar) {
    els.clarificationBox.classList.add("hidden");
    return;
  }
  els.clarificationBox.classList.remove("hidden");

  if (clar.candidates && clar.candidates.length > 0 && clar.amount_inr) {
    clar.candidates.forEach((cand) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "clarify-choice-btn";
      btn.textContent = `${cand.name} (Bal: ₹${cand.balance_inr})`;
      btn.onclick = () =>
        submitClarification({
          intent: clar.intent,
          customer_id: cand.id,
          amount_inr: clar.amount_inr,
          items: clar.items || [],
          discreet_mode: discreetMode,
        });
      els.clarificationBox.appendChild(btn);
    });
  } else {
    const row = document.createElement("div");
    row.className = "clarify-input-row";
    const amtInput = document.createElement("input");
    amtInput.type = "number";
    amtInput.min = "1";
    amtInput.placeholder = "Enter amount (₹)";
    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.className = "clarify-choice-btn";
    saveBtn.textContent = "Confirm & Save";
    saveBtn.onclick = () => {
      const val = parseInt(amtInput.value, 10);
      if (!val || val <= 0) {
        showErrorBanner("Please enter a valid amount greater than ₹0.");
        return;
      }
      submitClarification({
        intent: clar.intent,
        customer_name: clar.customer_query || "Walk-in Customer",
        amount_inr: val,
        items: clar.items || [],
        expense_label: clar.expense_label,
        discreet_mode: discreetMode,
      });
    };
    row.appendChild(amtInput);
    row.appendChild(saveBtn);
    els.clarificationBox.appendChild(row);
  }
}

async function submitTranscript(transcript) {
  if (!transcript.trim()) return;
  setMicState("processing");

  try {
    const res = await fetch("/api/voice", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ transcript, discreet_mode: discreetMode, lang: "hi-IN" }),
    });
    if (!res.ok) {
      throw new Error(`Server error (${res.status})`);
    }
    const data = await res.json();

    els.assistantBanner.classList.remove("hidden", "warning");
    els.replyPrivacyTag.classList.toggle("hidden", !discreetMode);
    els.assistantReplyText.textContent = data.spoken_reply;
    speakReply(data.spoken_reply);

    if (data.status === "needs_clarification") {
      setMicState("clarify");
      els.assistantBanner.classList.add("warning");
      renderClarification(data.clarification);
    } else {
      setMicState("idle");
      renderClarification(null);
      if (data.status === "ok") {
        showUndo(data.batch_id);
      }
    }
    renderState(data.state);
  } catch (err) {
    setMicState("idle");
    showErrorBanner("Network error: could not reach VYRA server. Please try again.");
  }
}

async function submitClarification(payload) {
  setMicState("processing");
  try {
    const res = await fetch("/api/clarify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const errBody = await res.json().catch(() => ({}));
      throw new Error(errBody.detail || `Server error (${res.status})`);
    }
    const data = await res.json();
    setMicState("idle");
    els.assistantBanner.classList.remove("warning");
    els.assistantReplyText.textContent = data.spoken_reply;
    renderClarification(null);
    speakReply(data.spoken_reply);
    showUndo(data.batch_id);
    renderState(data.state);
  } catch (err) {
    setMicState("idle");
    showErrorBanner(`Could not save entry: ${err.message}`);
  }
}

async function approveRestock(itemId) {
  try {
    const res = await fetch(`/api/restock/${encodeURIComponent(itemId)}/approve`, { method: "POST" });
    if (!res.ok) throw new Error(`Server error (${res.status})`);
    const data = await res.json();
    renderState(data.state);
  } catch (err) {
    showErrorBanner("Failed to approve restock order. Please try again.");
  }
}

async function sendReminder(customerId) {
  try {
    const res = await fetch(`/api/reminders/${encodeURIComponent(customerId)}/send`, { method: "POST" });
    if (!res.ok) throw new Error(`Server error (${res.status})`);
    const data = await res.json();
    els.assistantBanner.classList.remove("hidden", "warning");
    els.assistantReplyText.textContent = `WhatsApp UPI reminder approved and sent to ${data.reminder.customer_name}.`;
    renderState(data.state);
  } catch (err) {
    showErrorBanner("Failed to send reminder. Please try again.");
  }
}

// Delegated click handlers for dynamic buttons (replaces inline onclick)
document.addEventListener("click", (e) => {
  const remBtn = e.target.closest("[data-reminder-id]");
  if (remBtn) {
    sendReminder(remBtn.dataset.reminderId);
    return;
  }
  const rstBtn = e.target.closest("[data-restock-id]");
  if (rstBtn) {
    approveRestock(rstBtn.dataset.restockId);
  }
});

// Tabs
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`panel-${btn.dataset.tab}`).classList.add("active");
  });
});

// Demo preset chips
document.querySelectorAll(".chip-btn").forEach((chip) => {
  chip.addEventListener("click", () => {
    els.manualInput.value = chip.dataset.phrase;
    submitTranscript(chip.dataset.phrase);
  });
});

// Manual text run
els.sendTextBtn.addEventListener("click", () => submitTranscript(els.manualInput.value));
els.manualInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") submitTranscript(els.manualInput.value);
});

// Discreet Mode toggle
els.discreetToggle.addEventListener("click", () => {
  discreetMode = !discreetMode;
  els.discreetToggle.classList.toggle("active", discreetMode);
  els.discreetLabel.textContent = discreetMode ? "Discreet: ON" : "Discreet: OFF";
});

// Undo button
els.undoBtn.addEventListener("click", async () => {
  if (!lastBatchId) return;
  try {
    const res = await fetch(`/api/undo/${encodeURIComponent(lastBatchId)}`, { method: "POST" });
    if (!res.ok) throw new Error(`Server error (${res.status})`);
    const data = await res.json();
    renderState(data.state);
    els.undoToast.classList.add("hidden");
    els.assistantReplyText.textContent = "Last voice entry undone.";
  } catch (err) {
    showErrorBanner("Could not undo last entry.");
  }
});

// Reset button
els.resetBtn.addEventListener("click", async () => {
  try {
    const res = await fetch("/api/reset", { method: "POST" });
    if (!res.ok) throw new Error(`Server error (${res.status})`);
    const data = await res.json();
    els.assistantBanner.classList.add("hidden");
    renderState(data.state);
  } catch (err) {
    showErrorBanner("Could not reset demo data.");
  }
});

// Live Web Speech API Mic
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SpeechRecognition) {
  recognition = new SpeechRecognition();
  recognition.lang = "hi-IN";
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;

  recognition.onresult = (event) => {
    const text = event.results[0][0].transcript;
    els.manualInput.value = text;
    isListening = false;
    submitTranscript(text);
  };

  recognition.onerror = () => {
    isListening = false;
    setMicState("idle");
  };

  recognition.onend = () => {
    if (isListening) {
      isListening = false;
      setMicState("idle");
    }
  };
}

els.micBtn.addEventListener("click", () => {
  if (!recognition) {
    els.assistantBanner.classList.remove("hidden");
    els.assistantReplyText.textContent =
      "Live browser mic unavailable here – use the quick Hinglish voice chips below or type a command.";
    return;
  }
  if (isListening) {
    recognition.stop();
    isListening = false;
    setMicState("idle");
  } else {
    isListening = true;
    setMicState("listening");
    recognition.start();
  }
});

// Initial load
fetch("/api/state")
  .then((r) => {
    if (!r.ok) throw new Error(`Server error (${r.status})`);
    return r.json();
  })
  .then(renderState)
  .catch(() => {
    showErrorBanner("Unable to load shop data from server.");
  });
