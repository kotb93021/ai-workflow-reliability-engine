import { getReview, getWorkflow } from "../api.js";
import {
  dataTable,
  definitionList,
  el,
  empty,
  errorState,
  exactDecimal,
  heading,
  link,
  loading,
  outcomeBadge,
  provenanceLabel,
  ruleName,
  stageBadge,
  text,
} from "../components.js";

function documentIdentity(label, ref) {
  if (!ref) {
    return [`${label} identity`, "Not recorded"];
  }
  return [
    `${label} identity`,
    `${text(ref.document_id)} · ${text(ref.content_sha256)}`,
  ];
}

function evidenceBlock(title, evidence) {
  const items = evidence || [];
  if (!items.length) {
    return el("section", { className: "panel" }, [
      el("h3", { text: title }),
      empty("No source evidence references were stored for this execution."),
    ]);
  }
  return el("section", { className: "panel" }, [
    el("h3", { text: title }),
    el("p", {
      className: "hint",
      text: "Quotes and extracted values below are stored evidence. The original document bytes are not retained, so no full document preview is shown.",
    }),
    ...items.map((item) =>
      el("article", { className: "detail" }, [
        el("h4", {
          text: `${text(item.document_role)} · ${text(item.field_name)}`,
        }),
        definitionList([
          ["Verification status", item.verification_status],
          ["Verified source value", item.original_extracted_value],
          ["Page", item.page_number],
        ]),
        el("p", { className: "muted", text: "Source quote" }),
        el("blockquote", {
          className: "quote",
          text: text(item.original_quote, "No quote recorded"),
        }),
      ]),
    ),
  ]);
}

function collectEvidence(detail) {
  const evidence = [];
  const report = detail.business_report;
  if (report && Array.isArray(report.rule_results)) {
    for (const rule of report.rule_results) {
      for (const item of rule.evidence || []) {
        evidence.push(item);
      }
    }
  }
  const dedup = detail.deduplication_report;
  if (dedup && Array.isArray(dedup.evidence)) {
    for (const item of dedup.evidence) {
      evidence.push(item);
    }
  }
  return evidence;
}

function provenancePanel(title, record) {
  const label = provenanceLabel(record);
  return el("section", { className: "panel", attrs: { "data-testid": title } }, [
    el("h3", { text: title }),
    el("p", {
      className: "hint",
      text: "This is the original execution provenance. It is not the server's current extraction mode.",
    }),
    definitionList([
      ["Classification", label],
      ["Record status", record && record.record_status],
      ["Provider", record && record.provider_name],
      ["Model", record && record.configured_model],
      ["Response model", record && record.response_model],
      ["Execution mode", record && record.execution_mode],
      ["Simulated", record && String(record.simulated)],
      [
        "Token usage",
        record && record.token_usage_status === "RECORDED"
          ? `prompt ${text(record.prompt_tokens)} · output ${text(record.output_tokens)} · total ${text(record.total_tokens)}`
          : "NOT_RECORDED",
      ],
      ["Extraction execution", record && record.extraction_execution_id],
    ]),
  ]);
}

export async function renderInspector(root, executionId) {
  root.replaceChildren(heading("Workflow inspector"), loading());
  try {
    const payload = await getWorkflow(executionId);
    const detail = payload.data;
    let review = null;
    if (detail.review && detail.review.review_item_id) {
      try {
        review = (await getReview(detail.review.review_item_id)).data;
      } catch {
        review = null;
      }
    }

    const report = detail.business_report;
    const rules = report && report.rule_results ? report.rule_results : [];
    const inputFindings =
      (report && report.input_findings) ||
      (detail.deduplication_report && detail.deduplication_report.input_findings) ||
      [];

    const extractedClaims = [];
    if (report) {
      for (const [field, value] of Object.entries(
        report.contract_extracted_values || {},
      )) {
        extractedClaims.push(["Contract AI claim", `${field}: ${text(value)}`]);
      }
      for (const [field, value] of Object.entries(
        report.invoice_extracted_values || {},
      )) {
        extractedClaims.push(["Invoice AI claim", `${field}: ${text(value)}`]);
      }
    }

    root.replaceChildren(
      heading(
        "Workflow inspector",
        "Stored execution evidence. HTTP success and a closed review are not financial approval.",
      ),
      el("section", { className: "panel", attrs: { "data-testid": "execution-summary" } }, [
        el("h3", { text: "A. Execution summary" }),
        outcomeBadge(detail.outcome),
        definitionList([
          ["Execution ID", detail.workflow_execution_id],
          documentIdentity("Contract", detail.contract),
          documentIdentity("Invoice", detail.invoice),
          ["Reason codes", (detail.reason_codes || []).join(", ")],
          ["Workflow duration", `${text(detail.duration_ms)} ms`],
          ["Workflow policy", detail.workflow_policy_version],
          ["Business policy", detail.business_policy_version],
          ["Deduplication policy", detail.dedup_policy_version],
          [
            "Review item",
            detail.review
              ? link(
                  `#/reviews/${encodeURIComponent(detail.review.review_item_id)}`,
                  detail.review.review_item_id,
                )
              : "No review item",
          ],
          ["Financial approval", "false"],
          ["Payment action", "false"],
        ]),
      ]),
      el("section", { className: "panel", attrs: { "data-testid": "stage-timeline" } }, [
        el("h3", { text: "B. Execution timeline" }),
        el("p", {
          className: "hint",
          text: "Stage status comes from stored stage results. Event elapsed_ms values are cumulative from the start of the execution, not individual stage durations.",
        }),
        el(
          "ul",
          { className: "timeline" },
          (detail.stage_results || []).map((stage) =>
            el("li", {}, [
              stageBadge(stage.status),
              el("strong", {
                text: ` ${text(stage.stage)}${stage.subject ? ` · ${stage.subject}` : ""}`,
              }),
              el("p", {
                className: "muted",
                text: (stage.reason_codes || []).join(", ") || "No reason codes",
              }),
            ]),
          ),
        ),
        el("h4", { text: "Recorded events" }),
        (detail.events || []).length
          ? dataTable(
              ["Sequence", "Stage", "Outcome", "Cumulative elapsed ms"],
              detail.events.map((event) => [
                event.sequence,
                `${event.stage}${event.subject ? ` · ${event.subject}` : ""}`,
                event.outcome,
                event.elapsed_ms,
              ]),
            )
          : empty("No events were stored."),
      ]),
      el("section", { className: "panel", attrs: { "data-testid": "business-evidence" } }, [
        el("h3", { text: "C. Business validation" }),
        rules.length
          ? dataTable(
              [
                "Rule",
                "Name",
                "Expected",
                "Observed",
                "Outcome",
                "Discrepancy",
              ],
              rules.map((rule) => [
                rule.rule_id,
                ruleName(rule.rule_id),
                exactDecimal(rule.expected_value) === "Not recorded" &&
                rule.expected_value == null
                  ? "Not recorded"
                  : text(rule.expected_value),
                text(rule.observed_value),
                rule.status,
                rule.monetary_discrepancy == null
                  ? "—"
                  : exactDecimal(String(rule.monetary_discrepancy)),
              ]),
            )
          : empty("No business rule findings were stored."),
        inputFindings.length
          ? dataTable(
              ["Category", "Field", "Reason", "Explanation"],
              inputFindings.map((finding) => [
                finding.category,
                finding.field_name,
                finding.reason_code,
                finding.explanation,
              ]),
            )
          : null,
      ]),
      evidenceBlock("D. Source verification evidence", collectEvidence(detail)),
      extractedClaims.length
        ? el("section", { className: "panel" }, [
            el("h3", { text: "Stored extraction claims" }),
            el("p", {
              className: "hint",
              text: "These values are recorded AI or simulated claims. They are not independently verified source values.",
            }),
            definitionList(extractedClaims),
          ])
        : el("section", { className: "panel" }, [
            el("h3", { text: "Stored extraction claims" }),
            empty("No extraction claims were stored on this execution."),
          ]),
      el("div", { className: "grid two" }, [
        provenancePanel(
          "E. Contract provenance",
          detail.execution_provenance && detail.execution_provenance.contract,
        ),
        provenancePanel(
          "E. Invoice provenance",
          detail.execution_provenance && detail.execution_provenance.invoice,
        ),
      ]),
      el("section", { className: "panel" }, [
        el("h3", { text: "F. Deduplication evidence" }),
        detail.deduplication_report
          ? definitionList([
              ["Classification", detail.deduplication_report.classification],
              ["Existing record", detail.deduplication_report.existing_record_id],
              [
                "Existing document",
                detail.deduplication_report.existing_document_id,
              ],
              [
                "Conflicts",
                (detail.deduplication_report.conflicts || [])
                  .map(
                    (item) =>
                      `${item.field_name}: existing ${item.existing_value}, candidate ${item.candidate_value}`,
                  )
                  .join("; ") || "None",
              ],
            ])
          : empty("No deduplication report was stored."),
      ]),
      el("section", { className: "panel" }, [
        el("h3", { text: "G. Human review" }),
        review
          ? definitionList([
              [
                "Review case",
                link(
                  `#/reviews/${encodeURIComponent(review.review_item_id)}`,
                  review.review_item_id,
                ),
              ],
              ["State", review.review.state],
              ["Version", review.review.version],
              [
                "Notice",
                "A review case is a recommendation. It is not financial approval.",
              ],
            ])
          : empty("This execution has no related review case."),
      ]),
    );
  } catch (error) {
    root.replaceChildren(
      heading("Workflow inspector"),
      errorState(error.message || "The workflow execution could not be loaded."),
    );
  }
}
