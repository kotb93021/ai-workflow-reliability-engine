import { health, listWorkflows, metrics } from "../api.js";
import {
  barChart,
  dataTable,
  el,
  empty,
  errorState,
  heading,
  link,
  loading,
  metricCard,
  outcomeBadge,
  text,
} from "../components.js";

export async function renderOverview(root) {
  root.replaceChildren(
    heading(
      "Overview",
      "Counts below come from stored rows only. Replays, conflicts, failures, latency, accuracy and provider calls are not persisted. Dashboard submissions call FastAPI directly.",
    ),
    loading(),
  );
  try {
    const [healthBody, metricsBody, recent] = await Promise.all([
      health(),
      metrics(),
      listWorkflows({ limit: 5, offset: 0 }),
    ]);
    const healthData = healthBody.data || healthBody;
    const data = metricsBody.data;
    const byOutcome = data.workflow_executions_by_outcome || {};
    const businessExceptions = byOutcome.BUSINESS_EXCEPTION || 0;
    const recentRows = recent.data || [];

    const metricsGrid = el("div", { className: "grid metrics" }, [
      metricCard("Stored workflow executions", data.workflow_executions_total),
      metricCard("Registered invoice records", data.invoice_records_total),
      metricCard("Open review cases", data.open_review_cases),
      metricCard("Business exceptions", businessExceptions),
    ]);

    const healthPanel = el("section", { className: "panel" }, [
      el("h3", { text: "Backend health" }),
      el("p", {
        text: `Status ${text(healthData.status)}. Current extraction mode ${text(healthData.mode)}. Simulated: ${healthData.simulated ? "yes" : "no"}. Schema version ${text(healthData.schema_version)}.`,
      }),
      el("p", {
        className: "hint",
        text: `Provider label: ${text(healthData.provider)}. Health does not call a live provider.`,
      }),
    ]);

    const recentPanel = el("section", { className: "panel" }, [
      el("h3", { text: "Recent stored workflows" }),
      recentRows.length
        ? dataTable(
            ["Execution", "Outcome", "Deduplication", "Review"],
            recentRows.map((row) => [
              link(
                `#/workflows/${encodeURIComponent(row.workflow_execution_id)}`,
                row.workflow_execution_id,
              ),
              outcomeBadge(row.outcome),
              text(row.deduplication_classification),
              row.review
                ? link(
                    `#/reviews/${encodeURIComponent(row.review.review_item_id)}`,
                    row.review.review_item_id,
                  )
                : "No review item",
            ]),
          )
        : empty(
            "No stored workflow executions are present. Submit documents to create the first stored result.",
          ),
    ]);

    const scope = el("section", { className: "panel" }, [
      el("h3", { text: "Metric scope" }),
      el("p", {
        text: "These figures describe persisted terminal executions, invoice records and review cases. They are not revenue, fraud, accuracy or latency statistics.",
      }),
      el("p", {
        className: "hint",
        text: `Not reported: ${(data.not_reported || []).join(", ") || "none listed"}.`,
      }),
    ]);

    root.replaceChildren(
      heading(
        "Overview",
        "Counts below come from stored rows only. Replays, conflicts, failures, latency, accuracy and provider calls are not persisted. Dashboard submissions call FastAPI directly.",
      ),
      metricsGrid,
      el("div", { className: "grid two" }, [
        barChart("Workflow outcome distribution", byOutcome),
        barChart("Review state distribution", data.review_items_by_state || {}),
      ]),
      el("div", { className: "grid two" }, [healthPanel, scope]),
      recentPanel,
    );
  } catch (error) {
    root.replaceChildren(
      heading("Overview", "The overview could not be loaded."),
      errorState(error.message || "The backend returned an error."),
    );
  }
}
