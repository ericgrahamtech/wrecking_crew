"""runner.py -- one interface over four LLM providers.

The rest of the harness never talks to a provider SDK directly. It builds a
provider-neutral conversation and calls AgentRunner.run(), which translates the
request into the right provider's format, makes the call, and translates the
reply back into one normalized shape. This is where all the provider quirks
live, so nothing else in the codebase has to know about them.

Normalized message format (what agents.py builds and passes in as `messages`):
    {"role": "user", "content": "some text"}
    {"role": "assistant", "content": "some text", "tool_calls": [<tool_call>...]}
    {"role": "tool", "tool_call_id": "id", "name": "read_file", "content": "..."}

Normalized tool_call:   {"id": str, "name": str, "arguments": dict}
Normalized tool schema (what tools.py advertises):
    {"name": str, "description": str, "parameters": <JSON Schema dict>}

Normalized response (what run() returns):
    {"text": str, "tool_calls": [<tool_call>...], "stop_reason": str}
    stop_reason is one of: "tool_use", "end_turn", "max_tokens".
"""

import json

import anthropic
from openai import OpenAI
from google import genai
from google.genai import types

# Non-streaming keeps the code simple. This has to be big enough to hold a whole
# source file: an agent writes a file by passing its full text as a tool-call
# argument, so a small cap truncates the tool call and the content never arrives.
MAX_TOKENS = 16000


class AgentRunner:
    """Holds one client per provider and routes run() to the right backend."""

    def __init__(self):
        # Each SDK reads its own key from the environment (loaded by crew.py).
        self.anthropic = anthropic.Anthropic()
        self.openai = OpenAI()
        self.gemini = genai.Client()
        # Ollama speaks the OpenAI protocol, so we reuse the OpenAI client
        # pointed at the local server. It ignores the key but the SDK wants one.
        self.ollama = OpenAI(base_url="http://127.0.0.1:11434/v1", api_key="ollama")

    def run(self, system_prompt, messages, tools, model, provider):
        """Call `provider`'s `model` and return a normalized response dict."""
        if provider == "anthropic":
            return self._run_anthropic(system_prompt, messages, tools, model)
        if provider == "openai":
            # gpt-5-tier models renamed the cap to max_completion_tokens.
            return self._run_openai(self.openai, system_prompt, messages, tools,
                                    model, "max_completion_tokens")
        if provider == "ollama":
            return self._run_openai(self.ollama, system_prompt, messages, tools,
                                    model, "max_tokens")
        if provider == "gemini":
            return self._run_gemini(system_prompt, messages, tools, model)
        raise ValueError(f"unknown provider: {provider}")

    # --- Anthropic -------------------------------------------------------
    def _run_anthropic(self, system_prompt, messages, tools, model):
        tool_schemas = [
            {"name": t["name"], "description": t["description"],
             "input_schema": t["parameters"]}
            for t in tools
        ]
        kwargs = {
            "model": model,
            "max_tokens": MAX_TOKENS,
            "system": system_prompt,
            "messages": _to_anthropic(messages),
        }
        if tool_schemas:
            kwargs["tools"] = tool_schemas
        resp = self.anthropic.messages.create(**kwargs)

        text = ""
        tool_calls = []
        for block in resp.content:
            if block.type == "text":
                text += block.text
            elif block.type == "tool_use":
                tool_calls.append({"id": block.id, "name": block.name,
                                   "arguments": block.input})
        return {"text": text, "tool_calls": tool_calls,
                "stop_reason": _norm_stop(resp.stop_reason, tool_calls)}

    # --- OpenAI (and Ollama, same protocol) ------------------------------
    def _run_openai(self, client, system_prompt, messages, tools, model, token_param):
        tool_schemas = [
            {"type": "function",
             "function": {"name": t["name"], "description": t["description"],
                          "parameters": t["parameters"]}}
            for t in tools
        ]
        wire = [{"role": "system", "content": system_prompt}] + _to_openai(messages)
        kwargs = {"model": model, token_param: MAX_TOKENS, "messages": wire}
        if tool_schemas:
            kwargs["tools"] = tool_schemas
        resp = client.chat.completions.create(**kwargs)

        choice = resp.choices[0]
        text = choice.message.content or ""
        tool_calls = []
        for call in choice.message.tool_calls or []:
            tool_calls.append({"id": call.id, "name": call.function.name,
                               "arguments": json.loads(call.function.arguments or "{}")})
        return {"text": text, "tool_calls": tool_calls,
                "stop_reason": _norm_stop(choice.finish_reason, tool_calls)}

    # --- Gemini ----------------------------------------------------------
    def _run_gemini(self, system_prompt, messages, tools, model):
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            max_output_tokens=MAX_TOKENS,
            # gemini-2.5-flash "thinks" by default, and those tokens count against
            # max_output_tokens -- on a big turn thinking can eat the whole budget
            # and leave no room for the actual answer. Turn it off so the budget
            # goes to real output (and tool calls).
            thinking_config=types.ThinkingConfig(thinking_budget=0),
        )
        if tools:
            config.tools = [types.Tool(function_declarations=[
                types.FunctionDeclaration(
                    name=t["name"], description=t["description"],
                    parameters=t["parameters"])
                for t in tools
            ])]
        resp = self.gemini.models.generate_content(
            model=model, contents=_to_gemini(messages), config=config)

        candidate = resp.candidates[0]
        text = ""
        tool_calls = []
        # content is None when the model returned nothing usable (e.g. it hit the
        # token cap or a safety/recitation stop). Guard it so a bad turn returns
        # an empty result the loop can handle, instead of crashing the whole run.
        content = candidate.content
        parts = content.parts if content and content.parts else []
        for i, part in enumerate(parts):
            if part.text:
                text += part.text
            elif part.function_call:
                fc = part.function_call
                tool_calls.append({"id": f"{fc.name}_{i}", "name": fc.name,
                                   "arguments": dict(fc.args or {})})
        raw_stop = getattr(candidate.finish_reason, "name", "")
        return {"text": text, "tool_calls": tool_calls,
                "stop_reason": _norm_stop(raw_stop, tool_calls)}


def _norm_stop(raw, tool_calls):
    """Collapse each provider's stop reason into our three values.

    max_tokens is checked first, before tool_calls: if the reply was truncated
    the tool call is only half-built, so we must surface the truncation instead
    of reporting a clean "tool_use" and running a broken call.
    """
    if raw in ("max_tokens", "length", "MAX_TOKENS"):
        return "max_tokens"
    if tool_calls:
        return "tool_use"
    return "end_turn"


def _to_anthropic(messages):
    """Normalized messages -> Anthropic messages.

    Anthropic wants tool results as tool_result blocks inside a user turn, and
    consecutive results should share one user message, so we group them.
    """
    out = []
    pending_results = []

    def flush():
        if pending_results:
            out.append({"role": "user", "content": pending_results.copy()})
            pending_results.clear()

    for m in messages:
        if m["role"] == "tool":
            pending_results.append({
                "type": "tool_result",
                "tool_use_id": m["tool_call_id"],
                "content": m["content"],
            })
            continue
        flush()
        if m["role"] == "assistant" and m.get("tool_calls"):
            content = []
            if m.get("content"):
                content.append({"type": "text", "text": m["content"]})
            for call in m["tool_calls"]:
                content.append({"type": "tool_use", "id": call["id"],
                                "name": call["name"], "input": call["arguments"]})
            out.append({"role": "assistant", "content": content})
        else:
            out.append({"role": m["role"], "content": m["content"]})
    flush()
    return out


def _to_openai(messages):
    """Normalized messages -> OpenAI chat messages."""
    out = []
    for m in messages:
        if m["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"],
                        "content": m["content"]})
        elif m["role"] == "assistant" and m.get("tool_calls"):
            out.append({
                "role": "assistant",
                "content": m.get("content") or None,
                "tool_calls": [
                    {"id": call["id"], "type": "function",
                     "function": {"name": call["name"],
                                  "arguments": json.dumps(call["arguments"])}}
                    for call in m["tool_calls"]
                ],
            })
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out


def _to_gemini(messages):
    """Normalized messages -> Gemini contents.

    Gemini calls the assistant "model" and expects tool results as
    function_response parts, matched to the call by function name.
    """
    out = []
    for m in messages:
        if m["role"] == "tool":
            out.append(types.Content(role="user", parts=[
                types.Part(function_response=types.FunctionResponse(
                    name=m["name"], response={"result": m["content"]}))]))
        elif m["role"] == "assistant" and m.get("tool_calls"):
            parts = []
            if m.get("content"):
                parts.append(types.Part(text=m["content"]))
            for call in m["tool_calls"]:
                parts.append(types.Part(function_call=types.FunctionCall(
                    name=call["name"], args=call["arguments"])))
            out.append(types.Content(role="model", parts=parts))
        else:
            role = "model" if m["role"] == "assistant" else "user"
            out.append(types.Content(role=role, parts=[types.Part(text=m["content"])]))
    return out
