/** Reusable dashboard components. Untrusted values are written with textContent. */

export const OUTCOME_LABELS = {
  READY_FOR_HUMAN_REVIEW: "Ready for human review",
  SOURCE_VERIFICATION_REQUIRED: "Source verification required",
  BUSINESS_EXCEPTION: "Business exception",
  DUPLICATE_BLOCKED: "Duplicate blocked",
  DUPLICATE_CONFLICT: "Conflicting duplicate",
  IDEMPOTENT_REPLAY: "Idempotent replay",
  IDEMPOTENCY_CONFLICT: "Idempotency conflict",
  RETRYABLE_FAILURE: "Retryable failure",
  PROCESSING_FAILED: "Non-retryable failure",
};

export const STAGE_LABELS = {
  COMPLETED: "Completed",
  COMPLETED_WITH_EXCEPTION: "Completed with exception",
  FAILED: "Failed",
  BLOCKED: "Blocked",
  SKIPPED: "Skipped",
  REPLAYED: "Replayed",
};

const RULE_NAMES = {
  "RULE-001": "Contract reference",
  "RULE-002": "Vendor identity",
  "RULE-003": "Currency",
  "RULE-004": "Contractual amount",
  "RULE-005": "Required information completeness",
};

export function el(tag, options = {}, children = []) {
  const node = document.createElement(tag);
  if (options.className) {
    node.className = options.className;
  }
  if (options.text != null) {
    node.textContent = String(options.text);
  }
  if (options.attrs) {
    for (const [name, value] of Object.entries(options.attrs)) {
      if (value === false || value == null) {
        continue;
      }
      node.setAttribute(name, value === true ? "" : String(value));
    }
  }
  if (options.on) {
    for (const [event, handler] of Object.entries(options.on)) {
      node.addEventListener(event, handler);
    }
  }
  for (const child of children) {
    if (child == null) {
      continue;
    }
    node.append(child);
  }
  return node;
}

export function text(value, fallback = "Not recorded") {
  if (value == null || value === "") {
    return fallback;
  }
  return String(value);
}

export function exactDecimal(value) {
  if (typeof value !== "string" || value === "") {
    return "Not recorded";
  }
  return value;
}

export function outcomeKind(outcome) {
  if (outcome === "READY_FOR_HUMAN_REVIEW") {
    return "ok";
  }
  if (
    outcome === "SOURCE_VERIFICATION_REQUIRED" ||
    outcome === "BUSINESS_EXCEPTION"
  ) {
    return "review";
  }
  if (outcome === "DUPLICATE_BLOCKED" || outcome === "DUPLICATE_CONFLICT") {
    return "neutral";
  }
  if (
    outcome === "RETRYABLE_FAILURE" ||
    outcome === "PROCESSING_FAILED" ||
    outcome === "IDEMPOTENCY_CONFLICT"
  ) {
    return "fail";
  }
  if (outcome === "IDEMPOTENT_REPLAY") {
    return "accent";
  }
  return "neutral";
}

export function stageKind(status) {
  if (status === "COMPLETED") {
    return "ok";
  }
  if (status === "COMPLETED_WITH_EXCEPTION" || status === "BLOCKED") {
    return "review";
  }
  if (status === "FAILED") {
    return "fail";
  }
  return "neutral";
}

export function badge(label, kind = "neutral") {
  return el("span", {
    className: "badge",
    text: label,
    attrs: { "data-kind": kind },
  });
}

export function outcomeBadge(outcome) {
  return badge(OUTCOME_LABELS[outcome] || text(outcome), outcomeKind(outcome));
}

export function stageBadge(status) {
  return badge(STAGE_LABELS[status] || text(status), stageKind(status));
}

export function heading(title, lede) {
  return el("div", { className: "page-head" }, [
    el("div", {}, [
      el("h2", { text: title }),
      lede ? el("p", { className: "lede", text: lede }) : null,
    ]),
  ]);
}

export function loading(message = "Loading data from the local API.") {
  return el("div", {
    className: "loading",
    text: message,
    attrs: { role: "status", "data-testid": "loading" },
  });
}

export function empty(message) {
  return el("div", {
    className: "empty",
    text: message,
    attrs: { "data-testid": "empty" },
  });
}

export function errorState(message) {
  return el("div", {
    className: "error",
    text: message,
    attrs: { role: "alert", "data-testid": "error" },
  });
}

export function metricCard(label, value, hint) {
  return el("article", { className: "metric" }, [
    el("p", { className: "muted", text: label }),
    el("strong", { text: String(value), attrs: { "data-metric": label } }),
    hint ? el("p", { className: "hint", text: hint }) : null,
  ]);
}

export function definitionList(rows) {
  const list = el("dl", { className: "defs" });
  for (const [label, value] of rows) {
    list.append(el("dt", { text: label }));
    const dd = el("dd");
    if (value instanceof Node) {
      dd.append(value);
    } else {
      dd.textContent = text(value);
    }
    list.append(dd);
  }
  return list;
}

export function dataTable(headers, rows) {
  const table = el("table");
  const thead = el("thead");
  const headRow = el("tr");
  for (const header of headers) {
    headRow.append(el("th", { text: header, attrs: { scope: "col" } }));
  }
  thead.append(headRow);
  const tbody = el("tbody");
  for (const row of rows) {
    const tr = el("tr");
    for (const cell of row) {
      const td = el("td");
      if (cell instanceof Node) {
        td.append(cell);
      } else {
        td.textContent = text(cell, "—");
      }
      tr.append(td);
    }
    tbody.append(tr);
  }
  table.append(thead, tbody);
  return el("div", { className: "table-wrap" }, [table]);
}

export function barChart(title, counts) {
  const entries = Object.entries(counts || {});
  const max = Math.max(1, ...entries.map(([, value]) => Number(value) || 0));
  const chart = el("div", {
    className: "chart",
    attrs: { role: "img", "aria-label": title },
  });
  for (const [name, value] of entries) {
    const count = Number(value) || 0;
    const fill = el("div", { className: "bar-fill" });
    fill.style.width = `${(count / max) * 100}%`;
    chart.append(
      el("div", { className: "bar-row" }, [
        el("span", { text: OUTCOME_LABELS[name] || name }),
        el("div", { className: "bar-track" }, [fill]),
        el("span", { className: "mono", text: String(count) }),
      ]),
    );
  }
  return el("section", { className: "panel" }, [
    el("h3", { text: title }),
    entries.length ? chart : empty("No persisted counts are available."),
  ]);
}

export function pager({ page, onPrev, onNext }) {
  const total = page && typeof page.total === "number" ? page.total : 0;
  const offset = page && typeof page.offset === "number" ? page.offset : 0;
  const limit = page && typeof page.limit === "number" ? page.limit : 0;
  const shown = Math.min(offset + limit, total);
  return el("div", { className: "pager" }, [
    el("p", {
      className: "muted",
      text: `Showing ${total === 0 ? 0 : offset + 1}–${shown} of ${total} stored rows. One page is not the complete dataset.`,
      attrs: { "data-testid": "page-summary" },
    }),
    el("button", {
      className: "button button-quiet",
      text: "Previous page",
      attrs: { type: "button", disabled: offset <= 0 },
      on: { click: onPrev },
    }),
    el("button", {
      className: "button button-quiet",
      text: "Next page",
      attrs: {
        type: "button",
        disabled: page == null || page.next_offset == null,
        "data-testid": "next-page",
      },
      on: { click: onNext },
    }),
  ]);
}

export function ruleName(ruleId) {
  return RULE_NAMES[ruleId] || ruleId;
}

export function link(href, label) {
  return el("a", { text: label, attrs: { href } });
}

export function notify(message, tone = "info") {
  const node = document.getElementById("notice");
  if (!node) {
    return;
  }
  node.hidden = false;
  node.dataset.tone = tone;
  node.textContent = message;
}

export function clearNotice() {
  const node = document.getElementById("notice");
  if (!node) {
    return;
  }
  node.hidden = true;
  node.textContent = "";
}

export async function confirmAction(title, copy) {
  const dialog = document.getElementById("confirm-dialog");
  const titleNode = document.getElementById("confirm-title");
  const copyNode = document.getElementById("confirm-copy");
  if (!(dialog instanceof HTMLDialogElement) || !titleNode || !copyNode) {
    return false;
  }
  titleNode.textContent = title;
  copyNode.textContent = copy;
  dialog.showModal();
  const result = await new Promise((resolve) => {
    dialog.addEventListener(
      "close",
      () => {
        resolve(dialog.returnValue === "confirm");
      },
      { once: true },
    );
  });
  return result;
}

export function formatBytes(size) {
  if (typeof size !== "number" || size < 0) {
    return "Unknown size";
  }
  if (size < 1024) {
    return `${size} bytes`;
  }
  return `${(size / 1024).toFixed(1)} KiB`;
}

export function provenanceLabel(record) {
  if (!record || record.record_status === "NOT_RECORDED") {
    return "NOT_RECORDED";
  }
  if (record.simulated === true) {
    return "SIMULATED";
  }
  if (record.simulated === false && record.successful_live_execution) {
    return "LIVE";
  }
  if (record.execution_mode === "live" && record.simulated === false) {
    return "LIVE";
  }
  return text(record.execution_mode);
}
