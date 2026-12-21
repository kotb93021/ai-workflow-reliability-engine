import { ApiFailure, submitWorkflow } from "../api.js";
import {
  definitionList,
  el,
  errorState,
  formatBytes,
  heading,
  link,
  loading,
  notify,
  outcomeBadge,
  text,
} from "../components.js";

const KEY_PATTERN = /^[A-Za-z0-9._:\-]{1,128}$/;
const ACCEPTED = [".txt", ".pdf"];
const CONVENIENCE_LIMIT = 1024 * 1024;
const STORAGE_KEY = "awre.dashboard.lastIdempotencyKey";

const session = {
  contract: null,
  invoice: null,
  key: "",
  inFlight: false,
  lastResult: null,
  lastError: null,
  filesLostOnReload: false,
};

function newKey() {
  const id =
    globalThis.crypto && crypto.randomUUID
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `dash-${id}`;
}

function rememberKey(key) {
  try {
    sessionStorage.setItem(STORAGE_KEY, key);
  } catch {
    // Session storage is optional. Document bytes are never stored.
  }
}

function readRememberedKey() {
  try {
    return sessionStorage.getItem(STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

function acceptedName(file) {
  const name = (file && file.name ? file.name : "").toLowerCase();
  return ACCEPTED.some((suffix) => name.endsWith(suffix));
}

function validateFiles() {
  const problems = [];
  if (!session.contract) {
    problems.push("Select a contract file.");
  }
  if (!session.invoice) {
    problems.push("Select an invoice file.");
  }
  for (const [role, file] of [
    ["Contract", session.contract],
    ["Invoice", session.invoice],
  ]) {
    if (!file) {
      continue;
    }
    if (!acceptedName(file)) {
      problems.push(`${role} must be a TXT or text-based PDF file.`);
    }
    if (file.size <= 0) {
      problems.push(`${role} is empty.`);
    }
    if (file.size > CONVENIENCE_LIMIT) {
      problems.push(
        `${role} is larger than the 1 MiB convenience limit. The server remains authoritative.`,
      );
    }
  }
  if (!KEY_PATTERN.test(session.key)) {
    problems.push(
      "The idempotency key must be 1 to 128 characters from A-Z a-z 0-9 . _ : -.",
    );
  }
  return problems;
}

function filePreview(role, file) {
  if (!file) {
    return el("p", { className: "muted", text: `${role}: no file selected.` });
  }
  return el("p", {
    text: `${role}: ${file.name} (${formatBytes(file.size)})`,
    attrs: { "data-testid": `${role.toLowerCase()}-preview` },
  });
}

function assignFile(role, file) {
  session[role] = file || null;
  session.lastResult = null;
  session.lastError = null;
}

function bindDrop(zone, input, role) {
  zone.addEventListener("dragover", (event) => {
    event.preventDefault();
    zone.dataset.active = "true";
  });
  zone.addEventListener("dragleave", () => {
    zone.dataset.active = "false";
  });
  zone.addEventListener("drop", (event) => {
    event.preventDefault();
    zone.dataset.active = "false";
    const file = event.dataTransfer && event.dataTransfer.files[0];
    if (file) {
      assignFile(role, file);
      input.files = event.dataTransfer.files;
      render(zone.closest("[data-view]"));
    }
  });
}

function resultPanel(payload) {
  const data = payload.data;
  const replay = data.outcome === "IDEMPOTENT_REPLAY";
  const storedId = replay
    ? data.original_workflow_execution_id
    : data.workflow_execution_id;
  return el("section", { className: "panel", attrs: { "data-testid": "submission-result" } }, [
    el("h3", { text: "Submission result" }),
    el("p", {
      text: "HTTP 200 means the workflow reached a stored, explainable conclusion. It is not business success and not a payment approval.",
    }),
    outcomeBadge(data.outcome),
    definitionList([
      ["Workflow outcome", data.outcome],
      ["Idempotency outcome", data.idempotency_outcome],
      ["Execution ID", data.workflow_execution_id],
      ["Original stored execution", data.original_workflow_execution_id],
      ["Current server mode", data.provider_mode],
      ["Current server simulated", data.simulated ? "yes" : "no"],
      ["Financial approval", "false"],
      ["Payment action", "false"],
    ]),
    storedId
      ? el("p", {}, [
          link(
            `#/workflows/${encodeURIComponent(storedId)}`,
            replay
              ? "Open the original stored workflow execution"
              : "Open this stored workflow execution",
          ),
        ])
      : null,
    data.review
      ? el("p", {}, [
          link(
            `#/reviews/${encodeURIComponent(data.review.review_item_id)}`,
            "Open the related review case",
          ),
        ])
      : null,
  ]);
}

function errorPanel(error) {
  const retryable = error.retryable || error.status === 503 || error.code === "TRANSPORT_FAILURE";
  return el("section", { className: "panel", attrs: { "data-testid": "submission-error" } }, [
    el("h3", { text: "Submission was not completed" }),
    errorState(error.message),
    definitionList([
      ["Error code", error.code],
      ["HTTP status", error.status || "no response"],
      ["Retryable", retryable ? "yes" : "no"],
    ]),
    retryable
      ? el("p", {
          text: "The original key and selected files are still held in this page. Use Retry with the same key. A new key is not generated automatically.",
        })
      : null,
  ]);
}

async function runSubmit(root, { reuseKey }) {
  const problems = validateFiles();
  if (problems.length) {
    notify(problems.join(" "), "error");
    return;
  }
  if (session.inFlight) {
    return;
  }
  if (!reuseKey && !session.key) {
    session.key = newKey();
  }
  session.inFlight = true;
  rememberKey(session.key);
  render(root);
  try {
    const payload = await submitWorkflow({
      contract: session.contract,
      invoice: session.invoice,
      idempotencyKey: session.key,
    });
    session.lastResult = payload;
    session.lastError = null;
    notify(
      `Workflow outcome: ${payload.data.outcome}. HTTP 200 is not business success.`,
      "review",
    );
  } catch (error) {
    session.lastResult = null;
    session.lastError =
      error instanceof ApiFailure
        ? error
        : new ApiFailure("The submission failed.", { code: "REQUEST_FAILED" });
    notify(session.lastError.message, "error");
  } finally {
    session.inFlight = false;
    render(root);
  }
}

export function renderSubmission(root) {
  if (!session.key) {
    const remembered = readRememberedKey();
    session.key = remembered || newKey();
    if (remembered && !session.contract && !session.invoice) {
      session.filesLostOnReload = true;
    }
  }
  render(root);
}

function render(root) {
  if (!root) {
    return;
  }
  const contractInput = el("input", {
    attrs: {
      type: "file",
      accept: ".txt,.pdf,text/plain,application/pdf",
      id: "contract-file",
      "data-testid": "contract-file",
    },
    on: {
      change: (event) => {
        assignFile("contract", event.target.files[0] || null);
        session.filesLostOnReload = false;
        render(root);
      },
    },
  });
  const invoiceInput = el("input", {
    attrs: {
      type: "file",
      accept: ".txt,.pdf,text/plain,application/pdf",
      id: "invoice-file",
      "data-testid": "invoice-file",
    },
    on: {
      change: (event) => {
        assignFile("invoice", event.target.files[0] || null);
        session.filesLostOnReload = false;
        render(root);
      },
    },
  });
  const contractZone = el("div", {
    className: "dropzone",
    attrs: { tabindex: "0" },
  }, [
    el("label", { text: "Contract document", attrs: { for: "contract-file" } }),
    contractInput,
    filePreview("Contract", session.contract),
  ]);
  const invoiceZone = el("div", {
    className: "dropzone",
    attrs: { tabindex: "0" },
  }, [
    el("label", { text: "Invoice document", attrs: { for: "invoice-file" } }),
    invoiceInput,
    filePreview("Invoice", session.invoice),
  ]);
  bindDrop(contractZone, contractInput, "contract");
  bindDrop(invoiceZone, invoiceInput, "invoice");

  const keyField = el("input", {
    attrs: {
      type: "text",
      id: "idempotency-key",
      value: session.key,
      maxlength: "128",
      "data-testid": "idempotency-key",
      autocomplete: "off",
    },
    on: {
      input: (event) => {
        session.key = event.target.value;
      },
    },
  });

  const canRetry =
    session.lastError &&
    (session.lastError.retryable ||
      session.lastError.status === 503 ||
      session.lastError.code === "TRANSPORT_FAILURE") &&
    session.contract &&
    session.invoice;

  root.replaceChildren(
    ...[
    heading(
      "Document submission",
      "Select a contract and an invoice, then submit explicitly. Client checks are a convenience. The server remains authoritative.",
    ),
    el("section", { className: "panel", attrs: { "data-testid": "sample-documents" } }, [
      el("h3", { text: "Supported synthetic samples" }),
      el("p", {
        text: "Dashboard submissions call FastAPI directly. They do not pass through n8n. Choose files from the repository samples folder.",
      }),
      el("ul", { className: "sample-list" }, [
        el("li", {
          text: "Contract: samples/contracts/valid-contract-001.txt (CTR-1001, 1250.00).",
        }),
        el("li", {
          text: "Matching invoice: samples/invoices/matching-invoice-001.txt. Expected outcome READY_FOR_HUMAN_REVIEW.",
        }),
        el("li", {
          text: "Overbilling invoice: samples/invoices/amount-discrepancy-invoice-001.txt. Expected BUSINESS_EXCEPTION with discrepancy 150.00.",
        }),
        el("li", {
          text: "Misread invoice: samples/invoices/api-demo-misread-total-001.txt. Expected SOURCE_VERIFICATION_REQUIRED.",
        }),
      ]),
      el("p", {
        className: "hint",
        text: "These samples use labeled simulated extraction. A stored outcome is not financial approval. External webhook submissions use n8n, then FastAPI.",
      }),
    ]),
    el("section", { className: "panel", attrs: { "data-view": "submit" } }, [
      session.filesLostOnReload
        ? el("p", {
            className: "hint",
            text: "A previous idempotency key is still available, but a page reload does not keep the selected files. Select the original documents again before retrying.",
            attrs: { "data-testid": "reload-files-lost" },
          })
        : null,
      contractZone,
      invoiceZone,
      el("div", { className: "file-row" }, [
        el("label", { text: "Idempotency-Key", attrs: { for: "idempotency-key" } }),
        keyField,
        el("button", {
          className: "button button-quiet",
          text: "Generate a new key",
          attrs: { type: "button", "data-testid": "new-key" },
          on: {
            click: () => {
              session.key = newKey();
              session.lastResult = null;
              session.lastError = null;
              render(root);
            },
          },
        }),
      ]),
      el("p", {
        className: "hint",
        text: "The key is sent as the Idempotency-Key header. Document bytes are not stored in the browser.",
      }),
      el("div", { className: "actions" }, [
        el("button", {
          className: "button",
          text: session.inFlight ? "Submitting…" : "Submit documents",
          attrs: {
            type: "button",
            disabled: session.inFlight,
            "data-testid": "submit-documents",
          },
          on: { click: () => runSubmit(root, { reuseKey: true }) },
        }),
        canRetry
          ? el("button", {
              className: "button button-quiet",
              text: "Retry with the same key and documents",
              attrs: { type: "button", "data-testid": "safe-retry" },
              on: { click: () => runSubmit(root, { reuseKey: true }) },
            })
          : null,
      ]),
      session.inFlight
        ? loading(
            "The server is processing this request. Stage-by-stage progress is not available because the endpoint is synchronous.",
          )
        : null,
    ]),
    session.lastResult ? resultPanel(session.lastResult) : null,
    session.lastError ? errorPanel(session.lastError) : null,
    ].filter(Boolean),
  );
}

export function submissionSession() {
  return session;
}
