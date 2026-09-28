"""Read-only request-shape scan: every allowlisted mutation vs the RIMAPI 1.10.0 handler.

Inputs (produced by ildump.ps1, reflection-only, no code executed):
  --il      full IL dump of RIMAPI.dll (all types/methods)
  --models  ListOnly dump of RIMAPI.Models.* (properties + JsonProperty attributes)
Imports rimplayer.authorization (pure data; no network) to enumerate the allowlist.

RIMAPI deserializes bodies with SnakeCaseContractResolver and MissingMemberHandling=Ignore
(HttpListenerRequestExtensions..cctor), so a body key that is not a wire name of the handler DTO
is silently dropped and the DTO field keeps its default.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "src"))

from pydantic import RootModel  # noqa: E402

from rimplayer.authorization import allowed_mutations  # noqa: E402

ROUTE_ATTR = re.compile(r'RIMAPI\.Core\.(Get|Post|Put|Delete)Attribute\("([^"]+)"\)')
SM_ATTR = re.compile(r"AsyncStateMachineAttribute\(typeof\(([^)]+)\)\)")
READ_BODY = re.compile(r"Task`1\[\[([\w.+`]+)(?:\[\[[^\]]*\]\])?, RIMAPI[^\]]*\]\] HttpListenerRequestExtensions::ReadBodyAsync")
READ_BODY_GENERIC = re.compile(r"HttpListenerRequestExtensions::ReadBodyAsync")
LDSTR = re.compile(r'ldstr "([^"]*)"')
SERVICE_CALL = re.compile(r"(RIMAPI\.Services\.\w+::\w+)\(")


def snake(name: str) -> str:
    if not name:
        return name
    out = [name[0].lower()]
    for ch in name[1:]:
        out.append("_" + ch.lower() if ch.isupper() else ch)
    return "".join(out)


def parse_models(path: Path) -> dict[str, dict[str, str]]:
    types: dict[str, dict[str, str]] = {}
    cur = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("== TYPE "):
            cur = line[len("== TYPE ") :].strip()
            types[cur] = {}
            continue
        if not line.lstrip().startswith("prop "):
            continue
        decl, _, rest = line.partition("  [")
        m = re.match(r"\s+prop\s+.*\s(\w+)\s*$", decl)
        if m and cur:
            prop = m.group(1)
            jm = re.search(r'JsonPropertyAttribute\("([^"]+)"\)', rest)
            types[cur][jm.group(1) if jm else snake(prop)] = prop
    return types


def parse_il(path: Path) -> tuple[dict[tuple[str, str], str], dict[str, list[str]]]:
    routes: dict[tuple[str, str], str] = {}
    blocks: dict[str, list[str]] = {}
    cur_method = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith(" -- "):
            sig = line[4:]
            head = sig.split("  [", 1)[0]
            m = re.search(r"([\w.+<>`]+)::([\w<>.]+)\(", head)
            cur_method = f"{m.group(1)}::{m.group(2)}" if m else head
            blocks[cur_method] = []
            ra = ROUTE_ATTR.search(sig)
            if ra:
                sm = SM_ATTR.search(sig)
                target = f"{sm.group(1)}::MoveNext" if sm else cur_method
                routes[(ra.group(1).upper(), ra.group(2))] = target
            continue
        if cur_method is not None:
            blocks[cur_method].append(line)
    return routes, blocks


def body_fields(model: type) -> tuple[list[str], str]:
    if issubclass(model, RootModel):
        root = model.model_fields["root"].annotation
        return [], f"RootModel[{root}]"
    names = []
    for name, info in model.model_fields.items():
        names.append(info.alias or name)
    return sorted(names), model.__name__


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--il", required=True)
    ap.add_argument("--models", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    models = parse_models(Path(args.models))
    routes, blocks = parse_il(Path(args.il))
    rows = []
    for (method, route), allowed in sorted(allowed_mutations().items()):
        handler = routes.get((method, route))
        il = blocks.get(handler or "", [])
        dto_types = sorted({m.group(1) for line in il if (m := READ_BODY.search(line))})
        generic_read = any(READ_BODY_GENERIC.search(line) for line in il)
        literals = sorted({m.group(1) for line in il if (m := LDSTR.search(line))})
        services = sorted({m.group(1) for line in il if (m := SERVICE_CALL.search(line))})
        req_models = {allowed.request_model}
        req_models.update(allowed.semantic_request_models.values())
        body_reports = []
        for model in sorted(req_models, key=lambda m: m.__name__):
            fields, label = body_fields(model)
            wire: dict[str, str] = {}
            for t in dto_types:
                wire.update(models.get(t, {}))
            dropped = [f for f in fields if dto_types and f not in wire]
            body_reports.append(
                {
                    "our_model": label,
                    "our_fields": fields,
                    "rimapi_dto": dto_types,
                    "rimapi_wire_fields": sorted(wire),
                    "silently_dropped_fields": dropped,
                }
            )
        query_report = None
        if allowed.query_model is not None:
            qfields = sorted(
                (info.alias or name) for name, info in allowed.query_model.model_fields.items()
            )
            query_report = {
                "our_model": allowed.query_model.__name__,
                "our_fields": qfields,
                "handler_string_literals": literals,
                "fields_not_seen_as_literal": [q for q in qfields if q not in literals],
            }
        if handler is None:
            verdict = "HANDLER_NOT_IN_RIMAPI_DLL (extension route or unmatched)"
        elif any(b["silently_dropped_fields"] for b in body_reports) or (
            query_report and query_report["fields_not_seen_as_literal"]
        ):
            verdict = "MISMATCH_CANDIDATE"
        elif not dto_types and not generic_read and any(b["our_fields"] for b in body_reports):
            verdict = "BODY_NOT_READ_BY_HANDLER"
        else:
            verdict = "MATCH"
        rows.append(
            {
                "method": method,
                "route": route,
                "semantics": sorted(allowed.semantics),
                "handler": handler,
                "service_calls": services,
                "body": body_reports,
                "query": query_report,
                "verdict": verdict,
            }
        )
    Path(args.out).write_text(
        json.dumps({"schema": "RIMPLAYER_DTO_SHAPE_SCAN_V1", "rows": rows}, indent=2),
        encoding="utf-8",
    )
    for r in rows:
        extra = ""
        for b in r["body"]:
            if b["silently_dropped_fields"]:
                extra += f" dropped={b['silently_dropped_fields']}"
        if r["query"] and r["query"]["fields_not_seen_as_literal"]:
            extra += f" query_unseen={r['query']['fields_not_seen_as_literal']}"
        print(f"{r['verdict']:<28} {r['method']:<6} {r['route']}{extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
