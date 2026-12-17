"""Run the memory OFF vs ON benchmark on 6 unseen incidents and save results.json.

    python seed.py          # first, so memory has the history
    python benchmark.py     # takes a few minutes (about 24 model calls)
"""

import json
import sys

from dejaops.agent import IncidentAgent
from dejaops.benchmark import run_benchmark
from dejaops.config import ConfigError, load_settings
from dejaops.llm import GroqLLM, LLMError
from dejaops.memory import HindsightMemory


def main() -> int:
    try:
        s = load_settings()
    except ConfigError as exc:
        print(f"Config error: {exc}")
        return 1
    llm = GroqLLM(s.groq_api_key, s.groq_model)
    agent = IncidentAgent(HindsightMemory(s.hindsight_base_url, s.hindsight_api_key, s.bank_id), llm)
    try:
        results = run_benchmark(agent, llm)
    except LLMError as exc:
        print(f"Benchmark stopped: {exc}")
        return 1
    with open("results.json", "w") as f:
        json.dump(results, f, indent=2)
    n = results["incidents"]
    for mode in ("memory_off", "memory_on"):
        r = results[mode]
        print(f"{mode:11s} root cause found {r['root_cause_correct']}/{n} | "
              f"suggested a known-bad fix {r['suggested_bad_fix']}/{n} | "
              f"invented a precedent {r['invented_precedent']}/{n} | "
              f"cited a non-existent incident {r['fabricated_ids']}/{n}")
    print("Saved results.json (the app's Proof tab reads it).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
