import { decideReview, getReview, listReviews } from "../api.js";
import {
  confirmAction,
  dataTable,
  definitionList,
  el,
  empty,
  errorState,
  heading,
  link,
  loading,
  notify,
  outcomeBadge,
  pager,
  text,
} from "../components.js";

const TRANSITIONS = {
  OPEN: ["ACKNOWLEDGE", "REQUEST_CORRECTION", "CLOSE_CASE"],
  ACKNOWLEDGED: ["REQUEST_CORRECTION", "CLOSE_CASE"],
  CORRECTION_REQUESTED: ["ACKNOWLEDGE", "CLOSE_CASE"],
  CLOSED: [],
};

const queueState = { offset: 0, state: "", routingOutcome: "", limit: 10 };

export async function renderReviews(root) {
  root.replaceChildren(
    heading(
      "Human review center",
      "Review decisions are local bookkeeping. Closing a case does not approve a payment.",
    ),
    loading(),
  );
  try {
    const payload = await listReviews({
      limit: queueState.limit,
      offset: queueState.offset,
      state: queueState.state || undefined,
      routingOutcome: queueState.routingOutcome || undefined,
    });
    const stateFilter = el("select", {
      attrs: { id: "review-state-filter", "data-testid": "review-state-filter" },
      on: {
        change: (event) => {
          queueState.state = event.target.value;
          queueState.offset = 0;
          renderReviews(root);
        },
      },
    });
    for (const value of ["", "OPEN", "ACKNOWLEDGED", "CORRECTION_REQUESTED", "CLOSED"]) {
      stateFilter.append(
        el("option", {
          text: value || "All review states",
          attrs: { value, selected: value === queueState.state },
        }),
      );
    }
    const rows = payload.data || [];
    root.replaceChildren(
      heading(
        "Human review center",
        "Review decisions are local bookkeeping. Closing a case does not approve a payment.",
      ),
      el("p", {
        className: "hint",
        text: "The API is unauthenticated. Decisions are recorded as UNAUTHENTICATED_LOCAL_REQUEST. No reviewer identity is claimed.",
      }),
      el("div", { className: "filters" }, [
        el("label", {
          text: "Review state",
          attrs: { for: "review-state-filter" },
        }),
        stateFilter,
      ]),
      rows.length
        ? dataTable(
            ["Review", "State", "Outcome", "Workflow", "Summary"],
            rows.map((row) => [
              link(
                `#/reviews/${encodeURIComponent(row.review_item_id)}`,
                row.review_item_id,
              ),
              text(row.review && row.review.state),
              outcomeBadge(row.routing_outcome),
              link(
                `#/workflows/${encodeURIComponent(row.workflow_execution_id)}`,
                row.workflow_execution_id,
              ),
              text(row.summary),
            ]),
          )
        : empty("No review cases match this page."),
      pager({
        page: payload.page,
        onPrev: () => {
          queueState.offset = Math.max(0, queueState.offset - queueState.limit);
          renderReviews(root);
        },
        onNext: () => {
          if (payload.page && payload.page.next_offset != null) {
            queueState.offset = payload.page.next_offset;
            renderReviews(root);
          }
        },
      }),
    );
  } catch (error) {
    root.replaceChildren(
      heading("Human review center"),
      errorState(error.message || "The review queue could not be loaded."),
    );
  }
}

function findingTables(detail) {
  const blocks = [];
  if ((detail.business_findings || []).length) {
    blocks.push(
      dataTable(
        ["Rule", "Status", "Expected", "Observed", "Explanation"],
        detail.business_findings.map((finding) => [
          finding.rule_id,
          finding.status,
          finding.expected_value,
          finding.observed_value,
          finding.explanation,
        ]),
      ),
    );
  }
  if ((detail.input_findings || []).length) {
    blocks.push(
      dataTable(
        ["Category", "Field", "Reason", "Explanation"],
        detail.input_findings.map((finding) => [
          finding.category,
          finding.field_name,
          finding.reason_code,
          finding.explanation,
        ]),
      ),
    );
  }
  if ((detail.duplicate_conflicts || []).length) {
    blocks.push(
      dataTable(
        ["Field", "Existing value", "Candidate value"],
        detail.duplicate_conflicts.map((item) => [
          item.field_name,
          item.existing_value,
          item.candidate_value,
        ]),
      ),
    );
  }
  return blocks;
}

export async function renderReviewDetail(root, reviewItemId, preservedNote = "") {
  root.replaceChildren(heading("Review detail"), loading());
  try {
    const payload = await getReview(reviewItemId);
    const detail = payload.data;
    const allowed = TRANSITIONS[detail.review.state] || [];
    const note = el("textarea", {
      attrs: {
        id: "review-note",
        rows: "3",
        maxlength: "500",
        "data-testid": "review-note",
      },
    });
    note.value = preservedNote;

    const disposition = el("select", {
      attrs: { id: "review-disposition", "data-testid": "review-disposition" },
    });
    for (const value of allowed) {
      disposition.append(el("option", { text: value, attrs: { value } }));
    }

    const form = el("form", { className: "panel" }, [
      el("h3", { text: "Record a review decision" }),
      el("p", {
        text: "The displayed version is sent as expected_version. A stale version is not resubmitted automatically.",
      }),
      allowed.length
        ? el("div", { className: "filters" }, [
            el("label", {
              text: "Disposition",
              attrs: { for: "review-disposition" },
            }),
            disposition,
            el("label", { text: "Note (optional)", attrs: { for: "review-note" } }),
            note,
            el("button", {
              className: "button",
              text: "Submit decision",
              attrs: { type: "submit", "data-testid": "submit-decision" },
            }),
          ])
        : empty("This review case is closed. No further disposition is available."),
    ]);

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!allowed.length) {
        return;
      }
      const chosen = disposition.value;
      if (chosen === "CLOSE_CASE") {
        const confirmed = await confirmAction(
          "Close this review case?",
          "Closing a review does not approve an invoice or execute a payment.",
        );
        if (!confirmed) {
          return;
        }
      }
      const body = {
        disposition: chosen,
        expected_version: detail.review.version,
      };
      if (note.value) {
        body.note = note.value;
      }
      try {
        await decideReview(reviewItemId, body);
        notify("The review decision was recorded. This is not a payment approval.");
        await renderReviewDetail(root, reviewItemId);
      } catch (error) {
        if (error.code === "REVIEW_VERSION_CONFLICT") {
          notify(
            "This review changed since it was displayed. The current state was refreshed. Reconsider the decision and submit it explicitly.",
            "error",
          );
          await renderReviewDetail(root, reviewItemId, note.value);
          return;
        }
        notify(error.message || "The decision was not recorded.", "error");
      }
    });

    root.replaceChildren(
      heading(
        "Review detail",
        "Closing a review does not approve a payment. The actor is an unauthenticated local request.",
      ),
      el("section", { className: "panel", attrs: { "data-testid": "review-detail" } }, [
        outcomeBadge(detail.routing_outcome),
        definitionList([
          ["Review item", detail.review_item_id],
          ["State", detail.review.state],
          ["Version", detail.review.version],
          [
            "Workflow",
            link(
              `#/workflows/${encodeURIComponent(detail.workflow_execution_id)}`,
              detail.workflow_execution_id,
            ),
          ],
          ["Reason codes", (detail.reason_codes || []).join(", ")],
          [
            "Documents",
            (detail.documents || [])
              .map((item) => `${item.role}: ${text(item.document_id)}`)
              .join("; "),
          ],
          ["Duplicate classification", detail.duplicate_classification],
          ["Existing record", detail.existing_record_id],
          ["Actor limitation", "UNAUTHENTICATED_LOCAL_REQUEST"],
          ["Financial approval", "false"],
          ["Payment action", "false"],
        ]),
      ]),
      el("section", { className: "panel" }, [
        el("h3", { text: "Evidence" }),
        ...findingTables(detail),
        findingTables(detail).length
          ? null
          : empty("No business, source or duplicate findings were stored on this case."),
      ]),
      form,
      el("section", { className: "panel", attrs: { "data-testid": "decision-history" } }, [
        el("h3", { text: "Decision history" }),
        (detail.decisions || []).length
          ? dataTable(
              ["Version", "Disposition", "From", "To", "Actor", "Note"],
              detail.decisions.map((item) => [
                item.version,
                item.disposition,
                item.previous_state,
                item.new_state,
                item.actor,
                item.note,
              ]),
            )
          : empty("No decisions have been recorded yet."),
      ]),
    );
  } catch (error) {
    root.replaceChildren(
      heading("Review detail"),
      errorState(error.message || "The review case could not be loaded."),
    );
  }
}
