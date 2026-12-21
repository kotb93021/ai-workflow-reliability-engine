import { listInvoices } from "../api.js";
import {
  dataTable,
  el,
  empty,
  errorState,
  exactDecimal,
  heading,
  link,
  loading,
  pager,
  text,
} from "../components.js";

const state = { offset: 0, invoiceId: "", currency: "", limit: 10 };

export async function renderInvoices(root) {
  root.replaceChildren(
    heading(
      "Invoice registry",
      "A registered invoice was seen after verification. Registration is not financial approval.",
    ),
    loading(),
  );
  try {
    const payload = await listInvoices({
      limit: state.limit,
      offset: state.offset,
      invoiceId: state.invoiceId || undefined,
      currency: state.currency || undefined,
    });
    const invoiceField = el("input", {
      attrs: {
        id: "invoice-id-filter",
        value: state.invoiceId,
        "data-testid": "invoice-id-filter",
      },
    });
    const currencyField = el("input", {
      attrs: {
        id: "currency-filter",
        value: state.currency,
        "data-testid": "currency-filter",
      },
    });
    const rows = payload.data || [];
    root.replaceChildren(
      heading(
        "Invoice registry",
        "A registered invoice was seen after verification. Registration is not financial approval.",
      ),
      el("form", {
        className: "filters",
        on: {
          submit: (event) => {
            event.preventDefault();
            state.invoiceId = invoiceField.value;
            state.currency = currencyField.value;
            state.offset = 0;
            renderInvoices(root);
          },
        },
      }, [
        el("label", { text: "Invoice ID", attrs: { for: "invoice-id-filter" } }),
        invoiceField,
        el("label", { text: "Currency", attrs: { for: "currency-filter" } }),
        currencyField,
        el("button", {
          className: "button button-quiet",
          text: "Apply filters",
          attrs: { type: "submit" },
        }),
      ]),
      rows.length
        ? dataTable(
            [
              "Invoice ID",
              "Vendor",
              "Contract",
              "Currency",
              "Total amount",
              "Invoice date",
              "Workflow",
              "Verification",
            ],
            rows.map((row) => [
              row.invoice_id,
              row.vendor_name,
              row.contract_reference,
              row.currency,
              exactDecimal(row.total_amount),
              row.invoice_date,
              link(
                `#/workflows/${encodeURIComponent(row.registered_by_execution_id)}`,
                row.registered_by_execution_id,
              ),
              text(row.verification_run_id),
            ]),
          )
        : empty("No registered invoice records match this page."),
      pager({
        page: payload.page,
        onPrev: () => {
          state.offset = Math.max(0, state.offset - state.limit);
          renderInvoices(root);
        },
        onNext: () => {
          if (payload.page && payload.page.next_offset != null) {
            state.offset = payload.page.next_offset;
            renderInvoices(root);
          }
        },
      }),
    );
    const amountCells = root.querySelectorAll("td");
    for (const cell of amountCells) {
      if (cell.textContent === "1250.00" || /^\d+\.\d+$/.test(cell.textContent)) {
        cell.setAttribute("data-exact-amount", cell.textContent);
      }
    }
  } catch (error) {
    root.replaceChildren(
      heading("Invoice registry"),
      errorState(error.message || "The invoice registry could not be loaded."),
    );
  }
}
