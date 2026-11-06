#!/usr/bin/env python3
"""
llm_smoke_test.py - check that the OpenRouter setup in .env works.

  0. Prints the key's remaining balance.
  1. Looks up the extractor and AGENT_MODEL in OpenRouter's model list
     (free, no tokens) and warns if the extractor can't take images or the
     agent can't call tools.
  2. Sends one short text message to AGENT_MODEL.
  3. Sends one DEV-report page image to the extractor (DEV_EXTRACTOR_MODEL,
     or EXTRACTOR_MODEL with --final): page 5 of the
     6407/9-1 (Draugen) report, a Core Lab summary page with a flash test
     table. The page goes through PageStore, so it is rendered if missing,
     and a test report could never be sent here.

Prints each reply with its tokens, cost and latency. Each call is also
logged to runs/llm_calls.jsonl under the run id "smoke-test".

Usage:
  python scripts/llm_smoke_test.py
  python scripts/llm_smoke_test.py --page 9      # another Draugen page
  python scripts/llm_smoke_test.py --final       # paid final extractor
"""

from __future__ import annotations

import argparse
import sys

from pvt_agent import llm
from pvt_agent.pages import PageStore

DEV_REPORT = "133_07_Reservoir_fluid_study_1"  # 6407/9-1, dev split


def show(label: str, result: llm.ChatResult) -> None:
    cost = f"${result.cost:.6f}" if result.cost is not None else "n/a"
    print(f"\n[{label}] {result.model}")
    reasoning = (f" ({result.reasoning_tokens} reasoning)"
                 if result.reasoning_tokens else "")
    print(f"  tokens in/out: {result.prompt_tokens}/{result.completion_tokens}"
          f"{reasoning}, cost: {cost}, latency: {result.latency_s:.1f}s")
    if result.truncated_empty:
        print("  reply: (EMPTY - token limit reached while reasoning)")
    else:
        print("  reply:", (result.text or "").strip())


def main() -> int:
    p = argparse.ArgumentParser(description="OpenRouter smoke test.")
    p.add_argument("--page", type=int, default=5, help="Draugen page to send")
    p.add_argument("--final", action="store_true", help="use EXTRACTOR_MODEL")
    args = p.parse_args()
    llm.set_run_id("smoke-test")
    llm.set_final_mode(args.final)
    llm.print_balance()

    try:
        extractor, agent = llm.extractor_model(), llm.env("AGENT_MODEL")
    except llm.LLMConfigError as exc:
        print(exc)
        return 2

    # 1. Capability check from the model list.
    extractor_role = "EXTRACTOR_MODEL" if args.final else "DEV_EXTRACTOR_MODEL"
    for role, model, need in ((extractor_role, extractor, "supports_images"),
                              ("AGENT_MODEL", agent, "supports_tools")):
        try:
            caps = llm.model_capabilities(model)
        except llm.LLMError as exc:
            print(f"{role}: {exc}")
            return 2
        ok = "ok" if caps[need] else "MISSING"
        print(f"{role} = {model}: inputs {caps['input_modalities']}, "
              f"tools {caps['supports_tools']} -> {need.removeprefix('supports_')} {ok}")

    try:
        # 2. Text.
        text = llm.chat(
            [{"role": "user", "content": "Reply with one short sentence: what does "
              "PVT stand for in petroleum engineering?"}],
            # No max_tokens: reasoning models need room to think before
            # they answer, and the prompts ask for short replies anyway.
            model=agent)
        show("text", text)

        # 3. Image of a dev page.
        png = PageStore().image_path(DEV_REPORT, args.page)
        image = llm.chat(
            [llm.image_message(png, "This is one page of a 1984 reservoir fluid "
                               "lab report. In two sentences: what tables are on "
                               "this page, and what is the bubble point pressure "
                               "printed on it, if any?")])
        # model=None: the mode's extractor, with the development fallback.
        show(f"image: {png.name}", image)
    except llm.LLMError as exc:
        print(f"\nFAILED: {exc}")
        return 1

    print(f"\nLogged to {llm.LOG_PATH} (run id {llm.run_id()})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
