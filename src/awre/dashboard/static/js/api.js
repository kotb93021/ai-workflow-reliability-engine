/** Same-origin client for the existing AWRE API. No business rules live here. */

const JSON_HEADERS = { Accept: "application/json" };

export class ApiFailure extends Error {
  constructor(message, { status, code, retryable, details, workflow } = {}) {
    super(message);
    this.name = "ApiFailure";
    this.status = status ?? 0;
    this.code = code ?? "REQUEST_FAILED";
    this.retryable = Boolean(retryable);
    this.details = details ?? {};
    this.workflow = workflow ?? null;
  }
}

async function parseBody(response) {
  const text = await response.text();
  if (!text) {
    return null;
  }
  try {
    return JSON.parse(text);
  } catch {
    throw new ApiFailure("The server returned a response that is not JSON.", {
      status: response.status,
      code: "INVALID_RESPONSE",
    });
  }
}

function failureFrom(response, body) {
  const error = body && body.error ? body.error : {};
  return new ApiFailure(
    typeof error.message === "string"
      ? error.message
      : "The request could not be completed.",
    {
      status: response.status,
      code: typeof error.code === "string" ? error.code : "REQUEST_FAILED",
      retryable: Boolean(error.retryable),
      details: error.details && typeof error.details === "object" ? error.details : {},
      workflow: body && body.workflow ? body.workflow : null,
    },
  );
}

export async function getJson(path) {
  let response;
  try {
    response = await fetch(path, { headers: JSON_HEADERS });
  } catch {
    throw new ApiFailure("The backend could not be reached.", {
      code: "TRANSPORT_FAILURE",
      retryable: true,
    });
  }
  const body = await parseBody(response);
  if (!response.ok) {
    throw failureFrom(response, body);
  }
  return body;
}

export async function postJson(path, payload) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { ...JSON_HEADERS, "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  } catch {
    throw new ApiFailure("The backend could not be reached.", {
      code: "TRANSPORT_FAILURE",
      retryable: true,
    });
  }
  const body = await parseBody(response);
  if (!response.ok) {
    throw failureFrom(response, body);
  }
  return body;
}

export async function submitWorkflow({ contract, invoice, idempotencyKey }) {
  const form = new FormData();
  form.append("contract", contract, contract.name);
  form.append("invoice", invoice, invoice.name);
  let response;
  try {
    response = await fetch("/api/v1/workflows", {
      method: "POST",
      headers: { Accept: "application/json", "Idempotency-Key": idempotencyKey },
      body: form,
    });
  } catch {
    throw new ApiFailure(
      "The submission did not receive a complete response. The commit outcome is unknown.",
      { code: "TRANSPORT_FAILURE", retryable: true },
    );
  }
  const body = await parseBody(response);
  if (!response.ok) {
    throw failureFrom(response, body);
  }
  return body;
}

export function health() {
  return getJson("/health");
}

export function metrics() {
  return getJson("/api/v1/metrics");
}

export function listWorkflows({ limit = 10, offset = 0, outcome } = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (outcome) {
    params.set("outcome", outcome);
  }
  return getJson(`/api/v1/workflows?${params.toString()}`);
}

export function getWorkflow(executionId) {
  return getJson(`/api/v1/workflows/${encodeURIComponent(executionId)}`);
}

export function listReviews({
  limit = 10,
  offset = 0,
  state,
  routingOutcome,
} = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (state) {
    params.set("state", state);
  }
  if (routingOutcome) {
    params.set("routing_outcome", routingOutcome);
  }
  return getJson(`/api/v1/reviews?${params.toString()}`);
}

export function getReview(reviewItemId) {
  return getJson(`/api/v1/reviews/${encodeURIComponent(reviewItemId)}`);
}

export function decideReview(reviewItemId, payload) {
  return postJson(
    `/api/v1/reviews/${encodeURIComponent(reviewItemId)}/decision`,
    payload,
  );
}

export function listInvoices({
  limit = 10,
  offset = 0,
  invoiceId,
  currency,
} = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (invoiceId) {
    params.set("invoice_id", invoiceId);
  }
  if (currency) {
    params.set("currency", currency);
  }
  return getJson(`/api/v1/invoices?${params.toString()}`);
}
