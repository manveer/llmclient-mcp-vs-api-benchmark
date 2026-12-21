"""Observed initial prompt overhead; no requested tool is executed."""
import json
from pathlib import Path
from transport import Recorder
from adapters import custom_catalogue
from provider import Gemini, declarations, safe_error

ROOT=Path(__file__).resolve().parent
PROMPT="Reply OK without calling tools."


def main():
    catalogues={"no_tools":[],"custom_rest_tools":custom_catalogue(),
        "mcp_issues":json.loads((ROOT/"evidence/preflight-mcp-issues/mcp-tool-catalogue.json").read_text()),
        "mcp_all":json.loads((ROOT/"evidence/preflight-mcp-all/mcp-tool-catalogue.json").read_text())}
    rows=[]
    for arm,catalogue in catalogues.items():
        recorder=Recorder(ROOT/"evidence/initial-overhead"/arm)
        agent=Gemini("gemini-4-neon",declarations(catalogue),recorder)
        row={"arm":arm,"prompt":PROMPT,"declared_tools":len(catalogue)}
        try:
            response=agent.turn(PROMPT)
            row.update(model_version=response.model_version,usage=response.usage_metadata.model_dump(mode="json",exclude_none=True),
                       tool_calls_executed=0)
        except Exception as error:
            row["error"]=safe_error(error)
        rows.append(row)
        print(json.dumps(row),flush=True)
    base=rows[0].get("usage",{}).get("prompt_token_count")
    for row in rows:
        count=row.get("usage",{}).get("prompt_token_count")
        row["observed_initial_prompt_token_delta"]=count-base if count is not None and base is not None else None
    Recorder(ROOT/"evidence").write("initial-overhead.json",{
        "method":"actual generate_content prompt_token_count difference from identical no-tools prompt",
        "limits":"one no-execution preflight per configuration; includes provider tool-format overhead; not a per-run cached-token or billing claim",
        "rows":rows})


if __name__=="__main__":
    main()
