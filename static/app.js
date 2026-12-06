const state = {
  mode: "login",
  user: null,
  documents: [],
  messages: [],
  pollTimer: null,
  aiProvider: sessionStorage.getItem("ai_provider") || "",
  aiApiKey: sessionStorage.getItem("ai_api_key") || "",
};

const MODEL_META = {
  alcazar: {
    image: "/static/images/alcazar.jpg",
    tagline: "6 & 7 Seater SUV • Level 2 ADAS",
    barClass: "bar-alcazar",
    prompt: "List the key specifications and features of the Hyundai Alcazar.",
  },
  creta: {
    image: "/static/images/creta.jpg",
    tagline: "5-Seater Midsize SUV • 36 Safety Features",
    barClass: "bar-creta",
    prompt: "List the key specifications, engines, and variants of the Hyundai Creta.",
  },
  i20: {
    image: "/static/images/i20.jpg",
    tagline: "Premium Hatchback • Bluelink & Sunroof",
    barClass: "bar-i20",
    prompt: "List the key specifications, mileage, and safety features of the Hyundai i20.",
  },
  aura: {
    image: "/static/images/aura.jpg",
    tagline: "Compact Sedan • 402L Boot & CNG Option",
    barClass: "bar-aura",
    prompt: "List the key specifications, boot space, and mileage of the Hyundai Aura.",
  },
};

function getModelMeta(modelName) {
  const key = (modelName || "").trim().toLowerCase();
  return (
    MODEL_META[key] || {
      image: "/static/images/creta.jpg",
      tagline: "Hyundai PDF Brochure",
      barClass: "bar-default",
      prompt: `Summarize the key specifications and features of the Hyundai ${modelName}.`,
    }
  );
}

const els = {
  authScreen: document.getElementById("auth-screen"),
  appShell: document.getElementById("app-shell"),
  tabLogin: document.getElementById("tab-login"),
  tabRegister: document.getElementById("tab-register"),
  authForm: document.getElementById("auth-form"),
  nameGroup: document.getElementById("register-name-group"),
  authName: document.getElementById("auth-name"),
  authEmail: document.getElementById("auth-email"),
  authPassword: document.getElementById("auth-password"),
  authError: document.getElementById("auth-error"),
  authSubmit: document.getElementById("auth-submit"),
  demoFillBox: document.getElementById("demo-fill-box"),
  fillDemoBtn: document.getElementById("fill-demo-btn"),
  userDisplayName: document.getElementById("user-display-name"),
  ragStatusPill: document.getElementById("rag-status-pill"),
  docCountBadge: document.getElementById("doc-count-badge"),
  navChat: document.getElementById("nav-chat"),
  navDocs: document.getElementById("nav-docs"),
  viewChat: document.getElementById("view-chat"),
  viewDocs: document.getElementById("view-docs"),
  chatSidebar: document.getElementById("chat-sidebar"),
  mobileMenuBtn: document.getElementById("mobile-menu-btn"),
  indexedModelsList: document.getElementById("indexed-models-list"),
  chatMessages: document.getElementById("chat-messages"),
  chatForm: document.getElementById("chat-form"),
  chatInput: document.getElementById("chat-input"),
  chatSendBtn: document.getElementById("chat-send-btn"),
  clearChatBtn: document.getElementById("clear-chat-btn"),
  uploadForm: document.getElementById("upload-form"),
  docFileInput: document.getElementById("doc-file-input"),
  docModelInput: document.getElementById("doc-model-input"),
  uploadSubmitBtn: document.getElementById("upload-submit-btn"),
  uploadFeedback: document.getElementById("upload-feedback"),
  docsCardGrid: document.getElementById("docs-card-grid"),
  docsTableBody: document.getElementById("docs-table-body"),
  refreshDocsBtn: document.getElementById("refresh-docs-btn"),
  logoutBtn: document.getElementById("logout-btn"),
  chunksModal: document.getElementById("chunks-modal"),
  chunksModalTitle: document.getElementById("chunks-modal-title"),
  chunksModalBody: document.getElementById("chunks-modal-body"),
  settingsModal: document.getElementById("settings-modal"),
  openSettingsBtn: document.getElementById("open-settings-btn"),
  settingProvider: document.getElementById("setting-provider"),
  settingApikey: document.getElementById("setting-apikey"),
  saveSettingsBtn: document.getElementById("save-settings-btn"),
};

async function apiFetch(url, options = {}) {
  const token = localStorage.getItem("hyundai_token");
  const headers = { ...(options.headers || {}) };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  const resp = await fetch(url, { ...options, headers, credentials: "include" });
  if (resp.status === 401 && url !== "/api/auth/login" && url !== "/api/auth/register") {
    handleLogoutUI();
    throw new Error("Session expired. Please sign in again.");
  }
  return resp;
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text ?? "";
  return div.innerHTML;
}

function renderMarkdown(mdText) {
  if (window.marked && typeof window.marked.parse === "function") {
    return window.marked.parse(mdText || "", { breaks: true, gfm: true });
  }
  return `<p>${escapeHtml(mdText).replace(/\n/g, "<br>")}</p>`;
}

function formatDate(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function setAuthMode(mode) {
  state.mode = mode;
  els.authError.classList.add("hidden");
  if (mode === "register") {
    els.tabRegister.classList.add("active");
    els.tabLogin.classList.remove("active");
    els.nameGroup.classList.remove("hidden");
    els.authName.required = true;
    els.authSubmit.textContent = "Create Account";
    els.demoFillBox.classList.add("hidden");
  } else {
    els.tabLogin.classList.add("active");
    els.tabRegister.classList.remove("active");
    els.nameGroup.classList.add("hidden");
    els.authName.required = false;
    els.authSubmit.textContent = "Sign In to Showroom";
    els.demoFillBox.classList.remove("hidden");
  }
}

function showAppShell(user) {
  state.user = user;
  els.userDisplayName.textContent = user.full_name || user.email;
  els.authScreen.classList.add("hidden");
  els.appShell.classList.remove("hidden");
  loadHealth();
  loadDocuments();
  loadChatHistory();
}

function handleLogoutUI() {
  localStorage.removeItem("hyundai_token");
  state.user = null;
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
  els.appShell.classList.add("hidden");
  els.authScreen.classList.remove("hidden");
}

function switchTab(tab) {
  if (tab === "docs") {
    els.navDocs.classList.add("active");
    els.navChat.classList.remove("active");
    els.viewDocs.classList.remove("hidden");
    els.viewChat.classList.add("hidden");
    loadDocuments();
  } else {
    els.navChat.classList.add("active");
    els.navDocs.classList.remove("active");
    els.viewChat.classList.remove("hidden");
    els.viewDocs.classList.add("hidden");
  }
}

async function loadHealth() {
  try {
    const resp = await fetch("/api/health");
    const data = await resp.json();
    const providerLabel = state.aiApiKey
      ? `${state.aiProvider || "custom"} (session key)`
      : data.llm_provider;
    els.ragStatusPill.textContent = `${data.documents_indexed} brochures indexed • ${providerLabel}`;
  } catch {
    els.ragStatusPill.textContent = "Ready";
  }
}

async function loadDocuments() {
  try {
    const resp = await apiFetch("/api/documents");
    const data = await resp.json();
    state.documents = data.documents || [];
    renderDocuments();
    if (!state.messages.length) {
      renderMessages();
    }
  } catch (err) {
    console.error(err);
  }
}

function renderDocuments() {
  const docs = state.documents;
  els.docCountBadge.textContent = String(docs.length);

  const indexedDocs = docs.filter((d) => d.status === "indexed");
  const seenModels = new Set();
  const uniqueIndexed = indexedDocs.filter((d) => {
    const k = d.vehicle_model.toLowerCase();
    if (seenModels.has(k)) return false;
    seenModels.add(k);
    return true;
  });

  if (uniqueIndexed.length === 0) {
    els.indexedModelsList.innerHTML = `<span class="muted">No indexed brochures yet</span>`;
  } else {
    els.indexedModelsList.innerHTML = uniqueIndexed
      .map((d) => {
        const meta = getModelMeta(d.vehicle_model);
        return `
          <button class="model-chip-card" type="button" onclick="askModelPrompt('${escapeHtml(d.vehicle_model).replace(/'/g, "\\'")}')">
            <img class="model-chip-thumb" src="${meta.image}" alt="Hyundai ${escapeHtml(d.vehicle_model)}" />
            <span>Hyundai ${escapeHtml(d.vehicle_model)}</span>
          </button>
        `;
      })
      .join("");
  }

  if (docs.length === 0) {
    els.docsCardGrid.innerHTML = `<p class="muted">No brochures uploaded yet. Upload a Hyundai PDF above to begin.</p>`;
    els.docsTableBody.innerHTML = `<tr><td colspan="6" class="empty-cell">No brochures uploaded yet. Upload a Hyundai PDF above to begin.</td></tr>`;
    return;
  }

  els.docsCardGrid.innerHTML = docs
    .map((doc) => {
      const meta = getModelMeta(doc.vehicle_model);
      const statusClass = `status-${escapeHtml(doc.status)}`;
      return `
        <article class="car-card">
          <div class="car-card-media">
            <img src="${meta.image}" alt="Hyundai ${escapeHtml(doc.vehicle_model)}" />
            <span class="car-card-tag">Hyundai ${escapeHtml(doc.vehicle_model)}</span>
          </div>
          <div class="car-card-bar ${meta.barClass}"></div>
          <div class="car-card-body">
            <div class="car-card-title">${escapeHtml(doc.filename)}</div>
            <div class="car-card-meta">
              ${doc.page_count || 0} pages • ${doc.chunk_count || 0} indexed chunks
            </div>
            <div>
              <span class="status-badge ${statusClass}">${escapeHtml(doc.status)}</span>
            </div>
            <div class="car-card-actions">
              <a class="btn btn-accent btn-sm" href="/api/documents/${doc.id}/file" target="_blank" rel="noopener">View PDF</a>
              <button class="btn btn-outline btn-sm" type="button" onclick="inspectChunks(${doc.id})">Chunks</button>
              <button class="btn btn-danger btn-sm" type="button" onclick="deleteDoc(${doc.id}, '${escapeHtml(doc.filename).replace(/'/g, "\\'")}')">Delete</button>
            </div>
          </div>
        </article>
      `;
    })
    .join("");

  els.docsTableBody.innerHTML = docs
    .map((doc) => {
      const statusClass = `status-${escapeHtml(doc.status)}`;
      const errTip = doc.error_message ? ` title="${escapeHtml(doc.error_message)}"` : "";
      return `
        <tr>
          <td><strong>${escapeHtml(doc.filename)}</strong></td>
          <td><span class="model-chip">Hyundai ${escapeHtml(doc.vehicle_model)}</span></td>
          <td>${escapeHtml(formatDate(doc.upload_date))}</td>
          <td>${doc.page_count || 0} pages / ${doc.chunk_count || 0} chunks</td>
          <td><span class="status-badge ${statusClass}"${errTip}>${escapeHtml(doc.status)}</span></td>
          <td class="actions-cell">
            <a class="btn btn-secondary btn-sm" href="/api/documents/${doc.id}/file" target="_blank" rel="noopener">View PDF</a>
            <button class="btn btn-outline btn-sm" type="button" onclick="inspectChunks(${doc.id})">Chunks</button>
            <button class="btn btn-danger btn-sm" type="button" onclick="deleteDoc(${doc.id}, '${escapeHtml(doc.filename).replace(/'/g, "\\'")}')">Delete</button>
          </td>
        </tr>
      `;
    })
    .join("");

  const hasPending = docs.some((d) => d.status === "pending" || d.status === "processing");
  if (hasPending && !state.pollTimer) {
    state.pollTimer = setInterval(loadDocuments, 1500);
  } else if (!hasPending && state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
    loadHealth();
  }
}

window.askModelPrompt = function (modelName) {
  const meta = getModelMeta(modelName);
  els.chatSidebar.classList.remove("open");
  switchTab("chat");
  sendChatMessage(meta.prompt);
};

window.inspectChunks = async function (docId) {
  try {
    const resp = await apiFetch(`/api/documents/${docId}/chunks`);
    const data = await resp.json();
    els.chunksModalTitle.textContent = `${data.document.filename} (${data.document.vehicle_model})`;
    if (!data.chunks.length) {
      els.chunksModalBody.innerHTML = `<p class="muted">No extracted chunks available.</p>`;
    } else {
      els.chunksModalBody.innerHTML = data.chunks
        .map(
          (c, i) => `
          <div class="chunk-card">
            <div class="chunk-head">Chunk #${i + 1} • Page ${c.page_number} • ${escapeHtml(c.section_title)}</div>
            <div class="chunk-text">${escapeHtml(c.content)}</div>
          </div>
        `
        )
        .join("");
    }
    els.chunksModal.classList.remove("hidden");
  } catch (err) {
    alert(err.message);
  }
};

window.deleteDoc = async function (docId, filename) {
  if (!confirm(`Delete "${filename}" and remove it from the RAG index?`)) return;
  try {
    const resp = await apiFetch(`/api/documents/${docId}`, { method: "DELETE" });
    if (!resp.ok) {
      const err = await resp.json();
      throw new Error(err.detail || "Delete failed");
    }
    await loadDocuments();
    await loadHealth();
  } catch (err) {
    alert(err.message);
  }
};

async function loadChatHistory() {
  try {
    const resp = await apiFetch("/api/chat/history");
    const data = await resp.json();
    state.messages = data.messages || [];
    renderMessages();
  } catch (err) {
    console.error(err);
  }
}

function renderShowroomCardsHtml() {
  const indexed = state.documents.filter((d) => d.status === "indexed");
  const cardsSource = indexed.length
    ? indexed
    : [
        { id: null, vehicle_model: "Alcazar", filename: "Hyundai_Alcazar_Brochure.pdf" },
        { id: null, vehicle_model: "Creta", filename: "Hyundai_Creta_Brochure.pdf" },
        { id: null, vehicle_model: "i20", filename: "Hyundai_i20_Brochure.pdf" },
        { id: null, vehicle_model: "Aura", filename: "Hyundai_Aura_Brochure.pdf" },
      ];

  return `
    <div class="showroom-grid">
      ${cardsSource
        .slice(0, 8)
        .map((doc) => {
          const meta = getModelMeta(doc.vehicle_model);
          const pdfBtn = doc.id
            ? `<a class="btn btn-secondary btn-sm" href="/api/documents/${doc.id}/file" target="_blank" rel="noopener">View PDF</a>`
            : "";
          return `
            <article class="car-card">
              <div class="car-card-media">
                <img src="${meta.image}" alt="Hyundai ${escapeHtml(doc.vehicle_model)}" />
                <span class="car-card-tag">Hyundai ${escapeHtml(doc.vehicle_model)}</span>
              </div>
              <div class="car-card-bar ${meta.barClass}"></div>
              <div class="car-card-body">
                <div class="car-card-title">Hyundai ${escapeHtml(doc.vehicle_model)}</div>
                <div class="car-card-meta">${escapeHtml(meta.tagline)}</div>
                <div class="car-card-actions">
                  <button class="btn btn-primary btn-sm" type="button" onclick="askModelPrompt('${escapeHtml(doc.vehicle_model).replace(/'/g, "\\'")}')">Ask AI</button>
                  ${pdfBtn}
                </div>
              </div>
            </article>
          `;
        })
        .join("")}
    </div>
  `;
}

function renderMessages() {
  if (!state.messages.length) {
    els.chatMessages.innerHTML = `
      <div class="welcome-banner">
        <h2>Welcome to the Hyundai Digital Showroom &amp; AI Consultant</h2>
        <p>
          Select any Hyundai model card below or ask a question to explore verified specs,
          compare vehicles &amp; variants, or open the illustrated PDF brochures.
        </p>
      </div>
      ${renderShowroomCardsHtml()}
    `;
    return;
  }

  els.chatMessages.innerHTML = state.messages
    .map((m) => {
      const bodyHtml =
        m.role === "assistant"
          ? renderMarkdown(m.content)
          : `<p>${escapeHtml(m.content).replace(/\n/g, "<br>")}</p>`;

      let sourcesHtml = "";
      if (m.role === "assistant" && Array.isArray(m.sources) && m.sources.length > 0) {
        const items = m.sources
          .map(
            (s) => `
            <div class="source-item">
              <div class="source-meta">${escapeHtml(s.document_name)} • ${escapeHtml(s.vehicle_model)} • Page ${s.page_number} (${escapeHtml(s.section_title)})</div>
              <div class="source-snippet">${escapeHtml(s.snippet)}</div>
            </div>
          `
          )
          .join("");
        sourcesHtml = `
          <details class="sources-box">
            <summary>Source References (${m.sources.length} brochure excerpts)</summary>
            ${items}
          </details>
        `;
      }

      return `
        <div class="msg-row ${escapeHtml(m.role)}">
          <div class="msg-bubble">
            ${bodyHtml}
            ${sourcesHtml}
          </div>
        </div>
      `;
    })
    .join("");

  els.chatMessages.scrollTop = els.chatMessages.scrollHeight;
}

async function sendChatMessage(text) {
  const trimmed = text.trim();
  if (!trimmed) return;

  els.chatInput.value = "";
  els.chatSendBtn.disabled = true;
  els.chatSendBtn.textContent = "Thinking...";

  state.messages.push({ role: "user", content: trimmed, sources: [] });
  renderMessages();

  try {
    const resp = await apiFetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: trimmed,
        provider: state.aiProvider || null,
        api_key: state.aiApiKey || null,
      }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.detail || "Failed to generate response.");
    }
    state.messages.pop();
    state.messages.push(data.user_message, data.assistant_message);
    renderMessages();
  } catch (err) {
    state.messages.push({
      role: "assistant",
      content: `**Error:** ${err.message}`,
      sources: [],
    });
    renderMessages();
  } finally {
    els.chatSendBtn.disabled = false;
    els.chatSendBtn.textContent = "Send";
  }
}

// Event Listeners
els.tabLogin.addEventListener("click", () => setAuthMode("login"));
els.tabRegister.addEventListener("click", () => setAuthMode("register"));

els.fillDemoBtn.addEventListener("click", () => {
  els.authEmail.value = "consultant@hyundai-assistant.com";
  els.authPassword.value = "Hyundai@2026";
});

els.authForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  els.authError.classList.add("hidden");
  els.authSubmit.disabled = true;

  const endpoint = state.mode === "register" ? "/api/auth/register" : "/api/auth/login";
  const payload =
    state.mode === "register"
      ? {
          full_name: els.authName.value.trim(),
          email: els.authEmail.value.trim(),
          password: els.authPassword.value,
        }
      : {
          email: els.authEmail.value.trim(),
          password: els.authPassword.value,
        };

  try {
    const resp = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      credentials: "include",
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.detail || "Authentication failed");
    }
    localStorage.setItem("hyundai_token", data.access_token);
    showAppShell(data.user);
  } catch (err) {
    els.authError.textContent = err.message;
    els.authError.classList.remove("hidden");
  } finally {
    els.authSubmit.disabled = false;
  }
});

els.logoutBtn.addEventListener("click", async () => {
  await fetch("/api/auth/logout", { method: "POST", credentials: "include" });
  handleLogoutUI();
});

els.navChat.addEventListener("click", () => switchTab("chat"));
els.navDocs.addEventListener("click", () => switchTab("docs"));

els.mobileMenuBtn.addEventListener("click", () => {
  els.chatSidebar.classList.toggle("open");
});

document.querySelectorAll(".prompt-chip").forEach((btn) => {
  btn.addEventListener("click", () => {
    els.chatSidebar.classList.remove("open");
    sendChatMessage(btn.dataset.prompt || "");
  });
});

els.chatForm.addEventListener("submit", (e) => {
  e.preventDefault();
  sendChatMessage(els.chatInput.value);
});

els.chatInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendChatMessage(els.chatInput.value);
  }
});

els.clearChatBtn.addEventListener("click", async () => {
  await apiFetch("/api/chat/history", { method: "DELETE" });
  state.messages = [];
  renderMessages();
});

els.uploadForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const file = els.docFileInput.files[0];
  if (!file) return;

  els.uploadSubmitBtn.disabled = true;
  els.uploadFeedback.className = "hidden";

  const formData = new FormData();
  formData.append("file", file);
  formData.append("vehicle_model", els.docModelInput.value.trim());

  try {
    const resp = await apiFetch("/api/documents/upload", {
      method: "POST",
      body: formData,
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.detail || "Upload failed");
    }
    els.uploadFeedback.textContent = `Uploaded "${data.document.filename}" (${data.document.vehicle_model}). Processing & indexing started...`;
    els.uploadFeedback.className = "alert-success";
    els.uploadForm.reset();
    await loadDocuments();
  } catch (err) {
    els.uploadFeedback.textContent = err.message;
    els.uploadFeedback.className = "alert-error";
  } finally {
    els.uploadSubmitBtn.disabled = false;
  }
});

els.refreshDocsBtn.addEventListener("click", loadDocuments);

els.openSettingsBtn.addEventListener("click", () => {
  els.settingProvider.value = state.aiProvider;
  els.settingApikey.value = state.aiApiKey;
  els.settingsModal.classList.remove("hidden");
});

els.saveSettingsBtn.addEventListener("click", () => {
  state.aiProvider = els.settingProvider.value;
  state.aiApiKey = els.settingApikey.value.trim();
  sessionStorage.setItem("ai_provider", state.aiProvider);
  sessionStorage.setItem("ai_api_key", state.aiApiKey);
  els.settingsModal.classList.add("hidden");
  loadHealth();
});

document.querySelectorAll("[data-close-modal]").forEach((el) => {
  el.addEventListener("click", () => {
    document.getElementById(el.dataset.closeModal).classList.add("hidden");
  });
});

// Bootstrap session
(async function init() {
  try {
    const resp = await apiFetch("/api/auth/me");
    if (resp.ok) {
      const data = await resp.json();
      showAppShell(data.user);
      return;
    }
  } catch {
    // stay on auth screen
  }
})();
