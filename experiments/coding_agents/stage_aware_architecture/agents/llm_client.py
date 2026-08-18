"""Track 2 — shared, frozen model configuration for every role.

No role (RequirementAnalyst/Planner/Coder/Reviewer) and no arm may use a
different model, different sampling parameters, or a different retry policy
than what's defined here. This is the single place model configuration is
set, so "every role uses the same frozen model" is enforced by construction
(every stage module imports `call_with_tool` from here; none constructs its
own Anthropic client) rather than by convention.

Deliberately independent of app.config / app.* entirely — Track 2 does not
import anything from the Track 1 (economic-agent) codebase, in either
direction. This module reads its own environment variables directly.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import TypeVar

from anthropic import Anthropic
from pydantic import BaseModel, ValidationError

TRACK_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = TRACK_ROOT.parent.parent.parent

try:
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
except ImportError:
    pass

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")

# Frozen for the entire track: identical model, identical max_tokens ceiling,
# no temperature override anywhere (API default), identical retry policy.
# Changing any of these constants changes the experiment for every arm at
# once, which is the point -- there is no per-role or per-arm override path.
FROZEN_MODEL = "claude-sonnet-5"
MAX_TOKENS = 4096
RETRY_BACKOFF_SECONDS = (2, 4, 8, 16, 32)


def client() -> Anthropic:
    if not ANTHROPIC_API_KEY:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set — Track 2 needs a real LLM. See .env.example."
        )
    return Anthropic(api_key=ANTHROPIC_API_KEY)


def _create_with_retry(anthropic_client: Anthropic, **kwargs):
    """Bounded retry, identical policy for every role/arm — mirrors Track 1's
    documented reasoning (app/agents/llm_planner.py): a benchmark makes many
    calls, so one transient network/5xx blip should not discard a whole run,
    but retries are bounded, never infinite, and never used to retry past an
    unfavorable-but-valid model output."""
    last_exc: Exception | None = None
    for wait_s in (0, *RETRY_BACKOFF_SECONDS):
        if wait_s:
            time.sleep(wait_s)
        try:
            return anthropic_client.messages.create(**kwargs)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
    raise last_exc


def _usage_metadata(response, latency_ms: float) -> dict:
    usage = getattr(response, "usage", None)
    return {
        "input_tokens": getattr(usage, "input_tokens", None),
        "output_tokens": getattr(usage, "output_tokens", None),
        "latency_ms": round(latency_ms, 2),
    }


class StructuredOutputAnomaly(Exception):
    """Raised by `validate_or_raise` when a stage's forced tool-call response
    fails schema validation (Phase 2D finding: this happens, not just in
    theory). The underlying API call still SUCCEEDED and cost real tokens —
    `usage` and `raw` must survive on this exception so a caller can still
    account for the spend and diagnose the malformed response, rather than
    losing both the moment validation raises. `raw` is deliberately not
    truncated/summarized here; only the caller decides how much to log."""

    def __init__(self, stage: str, raw: dict, usage: dict, original: ValidationError):
        self.stage = stage
        self.raw = raw
        self.usage = usage
        self.original = original
        super().__init__(f"{stage}: {original}")


_T = TypeVar("_T", bound=BaseModel)


def validate_or_raise(model_cls: type[_T], raw: dict, usage: dict, stage: str) -> _T:
    """The ONE place every role validates its tool-call response. On failure,
    raises StructuredOutputAnomaly (carrying raw + usage) instead of letting
    a bare pydantic.ValidationError propagate and silently drop usage."""
    try:
        return model_cls.model_validate(raw)
    except ValidationError as exc:
        raise StructuredOutputAnomaly(stage, raw, usage, exc) from exc


def call_with_tool(
    *, system: str | None, prompt: str, tool: dict, capture_usage: bool = True
) -> tuple[dict, dict]:
    """The ONE call path every stage in every arm uses. Returns
    (tool_input_dict, usage_metadata). Forced tool_choice, same as Track 1 —
    structured data, not free text to be parsed/guessed at."""
    kwargs: dict = {}
    if system:
        kwargs["system"] = system
    t0 = time.perf_counter()
    response = _create_with_retry(
        client(),
        model=FROZEN_MODEL,
        max_tokens=MAX_TOKENS,
        tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]},
        messages=[{"role": "user", "content": prompt}],
        **kwargs,
    )
    latency_ms = (time.perf_counter() - t0) * 1000
    tool_use = next(b for b in response.content if b.type == "tool_use")
    result = dict(tool_use.input)
    usage = _usage_metadata(response, latency_ms) if capture_usage else {}
    return result, usage


class AgenticLoopExhausted(Exception):
    """Raised only in the (expected-unreachable) case where the final,
    forced-submit-tool turn of call_with_tool_loop still didn't produce a
    submission -- e.g. an API-level anomaly on that specific call. Carries
    usage/tool_call_log accumulated so far so nothing is silently dropped,
    same discipline as StructuredOutputAnomaly."""

    def __init__(self, stage: str, usage: dict, tool_call_log: list):
        self.stage = stage
        self.usage = usage
        self.tool_call_log = tool_call_log
        super().__init__(f"{stage}: agentic loop exhausted without a submission")


def call_with_tool_loop(
    *,
    system: str | None,
    initial_prompt: str,
    browsing_tools: list[dict],
    submit_tool: dict,
    tool_executor,
    stage: str,
    max_iterations: int = 8,
) -> tuple[dict, dict, list]:
    """Phase 2E, Task 1/2 -- the ONE multi-turn agentic-loop path every
    coding-capable stage (coder, coder_revision) uses to browse a real
    repository before submitting. The model may call any of `browsing_tools`
    OR `submit_tool` each turn (tool_choice='auto'); the loop ends the
    instant `submit_tool` is called. To GUARANTEE termination (never an
    unbounded loop, never a 'ran out of budget and produced nothing'
    silent failure), the FINAL allowed turn forces tool_choice to
    `submit_tool` specifically, so the model must submit given whatever it
    has already discovered.

    `tool_executor(tool_name, tool_args) -> (result_text, RepoToolCall)` is
    the single dispatch point (repo_tools.execute_tool) -- identical for
    every arm's coder/coder_revision call, never a bespoke per-arm variant.

    Returns (submitted_input_dict, cumulative_usage_dict, tool_call_log).
    cumulative_usage_dict sums input_tokens/output_tokens/latency_ms across
    EVERY turn in the loop (not just the final submit call) and records
    `turns` -- Task 9's per-stage cost accounting must reflect the whole
    loop's real spend, not just the last call.
    """
    all_tools = list(browsing_tools) + [submit_tool]
    messages: list = [{"role": "user", "content": initial_prompt}]
    total_input_tokens = 0
    total_output_tokens = 0
    total_latency_ms = 0.0
    tool_call_log: list = []

    for iteration in range(max_iterations):
        force_submit = iteration == max_iterations - 1
        kwargs: dict = {}
        if system:
            kwargs["system"] = system
        tool_choice = {"type": "tool", "name": submit_tool["name"]} if force_submit else {"type": "auto"}

        t0 = time.perf_counter()
        response = _create_with_retry(
            client(),
            model=FROZEN_MODEL,
            max_tokens=MAX_TOKENS,
            tools=all_tools,
            tool_choice=tool_choice,
            messages=messages,
            **kwargs,
        )
        latency_ms = (time.perf_counter() - t0) * 1000
        usage = _usage_metadata(response, latency_ms)
        total_input_tokens += usage.get("input_tokens") or 0
        total_output_tokens += usage.get("output_tokens") or 0
        total_latency_ms += latency_ms

        tool_uses = [b for b in response.content if b.type == "tool_use"]
        submit_call = next((b for b in tool_uses if b.name == submit_tool["name"]), None)
        if submit_call is not None:
            cumulative_usage = {
                "input_tokens": total_input_tokens,
                "output_tokens": total_output_tokens,
                "latency_ms": round(total_latency_ms, 2),
                "turns": iteration + 1,
            }
            return dict(submit_call.input), cumulative_usage, tool_call_log

        if not tool_uses:
            # Defensive only: tool_choice='auto' with tools present should
            # always produce a tool_use per Anthropic's API contract. If it
            # ever doesn't, nudge once rather than silently looping forever.
            messages.append({"role": "assistant", "content": response.content})
            messages.append({
                "role": "user",
                "content": "You must call one of the provided tools -- browse the repository, or submit your final answer.",
            })
            continue

        messages.append({"role": "assistant", "content": response.content})
        tool_results = []
        for tu in tool_uses:
            result_text, call_record = tool_executor(tu.name, dict(tu.input))
            tool_call_log.append(call_record)
            tool_results.append({"type": "tool_result", "tool_use_id": tu.id, "content": result_text})
        messages.append({"role": "user", "content": tool_results})

    # Unreachable in practice (the final iteration forces submit_tool, and a
    # forced tool_choice is a hard API contract) -- preserved defensively so
    # a genuine API-level anomaly here still can't crash the caller silently.
    cumulative_usage = {
        "input_tokens": total_input_tokens,
        "output_tokens": total_output_tokens,
        "latency_ms": round(total_latency_ms, 2),
        "turns": max_iterations,
    }
    raise AgenticLoopExhausted(stage, cumulative_usage, tool_call_log)
