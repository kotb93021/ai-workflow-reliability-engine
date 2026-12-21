import { health } from "../api.js";
import {
  definitionList,
  el,
  errorState,
  heading,
  link,
  loading,
  text,
} from "../components.js";

export async function renderSystem(root) {
  root.replaceChildren(heading("System information"), loading());
  try {
    const payload = await health();
    const data = payload.data || payload;
    root.replaceChildren(
      heading(
        "System information",
        "These values describe the current local API process. They are not historical execution provenance.",
      ),
      el("section", { className: "panel" }, [
        definitionList([
          ["Backend health", data.status],
          ["Current provider mode", data.mode],
          ["Simulated configuration", data.simulated ? "yes" : "no"],
          ["Provider label", data.provider],
          ["Schema version", data.schema_version],
          ["Live provider called by health", String(data.live_provider_called)],
          ["API documentation", link("/docs", "Open local API documentation")],
          [
            "Dashboard execution path",
            "Dashboard -> FastAPI -> AWRE -> SQLite. This page does not send submissions through n8n.",
          ],
          [
            "External execution path",
            "External caller -> n8n -> FastAPI -> AWRE -> SQLite.",
          ],
          [
            "n8n editor",
            link("http://127.0.0.1:5678", "Open the default owner n8n editor"),
          ],
          [
            "n8n health",
            "Not checked. This page does not probe n8n or any other outbound destination. An isolated demo prints its own n8n URL.",
          ],
          [
            "Security model",
            "Unauthenticated loopback prototype. Credentials are not displayed.",
          ],
        ]),
        el("p", {
          className: "hint",
          text: `Health status text: ${text(data.status)}.`,
        }),
      ]),
    );
  } catch (error) {
    root.replaceChildren(
      heading("System information"),
      errorState(error.message || "Health information could not be loaded."),
    );
  }
}
