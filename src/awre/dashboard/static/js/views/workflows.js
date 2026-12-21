import { listWorkflows } from "../api.js";
import {
  dataTable,
  el,
  empty,
  errorState,
  heading,
  link,
  loading,
  outcomeBadge,
  pager,
  text,
} from "../components.js";

const STORED_OUTCOMES = [
  "",
  "READY_FOR_HUMAN_REVIEW",
  "SOURCE_VERIFICATION_REQUIRED",
  "BUSINESS_EXCEPTION",
  "DUPLICATE_BLOCKED",
  "DUPLICATE_CONFLICT",
];

const state = { offset: 0, outcome: "", limit: 10 };

export async function renderWorkflows(root) {
  root.replaceChildren(
    heading(
      "Workflow history",
      "Only stored terminal executions appear here. Replays, idempotency conflicts and unrecorded failures are not stored rows.",
    ),
    loading(),
  );
  try {
    const payload = await listWorkflows({
      limit: state.limit,
      offset: state.offset,
      outcome: state.outcome || undefined,
    });
    const filter = el("select", {
      attrs: { id: "outcome-filter", "data-testid": "outcome-filter" },
      on: {
        change: (event) => {
          state.outcome = event.target.value;
          state.offset = 0;
          renderWorkflows(root);
        },
      },
    });
    for (const outcome of STORED_OUTCOMES) {
      const option = el("option", {
        text: outcome || "All stored outcomes",
        attrs: { value: outcome, selected: outcome === state.outcome },
      });
      filter.append(option);
    }

    const rows = payload.data || [];
    root.replaceChildren(
      heading(
        "Workflow history",
        "Only stored terminal executions appear here. Replays, idempotency conflicts and unrecorded failures are not stored rows.",
      ),
      el("div", { className: "filters" }, [
        el("label", { text: "Stored outcome", attrs: { for: "outcome-filter" } }),
        filter,
      ]),
      rows.length
        ? dataTable(
            [
              "Execution",
              "Outcome",
              "Deduplication",
              "Original execution",
              "Review",
            ],
            rows.map((row) => [
              link(
                `#/workflows/${encodeURIComponent(row.workflow_execution_id)}`,
                row.workflow_execution_id,
              ),
              outcomeBadge(row.outcome),
              text(row.deduplication_classification),
              text(row.original_workflow_execution_id, "This stored execution"),
              row.review
                ? link(
                    `#/reviews/${encodeURIComponent(row.review.review_item_id)}`,
                    `${row.review.review_item_id} (${text(row.review.state)})`,
                  )
                : "No review item",
            ]),
          )
        : empty("No stored workflow executions match this page."),
      pager({
        page: payload.page,
        onPrev: () => {
          state.offset = Math.max(0, state.offset - state.limit);
          renderWorkflows(root);
        },
        onNext: () => {
          if (payload.page && payload.page.next_offset != null) {
            state.offset = payload.page.next_offset;
            renderWorkflows(root);
          }
        },
      }),
    );
  } catch (error) {
    root.replaceChildren(
      heading("Workflow history"),
      errorState(error.message || "The workflow history could not be loaded."),
    );
  }
}
