(() => {
  "use strict";
  function initializePanel() {
  const panel = document.getElementById("ai-review-panel");
  if (!panel) return;

  const answer = panel.querySelector("[data-ai-answer]");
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
  let shortcut = "Ctrl+Enter";
  let displayedResult = null;
  let displayOptions = null;
  let ratingButtonCount = null;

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
  function renderResult(value, payload) {
    resultBox.replaceChildren();
    resultBox.hidden = true;
    if (!value || !Number.isInteger(value.rating) || value.rating < 1 || value.rating > 4) return;
    const rating = document.createElement("div");
    rating.className = "ai-review__rating";
    rating.textContent = `${t(`rating_${value.rating}`, String(value.rating))} · ${value.rating}/4`;
    resultBox.append(rating);
    const correctness = document.createElement("p");
    correctness.textContent = t(`correctness_${value.correctness}`, value.correctness || "");
    resultBox.append(correctness);
    if (payload.show_explanation && typeof value.explanation === "string" && value.explanation) {
      const explanation = document.createElement("p");
      explanation.textContent = value.explanation;
      resultBox.append(explanation);
    }
    if (payload.show_missing) {
      appendPoints(resultBox, t("missing", "Missing"), value.missing_points);
      appendPoints(resultBox, t("incorrect", "Incorrect points"), value.incorrect_points);
    }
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
    }
    if (typeof payload.shortcut === "string") shortcut = payload.shortcut;
    setText('[data-ai-label="title"]', "title", "AI Review");
    setText('[data-ai-label="enabled"]', "enabled", "Enabled");
    setText('[data-ai-action="submit"]', "submit", "Review answer");
    setText('[data-ai-action="clear"]', "clear", "Clear");
    setText('[data-ai-action="retry"]', "retry", "Try again");
    if (Object.hasOwn(payload, "rating_button_count")) {
      ratingButtonCount = Number.isInteger(payload.rating_button_count) ? payload.rating_button_count : null;
    }
    const newSession = payload.card_id !== undefined && payload.session_id !== undefined &&
      (payload.card_id !== cardId || payload.session_id !== sessionId);
    if (newSession) {
      content.hidden = !isEnabled || payload.expanded === false;
      toggle.setAttribute("aria-expanded", String(!content.hidden));
      cardId = payload.card_id;
      sessionId = payload.session_id;
      answer.value = "";
      lastAnswer = "";
      clearResult();
    }
    if (payload.status === "ready") status.textContent = t("status_ready", "Enter an answer and request a review.");
    else if (payload.status === "unsupported") status.textContent = payload.error
      ? t(`error_${payload.error}`, t("status_unsupported", "This card is not supported."))
      : t("status_unsupported", "This card is not supported.");
    else if (payload.status === "loading") {
      status.textContent = t("status_loading", "Reviewing…");
      clearResult();
    } else if (payload.status === "complete") {
      const value = payload.result;
      status.textContent = format(t("status_complete", "Suggested rating: {rating} / 4"), { rating: value.rating });
      displayedResult = value;
      displayOptions = payload;
      renderResult(value, payload);
      retry.hidden = false;
    } else if (payload.status === "error") {
      status.textContent = t(`error_${payload.error}`, t("error", "Request failed."));
      retry.hidden = false;
    }
    if (payload.status === "rating_buttons" && displayedResult) {
      renderResult(displayedResult, displayOptions);
    }
  }
  function submit(event) {
    if (event && !event.isTrusted) return;
    if (!isEnabled || !Number.isInteger(cardId) || typeof sessionId !== "string") return;
    const value = answer.value.trim();
    if (!value) { answer.focus(); return; }
    lastAnswer = value;
    status.textContent = t("status_loading", "Reviewing…");
    clearResult();
    pycmd("ai-review:submit:" + JSON.stringify({ card_id: cardId, session_id: sessionId, answer: value }));
  }

  panel.addEventListener("click", (event) => {
    if (!event.isTrusted) return;
    const action = event.target.closest("[data-ai-action]")?.dataset.aiAction;
    if (action === "submit") submit(event);
    else if (action === "clear") {
      answer.value = "";
      lastAnswer = "";
      clearResult();
      status.textContent = t("status_ready", "Enter an answer and request a review.");
      pycmd("ai-review:clear");
      answer.focus();
    } else if (action === "retry") {
      answer.value = lastAnswer;
      submit(event);
    } else if (action === "toggle") {
      if (!isEnabled) return;
      const expanded = content.hidden;
      content.hidden = !expanded;
      toggle.setAttribute("aria-expanded", String(expanded));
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
    if (matchesShortcut(shortcut, event)) {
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

  window.AIReview = Object.freeze({ receive: paint });
  content.hidden = !(window.AIReviewInitialExpanded ?? true);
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
