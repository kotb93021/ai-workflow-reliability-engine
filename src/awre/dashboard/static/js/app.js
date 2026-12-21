import { clearNotice, loading } from "./components.js";
import { renderInspector } from "./views/inspector.js";
import { renderInvoices } from "./views/invoices.js";
import { renderOverview } from "./views/overview.js";
import { renderReviewDetail, renderReviews } from "./views/reviews.js";
import { renderSubmission } from "./views/submission.js";
import { renderSystem } from "./views/system.js";
import { renderWorkflows } from "./views/workflows.js";

const view = document.getElementById("view");
let renderToken = 0;

function currentRoute() {
  const hash = location.hash.replace(/^#/, "") || "/overview";
  const parts = hash.split("/").filter(Boolean);
  return {
    name: parts[0] || "overview",
    id: parts[1] ? decodeURIComponent(parts[1]) : "",
  };
}

function markNav(name) {
  for (const link of document.querySelectorAll(".nav a")) {
    const active = link.dataset.nav === name;
    if (active) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  }
}

async function paint(render) {
  const token = ++renderToken;
  if (!view) {
    return;
  }
  view.replaceChildren(loading("Loading the selected page."));
  const pane = document.createElement("div");
  view.replaceChildren(pane);
  await render(pane);
  if (token !== renderToken) {
    return;
  }
}

async function route() {
  clearNotice();
  const { name, id } = currentRoute();
  markNav(name);
  if (name === "overview") {
    await paint((pane) => renderOverview(pane));
    return;
  }
  if (name === "submit") {
    await paint((pane) => {
      renderSubmission(pane);
    });
    return;
  }
  if (name === "workflows" && id) {
    await paint((pane) => renderInspector(pane, id));
    return;
  }
  if (name === "workflows") {
    await paint((pane) => renderWorkflows(pane));
    return;
  }
  if (name === "reviews" && id) {
    await paint((pane) => renderReviewDetail(pane, id));
    return;
  }
  if (name === "reviews") {
    await paint((pane) => renderReviews(pane));
    return;
  }
  if (name === "invoices") {
    await paint((pane) => renderInvoices(pane));
    return;
  }
  if (name === "system") {
    await paint((pane) => renderSystem(pane));
    return;
  }
  location.hash = "#/overview";
}

window.addEventListener("hashchange", () => {
  route();
});

if (!location.hash) {
  location.hash = "#/overview";
} else {
  route();
}
