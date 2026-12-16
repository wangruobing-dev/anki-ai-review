(() => {
  "use strict";
  function initializePanel() {
  const panel = document.getElementById("ai-review-panel");
  if (!panel) return;

  const answer = panel.querySelector("[data-ai-answer]");
  const learning = panel.querySelector("[data-ai-learning]");
  const generated = panel.querySelector("[data-ai-question]");
  const ragStatus = panel.querySelector("[data-ai-rag]");
  const questionMode = panel.querySelector("[data-ai-question-mode]");
  const explanationMode = panel.querySelector("[data-ai-explanation-mode]");
  const learningActions = panel.querySelector("[data-ai-learning-actions]");
  const status = panel.querySelector("[data-ai-status]");
  const resultBox = panel.querySelector("[data-ai-result]");
  const retry = panel.querySelector('[data-ai-action="retry"]');
  const content = panel.querySelector("[data-ai-content]");
  const toggle = panel.querySelector('[data-ai-action="toggle"]');
  const enabledSwitch = panel.querySelector('[data-ai-action="enabled"]');
  let cardId = null;
  let sessionId = null;
  let lastAnswer = "";
  let strings = window.AIReviewLocale || {};
  let isEnabled = true;
  let enterFlip = false, autoRate = false, ratingPending = false;
  let shortcut = "Ctrl+Enter";
  let displayedResult = null;
  let displayOptions = null;
  let ratingButtonCount = null;
  let graded = false;
  let awaitingFollowUp = false;
  let busy = false;
  let canFollow = true;
  let hasHint = false;
  let explanation = "";
  let layout = {mode: "bottom", x: 24, y: 80, width: 420, height: 520, opacity: 0.95, ...(window.AIReviewLayout || {})};
  const header = panel.querySelector(".ai-review__header");
  let resizeHandle = panel.querySelector(".ai-review__resize");
  if (!resizeHandle && typeof document.createElement === "function") {
    resizeHandle = document.createElement("div");
    resizeHandle.className = "ai-review__resize";
    panel.append(resizeHandle);
  }

  function clamp(value, low, high) { return Math.min(high, Math.max(low, value)); }
  function viewport() {
    return {
      w: Number.isFinite(window.innerWidth) ? window.innerWidth : 1280,
      h: Number.isFinite(window.innerHeight) ? window.innerHeight : 800,
    };
  }
  function syncFloatingHeight() {
    if (layout.mode !== "floating" || !panel.style) return;
    panel.style.height = content.hidden ? "auto" : layout.height + "px";
  }
  function applyLayout(next) {
    if (next && typeof next === "object") layout = {...layout, ...next};
    const floating = layout.mode === "floating";
    panel.setAttribute("data-ai-mode", floating ? "floating" : "bottom");
    if (!panel.style) return;
    if (!floating) {
      panel.style.left = panel.style.top = panel.style.width = panel.style.height = panel.style.opacity = "";
      return;
    }
    const vp = viewport();
    layout.x = clamp(Math.round(layout.x), 0, Math.max(0, vp.w - 120));
    layout.y = clamp(Math.round(layout.y), 0, Math.max(0, vp.h - 60));
    layout.width = clamp(Math.round(layout.width), 240, Math.max(240, vp.w));
    layout.height = clamp(Math.round(layout.height), 160, Math.max(160, vp.h));
    layout.opacity = clamp(Number(layout.opacity) || 0.95, 0.2, 1);
    panel.style.left = layout.x + "px";
    panel.style.top = layout.y + "px";
    panel.style.width = layout.width + "px";
    panel.style.opacity = String(layout.opacity);
    syncFloatingHeight();
  }
  function persistLayout() {
    pycmd("ai-review:layout:" + JSON.stringify({
      x: layout.x, y: layout.y, width: layout.width, height: layout.height, opacity: layout.opacity,
    }));
  }
  function dragStart(event, kind) {
    if (!event.isTrusted || layout.mode !== "floating") return;
    if (kind === "move" && event.target && event.target.closest && event.target.closest("button, input, select, label, a")) return;
    const startX = event.clientX, startY = event.clientY;
    const base = {...layout};
    const move = (ev) => {
      const dx = ev.clientX - startX, dy = ev.clientY - startY;
      if (kind === "move") { layout.x = base.x + dx; layout.y = base.y + dy; }
      else { layout.width = base.width + dx; layout.height = base.height + dy; }
      applyLayout(null);
    };
    const up = () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", up);
      persistLayout();
    };
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", up);
    event.preventDefault();
  }
  if (header && header.addEventListener) header.addEventListener("pointerdown", (event) => dragStart(event, "move"));
  if (resizeHandle && resizeHandle.addEventListener) resizeHandle.addEventListener("pointerdown", (event) => dragStart(event, "resize"));

  function button(action) { return panel.querySelector(`[data-ai-action="${action}"]`); }
  function visible(node, show) { if (node) node.hidden = !show; }
  function setDisabled(action, off) { const node = button(action); if (node) node.disabled = off; }
  function fillModes(node, modes, chosen) {
    if (!node) return;
    const selected = modes.includes(chosen) ? chosen : node.value || modes[0];
    node.replaceChildren();
    for (const mode of modes) {
      const option = document.createElement("option");
      option.value = mode;
      option.textContent = t("mode_" + mode);
      node.append(option);
    }
    node.value = selected;
  }

  // Model text only becomes text nodes. A compact Markdown subset uses fixed tags.
  function safeMarkdown(parent, raw) {
    let code = null, list = null, table = null;
    const lines = String(raw || "").split(/\r?\n/);
    const cells = line => line.trim().replace(/^\||\|$/g, "").split("|").map(x => x.trim());
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      if (/^\s*```/.test(line)) {
        if (code) code = null;
        else {
          list = table = null;
          const pre = document.createElement("pre");
          code = document.createElement("code");
          pre.append(code); parent.append(pre);
        }
      } else if (code) code.textContent += line + "\n";
      else if (line.includes("|") && (table || /^\s*\|?\s*:?-{3,}/.test(lines[i + 1] || ""))) {
        list = null;
        const header = !table;
        if (header) { table = document.createElement("table"); parent.append(table); i++; }
        const row = document.createElement("tr");
        for (const value of cells(line)) {
          const cell = document.createElement(header ? "th" : "td"); cell.textContent = value; row.append(cell);
        }
        table.append(row);
      } else {
        table = null;
        const item = /^\s*(?:[-*]|(\d+)[.)])\s+(.+)$/.exec(line);
        if (item) {
          const type = item[1] ? "ol" : "ul";
          if (!list || list.type !== type) {
            const node = document.createElement(type); parent.append(node); list = {type, node};
          }
          const child = document.createElement("li"); child.textContent = item[2]; list.node.append(child);
        } else {
          list = null;
          if (!line.trim()) continue;
          const heading = /^(#{1,6})\s+(.+)$/.exec(line);
          const p = document.createElement(heading ? "h" + Math.min(6, heading[1].length + 2) : "p");
          p.textContent = heading ? heading[2] : line;
          parent.append(p);
        }
      }
    }
  }

  function t(key, fallback) { return strings[key] || fallback || key; }
  function format(template, values) {
    return template.replace(/\{(\w+)\}/g, (_, key) => String(values[key] ?? ""));
  }
  function setText(selector, key, fallback) {
    const node = panel.querySelector(selector);
    if (node) node.textContent = t(key, fallback);
  }
  function clearResult() {
    resultBox.replaceChildren();
    resultBox.hidden = true;
    retry.hidden = true;
    displayedResult = null;
    displayOptions = null;
  }
  function appendPoints(parent, title, points) {
    if (!Array.isArray(points) || points.length === 0) return;
    const heading = document.createElement("strong");
    heading.textContent = title;
    const list = document.createElement("ul");
    for (const point of points) {
      if (typeof point !== "string") continue;
      const item = document.createElement("li");
      item.textContent = point;
      list.append(item);
    }
    if (list.childElementCount) parent.append(heading, list);
  }
  function appendRequestDetails(parent, value) {
    for (const [key, text] of [
      ["reasoning_fallback", t("reasoning_fallback_notice")],
      ["conflict", t("rag_conflict") + " " + value.conflict],
    ]) {
      if (value[key] === undefined || value[key] === false) continue;
      const p = document.createElement("p"); p.textContent = text; parent.append(p);
    }
    if (!Array.isArray(value.sources) || !value.sources.length) return;
    const details = document.createElement("details"), title = document.createElement("summary");
    title.textContent = t("learning_sources", "Reference sources"); details.append(title);
    for (const source of value.sources) {
      const p = document.createElement("p");
      p.textContent = [`[${source.number}] ${source.title}`, source.section, source.page ? t("rag_page") + source.page : ""].filter(Boolean).join(" · ");
      const quote = document.createElement("blockquote"); quote.textContent = source.text;
      details.append(p, quote);
    }
    parent.append(details);
  }
  function renderResult(value, payload) {
    resultBox.replaceChildren();
    resultBox.hidden = true;
    if (!value || !Number.isInteger(value.rating) || value.rating < 1 || value.rating > 4) return;
    const rating = document.createElement("div");
    rating.className = "ai-review__rating";
    const label = t(`rating_${value.rating}`, String(value.rating));
    const verdict = t(`correctness_${value.correctness}`, value.correctness || "");
    rating.textContent = `${label} · ${value.rating}/4  |  ${verdict}`;
    resultBox.append(rating);
    if (payload.show_explanation && typeof value.explanation === "string" && value.explanation) {
      const explanation = document.createElement("p");
      explanation.textContent = value.explanation;
      resultBox.append(explanation);
    }
    if (payload.show_missing) {
      appendPoints(resultBox, t("missing", "Missing"), value.missing_points);
      appendPoints(resultBox, t("incorrect", "Incorrect points"), value.incorrect_points);
    }
    appendRequestDetails(resultBox, value);
    if (Number.isInteger(ratingButtonCount) && ratingButtonCount < 4) {
      const hint = document.createElement("p");
      hint.className = "ai-review__rating-hint";
      hint.textContent = format(t("rating_buttons_limited", "Anki currently shows {count} rating buttons; some suggestions may be unavailable."), { count: ratingButtonCount });
      resultBox.append(hint);
    }
    resultBox.hidden = false;
  }
  function paint(payload) {
    if (!payload || typeof payload !== "object") return;
    if (payload.locale && typeof payload.locale === "object") strings = payload.locale;
    if (typeof payload.enabled === "boolean") {
      isEnabled = payload.enabled;
      enabledSwitch.checked = isEnabled;
      panel.hidden = false;
      if (!isEnabled) content.hidden = true;
      syncFloatingHeight();
    }
    enterFlip = payload.enter_flip ?? enterFlip;
    autoRate = payload.auto_rate ?? autoRate;
    if (typeof payload.shortcut === "string") shortcut = payload.shortcut;
    if (payload.panel_mode !== undefined || payload.panel_layout !== undefined) {
      applyLayout({mode: payload.panel_mode ?? layout.mode, ...(payload.panel_layout || {})});
    }
    setText('[data-ai-label="title"]', "title", "AI Review");
    setText('[data-ai-label="enabled"]', "enabled", "Enabled");
    setText('[data-ai-action="submit"]', "submit", "Review answer");
    setText('[data-ai-action="clear"]', "clear", "Clear");
    setText('[data-ai-action="retry"]', "retry", "Try again");
    setText('[data-ai-action="questioning"]', "learning_questioning", "AI question");
    setText('[data-ai-action="follow_up"]', "learning_follow_up", "Follow-up");
    setText('[data-ai-action="explanation"]', "learning_explanation", "Explain");
    setText('[data-ai-action="original"]', "learning_original", "Original question");
    for (const action of ["cancel", "hint", "copy", "ask"]) {
      setText(`[data-ai-action="${action}"]`, "learning_" + action);
    }
    for (const label of ["question_mode", "explanation_mode"]) setText(`[data-ai-label="${label}"]`, label);
    if (Object.hasOwn(payload, "rating_button_count")) {
      ratingButtonCount = Number.isInteger(payload.rating_button_count) ? payload.rating_button_count : null;
    }
    const newSession = payload.card_id !== undefined && payload.session_id !== undefined &&
      (payload.card_id !== cardId || payload.session_id !== sessionId);
    if (newSession) {
      recording = null;
      ratingPending = false;
      content.hidden = !isEnabled || payload.expanded === false;
      toggle.setAttribute("aria-expanded", String(!content.hidden));
      syncFloatingHeight();
      cardId = payload.card_id;
      sessionId = payload.session_id;
      answer.value = "";
      lastAnswer = "";
      clearResult();
      learning.replaceChildren();
      learning.hidden = true;
      visible(generated, false);
      if (ragStatus) ragStatus.textContent = "";
      graded = false;
      awaitingFollowUp = false;
      busy = false;
      explanation = "";
      fillModes(questionMode, ["auto", "rewrite", "reverse", "scenario", "understanding"], payload.learning_question_mode);
      fillModes(explanationMode, ["brief", "deep", "example", "pitfalls", "comparison", "memory"], payload.learning_explanation_mode);
    }
    if (Object.hasOwn(payload, "learning_busy")) busy = payload.learning_busy;
    if (Object.hasOwn(payload, "learning_graded")) graded = payload.learning_graded;
    if (Object.hasOwn(payload, "learning_awaiting")) awaitingFollowUp = payload.learning_awaiting;
    if (Object.hasOwn(payload, "learning_has_hint")) hasHint = payload.learning_has_hint;
    if (Object.hasOwn(payload, "learning_follow_up_max")) {
      canFollow = payload.learning_follow_up_enabled && payload.learning_follow_ups < payload.learning_follow_up_max;
    }
    if (ragStatus && payload.rag_status) ragStatus.textContent = t("rag_" + payload.rag_status);
    if (payload.status === "learning_loading") status.textContent = t("learning_loading", "Generating…");
    else if (payload.status === "learning_complete") {
      const value = payload.result || {};
      if (ragStatus && value.rag_status) ragStatus.textContent = t("rag_" + value.rag_status);
      if (ragStatus && value.conflict_detected) ragStatus.textContent += " " + t("rag_conflict");
      learning.replaceChildren();
      explanation = value.explanation || "";
      if (value.question && payload.feature === "questioning" && generated) {
        generated.textContent = value.question; generated.hidden = false;
      } else if (value.question) {
        const p = document.createElement("p"); p.textContent = value.question; learning.append(p);
      } else safeMarkdown(learning, explanation);
      appendRequestDetails(learning, value);
      learning.hidden = !learning.childElementCount;
      status.textContent = payload.feature === "follow_up" ? t(value.extended ? "learning_extended" : "learning_follow_up_note") : "";
      if (["questioning", "follow_up"].includes(payload.feature)) { answer.value = ""; lastAnswer = ""; }
    } else if (payload.status === "learning_hint") {
      const hint = document.createElement("p"); hint.textContent = payload.hint; learning.append(hint);
      learning.hidden = false;
      status.textContent = t("learning_hint_recorded");
    } else if (payload.status === "learning_original") {
      visible(generated, false); learning.replaceChildren(); learning.hidden = true;
      explanation = ""; answer.value = ""; lastAnswer = "";
      status.textContent = t("status_ready");
    } else if (payload.status === "learning_cancelled") {
      status.textContent = t("learning_cancelled");
      if (ragStatus) ragStatus.textContent = "";
    }
    else if (payload.status === "ready" && payload.retelling) {
      status.textContent = t("status_retelling") +
        (payload.image_count ? " " + format(t("status_images"), { count: payload.image_count }) : "");
    }
    else if (payload.status === "ready" && payload.image_count) {
      status.textContent = format(t("status_images"), { count: payload.image_count });
    }
    else if (payload.status === "ready") status.textContent = t("status_ready", "Enter an answer and request a review.");
    else if (payload.status === "unsupported") status.textContent = payload.error
      ? t(`error_${payload.error}`, t("status_unsupported", "This card is not supported."))
      : t("status_unsupported", "This card is not supported.");
    else if (payload.status === "loading") {
      status.textContent = t("status_loading", "Reviewing…");
      clearResult();
    } else if (payload.status === "complete" && answer.value.trim() !== lastAnswer) {
      clearResult();
      status.textContent = t("status_ready");
    } else if (payload.status === "complete") {
      graded = true;
      const value = payload.result;
      if (ragStatus && value.rag_status) ragStatus.textContent = t("rag_" + value.rag_status);
      status.textContent = "";
      displayedResult = value;
      displayOptions = payload;
      renderResult(value, payload);
      retry.hidden = false;
    } else if (payload.status === "error") {
      status.textContent = t(`error_${payload.error}`, t("error", "Request failed."));
      if (payload.error === "question_not_equivalent") visible(generated, false);
      if (payload.feature && ragStatus && !payload.rag_status) ragStatus.textContent = "";
      if (!payload.feature) retry.hidden = false;
    }
    if (payload.status === "rating_buttons" && displayedResult) {
      renderResult(displayedResult, displayOptions);
    }
    visible(button("cancel"), busy);
    visible(button("hint"), hasHint);
    visible(button("copy"), Boolean(explanation));
    visible(button("ask"), Boolean(explanation));
    visible(learningActions, hasHint || Boolean(explanation));
    for (const action of ["questioning", "explanation", "submit", "retry", "ask"]) setDisabled(action, busy);
    setDisabled("follow_up", busy || !graded || !canFollow || awaitingFollowUp);
  }
  function sendLearning(feature, response = "", mode = "") {
    if (!isEnabled || !Number.isInteger(cardId) || typeof sessionId !== "string") return;
    pycmd("ai-review:learn:" + JSON.stringify({card_id: cardId, session_id: sessionId, feature, response, mode}));
  }
  let recording = null;
  function cancelVoice(restore) {
    if (!recording) return;
    if (restore) answer.value = recording.previous;
    recording = null;
    pycmd("ai-review:voice-cancel");
  }
  function voice(token, id, kind, value, autoSubmit) {
    if (token !== sessionId || !isEnabled || busy) return;
    if (kind === "start") {
      recording = {id, previous: answer.value};
      ratingPending = false;
      content.hidden = false;
      toggle.setAttribute("aria-expanded", "true");
      syncFloatingHeight();
      return;
    }
    if (recording?.id !== id) return;
    if (kind === "partial") {
      answer.value = value;
      answer.scrollTop = answer.scrollHeight;
      return;
    }
    const previous = recording.previous;
    recording = null;
    if (kind !== "final" || !value.trim()) {
      answer.value = previous;
      if (kind !== "cancel") status.textContent = t("voice_" + kind);
      return;
    }
    answer.value = value.trim();
    clearResult();
    status.textContent = "";
    if (autoSubmit) submit(null, enterFlip);
    else answer.focus();
  }
  answer.addEventListener("input", () => {
    cancelVoice(false);
    if (ratingPending) {
      ratingPending = false;
      pycmd("ai-review:stop-rating");
    }
    if (displayedResult && !awaitingFollowUp && answer.value.trim() !== lastAnswer) {
      clearResult();
      status.textContent = t("status_ready");
    }
  });
  function submit(event, flip = false) {
    if (event && !event.isTrusted) return;
    if (recording) return;
    if (!isEnabled || busy || !Number.isInteger(cardId) || typeof sessionId !== "string") return;
    const value = answer.value.trim();
    if (!value) { answer.focus(); return; }
    if (awaitingFollowUp) {
      sendLearning("follow_up_feedback", value);
      return;
    }
    lastAnswer = value;
    status.textContent = t("status_loading", "Reviewing…");
    clearResult();
    ratingPending = autoRate;
    if (autoRate || flip) {
      answer.blur();
      if (document.activeElement && panel.contains(document.activeElement)) document.activeElement.blur();
    }
    pycmd((flip ? "ai-review:enter:" : "ai-review:submit:") + JSON.stringify({ card_id: cardId, session_id: sessionId, answer: value }));
  }

  panel.addEventListener("click", (event) => {
    if (!event.isTrusted) return;
    const action = event.target.closest("[data-ai-action]")?.dataset.aiAction;
    if (action && action !== "submit") cancelVoice(true);
    if (action === "submit") submit(event);
    else if (["questioning", "follow_up", "explanation"].includes(action)) {
      if (!isEnabled || !Number.isInteger(cardId) || typeof sessionId !== "string") return;
      if (busy) return;
      if (action === "follow_up" && (!graded || !canFollow || awaitingFollowUp)) {
        status.textContent = t("learning_follow_up_unavailable", "Grade an answer first; at most two follow-ups are available.");
        return;
      }
      if (action === "explanation" && !graded && !window.confirm(t("learning_spoiler", "This explanation may reveal the answer. Continue?"))) return;
      sendLearning(action, "", action === "questioning" ? questionMode?.value : explanationMode?.value);
    } else if (action === "original") {
      sendLearning("original");
    } else if (action === "cancel" || action === "hint") {
      sendLearning(action);
    } else if (action === "copy" && explanation) {
      const copy = document.createElement("textarea");
      copy.value = explanation; panel.append(copy); copy.select();
      const copied = document.execCommand("copy"); copy.remove();
      status.textContent = t(copied ? "learning_copied" : "learning_copy_failed");
    } else if (action === "ask" && explanation && !busy) {
      if (!answer.value.trim()) { status.textContent = t("learning_type_question"); answer.focus(); return; }
      sendLearning("explanation", answer.value, explanationMode?.value);
    }
    else if (action === "clear") {
      answer.value = "";
      lastAnswer = "";
      clearResult();
      status.textContent = t("status_ready", "Enter an answer and request a review.");
      pycmd("ai-review:clear");
      answer.focus();
    } else if (action === "retry") {
      submit(event);
    } else if (action === "toggle") {
      if (!isEnabled) return;
      const expanded = content.hidden;
      content.hidden = !expanded;
      toggle.setAttribute("aria-expanded", String(expanded));
      syncFloatingHeight();
    }
  });
  enabledSwitch.addEventListener("change", (event) => {
    if (!event.isTrusted) return;
    pycmd("ai-review:toggle:" + (enabledSwitch.checked ? "1" : "0"));
  });
  document.addEventListener("keydown", (event) => {
    if (!panel.contains(event.target)) return;
    // Keep Anki's global flip/rating shortcuts from consuming text input.
    event.stopImmediatePropagation();
    if (event.isComposing || event.keyCode === 229) return;
    if ((enterFlip || autoRate) && event.target === answer && matchesShortcut("Enter", event)) {
      event.preventDefault();
      if (!event.repeat) submit(event, enterFlip);
    } else if (matchesShortcut(shortcut, event)) {
      event.preventDefault();
      submit(event);
    }
  }, true);

  function matchesShortcut(value, event) {
    const parts = String(value || "Ctrl+Enter").split("+").map(part => part.trim().toLowerCase()).filter(Boolean);
    if (!parts.length) return false;
    const key = parts[parts.length - 1];
    const modifiers = new Set(parts.slice(0, -1));
    const keyMatch = key === "enter" ? event.key === "Enter" : event.key.toLowerCase() === key;
    return keyMatch && event.ctrlKey === modifiers.has("ctrl") &&
      event.metaKey === (modifiers.has("meta") || modifiers.has("cmd")) &&
      event.altKey === modifiers.has("alt") && event.shiftKey === modifiers.has("shift");
  }

  window.AIReview = Object.freeze({ receive: paint, voice });
  content.hidden = !(window.AIReviewInitialExpanded ?? true);
  applyLayout(null);
  enabledSwitch.checked = true;
  setText('[data-ai-label="title"]', "title", "AI Review");
  setText('[data-ai-action="submit"]', "submit", "Review answer");
  setText('[data-ai-action="clear"]', "clear", "Clear");
  setText('[data-ai-label="enabled"]', "enabled", "Enabled");
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initializePanel, { once: true });
  } else {
    initializePanel();
  }
})();
