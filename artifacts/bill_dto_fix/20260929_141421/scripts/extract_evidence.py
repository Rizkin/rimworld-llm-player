"""Read-only extraction of the RIMAPI 1.10.0 facts behind the bill / stockpile DTO fix.

Inputs are the reflection-only dumps written by
artifacts/silent_success_investigation/20260928_175443/scripts/ildump.ps1 (no code executed):
  %TEMP%/rimapi_all_il.txt  full IL of RIMAPI.dll (sha256 daa5163c...)
  %TEMP%/rimapi_models.txt  ListOnly dump of RIMAPI.Models.*
plus the bundled docs (Mods/RIMAPI/docs/_api_macroses/controllers/BillController.yml) and
Core Defs/Misc/BillDefs/BillRepeatModeDefs.xml. No network, no game process.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "EVIDENCE"
TEMP = Path(os.environ.get("TEMP", "."))
IL = TEMP / "rimapi_all_il.txt"
MODELS = TEMP / "rimapi_models.txt"
DOCS = Path("D:/Games/RimWorld/Mods/RIMAPI/docs/_api_macroses/controllers/BillController.yml")
REPEAT_DEFS = Path("D:/Games/RimWorld/Data/Core/Defs/Misc/BillDefs/BillRepeatModeDefs.xml")

METHOD_HEADERS = [
    r"BillController\+<UpdateBill>d__6::MoveNext\(",
    r"BillController\+<SuspendBill>d__9::MoveNext\(",
    r"BillController\+<DeleteBill>d__7::MoveNext\(",
    r"RequestParser::GetIntParameter\(System\.Net\.HttpListenerContext context, System\.String parameterName\)",
    r"BillService\+<>c__DisplayClass13_0::<FindBill>b__0\(",
    r"BillService::UpdateBill\(",
    r"BillService::SuspendBill\(",
    r"BillService::DeleteBill\(",
    r"BillService::ApplyRequestFields\(",
    r"Helpers\.MapHelper::UpdateStockpile\(",
]
KEEP = re.compile(
    r'ldstr|GetIntParameter|GetQueryStringValue|ReadBodyAsync|LoadIDField|GetNamed|'
    r'stfld RimWorld|SetAllow|get_(Add|Remove)Item|AllowedMaterials|IBillService::|::Fail\(|::Ok\(|'
    r'cgt\.un|brfalse|ceq|::billId'
)
MODEL_TYPES = [
    "RIMAPI.Models.UpdateBillRequest",
    "RIMAPI.Models.BillSuspendRequest",
    "RIMAPI.Models.CreateBillRequest",
    "RIMAPI.Models.BillDto",
    "RIMAPI.Models.UpdateStockpileRequestDto",
]


def _il_extract(lines: list[str]) -> str:
    out: list[str] = []
    for pattern in METHOD_HEADERS:
        rx = re.compile(r"^ -- .*" + pattern)
        for idx, line in enumerate(lines):
            if not rx.search(line):
                continue
            out.append(f"L{idx + 1}: {line.strip()[:400]}")
            for j in range(idx + 1, min(idx + 1500, len(lines))):
                if lines[j].startswith(" -- "):
                    break
                if KEEP.search(lines[j]):
                    out.append(f"L{j + 1}: {lines[j].strip()[:300]}")
            out.append("")
            break
    return "\n".join(out)


def _models_extract(lines: list[str]) -> str:
    out: list[str] = []
    for name in MODEL_TYPES:
        header = f"== TYPE {name}"
        for idx, line in enumerate(lines):
            if line.strip() != header:
                continue
            out.append(line)
            for j in range(idx + 1, len(lines)):
                if lines[j].startswith("== TYPE "):
                    break
                if lines[j].lstrip().startswith("prop "):
                    out.append(re.sub(r", mscorlib, Version=[^\]]+", "", lines[j]))
            out.append("")
            break
    return "\n".join(out)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    il_lines = IL.read_text(encoding="utf-8", errors="replace").splitlines()
    model_lines = MODELS.read_text(encoding="utf-8", errors="replace").splitlines()
    (OUT / "il_bill_stockpile_extract.txt").write_text(_il_extract(il_lines), encoding="utf-8")
    (OUT / "rimapi_models_bill_stockpile.txt").write_text(_models_extract(model_lines), encoding="utf-8")
    (OUT / "BillController.docs.yml").write_text(DOCS.read_text(encoding="utf-8"), encoding="utf-8")
    (OUT / "BillRepeatModeDefs.xml").write_text(REPEAT_DEFS.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
