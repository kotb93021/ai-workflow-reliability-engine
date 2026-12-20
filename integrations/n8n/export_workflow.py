"""Export the AWRE workflow from the isolated n8n and sanitize it for version control.

The committed file ``integrations/n8n/workflows/awre-document-processing.json`` is produced by this
script from a *real* n8n export, never written by hand::

    python integrations/n8n/export_workflow.py --state-root runtime/n8n/export-state

n8n must be stopped (the n8n CLI and the server share one SQLite file). The sanitizer is a strict
allowlist: any top-level or node field that is not listed is dropped, and a node that carries a
``credentials`` entry is an error, because this workflow must not use any credential.

Dropped on purpose: creation and update timestamps, version identifiers, owner and project
information (``shared``), tags, execution data (pinned data must be empty), workflow metadata.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stack  # noqa: E402  (sibling module, loaded by path)

WORKFLOW_NAME = "AWRE Document Processing"
TOP_LEVEL_ALLOWED = (
    "id",
    "name",
    "active",
    "nodes",
    "connections",
    "settings",
    "pinData",
)
NODE_ALLOWED = (
    "id",
    "name",
    "type",
    "typeVersion",
    "position",
    "parameters",
    "webhookId",
    "onError",
    "retryOnFail",
    "alwaysOutputData",
    "executeOnce",
    "maxTries",
    "waitBetweenTries",
)


class SanitizeError(ValueError):
    """The export contains something that must not be committed."""


def sanitize_workflow(raw: dict[str, Any]) -> dict[str, Any]:
    if raw.get("pinData"):
        raise SanitizeError("the export contains pinned (execution) data")
    clean: dict[str, Any] = {key: raw[key] for key in TOP_LEVEL_ALLOWED if key in raw}
    clean["active"] = (
        False  # activation is an explicit `publish:workflow` step, see the README
    )
    clean["pinData"] = {}
    nodes = []
    for node in raw["nodes"]:
        if node.get("credentials"):
            raise SanitizeError(f"node {node.get('name')!r} references credentials")
        nodes.append({key: node[key] for key in NODE_ALLOWED if key in node})
    clean["nodes"] = nodes
    return clean


def export_sanitized(config: stack.StackConfig, output: Path) -> Path:
    scratch = config.state_dir / "raw-export.json"
    scratch.parent.mkdir(parents=True, exist_ok=True)
    matches = [
        identifier
        for identifier, name in stack.list_workflows(config)
        if name == WORKFLOW_NAME
    ]
    if len(matches) != 1:
        raise stack.StackError(
            f"expected exactly one workflow named {WORKFLOW_NAME!r}, found {len(matches)}"
        )
    result = stack.run_n8n_cli(
        config, ["export:workflow", f"--id={matches[0]}", f"--output={scratch}"]
    )
    if result.returncode != 0:
        raise stack.StackError(
            "n8n export:workflow failed: "
            + (result.stderr or result.stdout).strip()[-600:]
        )
    exported = json.loads(scratch.read_text(encoding="utf-8"))
    raw = exported[0] if isinstance(exported, list) else exported
    clean = sanitize_workflow(raw)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(clean, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    scratch.unlink()
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--state-root",
        required=True,
        help="isolated n8n state folder that holds the workflow",
    )
    parser.add_argument("--output", default=str(stack.WORKFLOW_FILE))
    args = parser.parse_args(argv)
    config = stack.StackConfig(state_root=Path(args.state_root).resolve())
    try:
        path = export_sanitized(config, Path(args.output))
    except (stack.StackError, SanitizeError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
