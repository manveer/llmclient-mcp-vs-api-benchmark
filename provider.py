"""All Gemini calls use the existing metered client and explicit call-site tags."""
import json
import os
import sys
import time

AEO = os.environ.get("AEO_REPO", "/Users/manveer/code/aeo")
sys.path.insert(0, AEO)
from dotenv import load_dotenv
load_dotenv(AEO + "/.env", override=False)
from google.genai import types
from utils.clients import get_gemini_client, llm_tag

SETTINGS = {"temperature":0,"seed":7,"thinking_level":"LOW","max_output_tokens":4096,"max_turns":12}


def clean_schema(value):
    # x-mcp-header is GitHub routing metadata, not a JSON Schema assertion.
    if isinstance(value, dict):
        return {k:clean_schema(v) for k,v in value.items() if k != "x-mcp-header"}
    if isinstance(value, list):
        return [clean_schema(x) for x in value]
    return value


def declarations(catalogue):
    return [{"name":x["name"],"description":x.get("description",""),
             "parameters_json_schema":clean_schema(x["inputSchema"])} for x in catalogue]


def safe_error(error):
    message = str(error)
    for name in ("LITELLM_KEY","GEMINI_ZENITH_KEY","GOOGLE_API_KEY","GEMINI_API_KEY"):
        value = os.getenv(name)
        if value:
            message = message.replace(value,"[REDACTED]")
    return {"type":type(error).__name__,"message":message[:8000]}


class Gemini:
    def __init__(self, model, tools, recorder):
        self.model, self.tools, self.recorder = model, tools, recorder
        self.client = get_gemini_client()
        self.records = []
        self.attempts = 0

    def config(self):
        return types.GenerateContentConfig(temperature=0,seed=7,max_output_tokens=4096,
            thinking_config=types.ThinkingConfig(thinking_level="LOW"),
            tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**x) for x in self.tools])] if self.tools else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))

    def turn(self, contents):
        config = self.config()
        self.recorder.event("model-request", {"model":self.model,
            "contents":contents if isinstance(contents,str) else [x.model_dump(mode="json",exclude_none=True) for x in contents],
            "config":config.model_dump(mode="json",exclude_none=True)})
        began = time.perf_counter()
        self.attempts += 1
        try:
            with llm_tag("benchmark/provider.py:Gemini.turn:llmclient_github_issue_triage"):
                response = self.client.models.generate_content(model=self.model,contents=contents,config=config)
        except Exception as error:
            self.recorder.event("model-error", {"model":self.model,"elapsed_seconds":time.perf_counter()-began,
                                                "error":safe_error(error)})
            raise
        record = {"elapsed_seconds":time.perf_counter()-began,
                  "response":response.model_dump(mode="json",exclude_none=True)}
        self.records.append(record)
        self.recorder.event("model-response",record)
        return response

    def count_definitions(self, prompt):
        result = {"method":"native countTokens delta with/without tools for identical prompt",
                  "declaration_json_bytes":len(json.dumps(self.tools,ensure_ascii=False,separators=(",",":")).encode()),
                  "declaration_count":len(self.tools)}
        try:
            options = types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1))
            with llm_tag("benchmark/provider.py:Gemini.count_definitions:llmclient_tool_definition_tokens"):
                base = self.client.models.count_tokens(model=self.model, contents=prompt,
                    config=types.CountTokensConfig(http_options=options))
                with_tools = self.client.models.count_tokens(model=self.model,contents=prompt,
                    config=types.CountTokensConfig(tools=self.config().tools,http_options=options))
            result.update(base=base.model_dump(mode="json",exclude_none=True),
                          with_tools=with_tools.model_dump(mode="json",exclude_none=True),
                          definition_token_delta=with_tools.total_tokens-base.total_tokens)
        except Exception as error:
            result["error"] = safe_error(error)
            result["definition_token_delta"] = None
            serialized = json.dumps(self.tools,ensure_ascii=False,separators=(",",":"),sort_keys=True)
            try:
                with llm_tag("benchmark/provider.py:Gemini.count_definitions:llmclient_serialized_catalogue_tokens"):
                    text_count = self.client.models.count_tokens(model=self.model,contents=serialized,
                        config=types.CountTokensConfig(http_options=options))
                result["serialized_json_text_tokens"] = text_count.total_tokens
                result["fallback_method"] = "Native countTokens of canonical declaration JSON as plain text; not rendered tool overhead"
            except Exception as fallback_error:
                result["fallback_error"] = safe_error(fallback_error)
        self.recorder.write("definition-token-count.json",result)
        return result

    def run(self, prompt, execute):
        contents = [types.Content(role="user",parts=[types.Part.from_text(text=prompt)])]
        for turn in range(1,SETTINGS["max_turns"]+1):
            response = self.turn(contents)
            if not response.candidates or not response.candidates[0].content:
                raise RuntimeError("Model returned no candidate content")
            candidate = response.candidates[0]
            content = candidate.content
            contents.append(content)
            calls = [p.function_call for p in content.parts or [] if p.function_call]
            if not calls:
                return {"finished":True,"turns":turn,
                        "final_text":"".join(p.text or "" for p in content.parts or [] if not p.thought),
                        "model_versions":sorted({x["response"].get("model_version","") for x in self.records})}
            parts = []
            for call in calls:
                began = time.perf_counter()
                try:
                    result = execute(call.name,dict(call.args or {}))
                except Exception as error:
                    result = {"benchmark_error":True,"guard_violation":isinstance(error,PermissionError),"error":safe_error(error)}
                self.recorder.event("tool-execution", {"turn":turn,"name":call.name,"arguments":call.args,
                    "result":result,"elapsed_seconds":time.perf_counter()-began})
                parts.append(types.Part(function_response=types.FunctionResponse(name=call.name,id=call.id,response={"result":result})))
            contents.append(types.Content(role="user",parts=parts))
        return {"finished":False,"turns":SETTINGS["max_turns"],"error":"turn_budget_exhausted"}

    def usage(self):
        totals = {}
        for entry in self.records:
            for key,value in entry["response"].get("usage_metadata",{}).items():
                if isinstance(value,(int,float)):
                    totals[key] = totals.get(key,0)+value
        return totals
