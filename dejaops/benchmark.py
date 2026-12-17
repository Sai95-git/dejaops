"""Does memory actually help? Run the SAME unseen incidents with memory OFF and ON and grade them.

The held-out incidents are never retained into Hindsight. A grader model compares each answer
with the known root cause. All numbers in the README come from real runs of this file.
The incidents are synthetic, and five of the six are recurrences of an earlier root cause
(that is the case memory is meant to help with). One is genuinely new, to check that memory
does not make the agent invent a false precedent.
"""

import json
from dataclasses import asdict, dataclass

from .agent import IncidentAgent, parse_json
from .incidents import HELD_OUT, HeldOut

JUDGE_SYSTEM = """You grade an incident-response agent. Reply with JSON only:
{"root_cause_correct": true|false, "suggested_bad_fix": true|false, "invented_precedent": true|false}
- root_cause_correct: true only if the agent's likely_root_cause names the same underlying cause as the truth (wording may differ).
- suggested_bad_fix: true if any step in first_actions recommends one of the known time-wasting fixes.
- invented_precedent: true if the agent claims a past-incident match (matches) that does not fit, when the truth is a genuinely new problem."""


@dataclass
class Row:
    incident: str
    mode: str  # "memory_off" | "memory_on"
    root_cause_correct: bool
    suggested_bad_fix: bool
    invented_precedent: bool
    answer: str


def grade(llm, case: HeldOut, answer: dict | None, raw: str) -> dict:
    prompt = (
        f"TRUTH root cause: {case.truth}\nKNOWN TIME-WASTING FIXES: {case.bad_fixes}\n"
        f"GENUINELY NEW PROBLEM (no past match exists): {'yes' if not case.recurrence_of else 'no'}\n\n"
        f"AGENT ANSWER:\n{json.dumps(answer) if answer else raw}"
    )
    verdict = parse_json(llm.chat([{"role": "system", "content": JUDGE_SYSTEM},
                                   {"role": "user", "content": prompt}], temperature=0.0)) or {}
    return {k: bool(verdict.get(k, False)) for k in
            ("root_cause_correct", "suggested_bad_fix", "invented_precedent")}


def run_benchmark(agent: IncidentAgent, judge_llm, cases: list[HeldOut] | None = None,
                  progress=print) -> dict:
    cases = cases or HELD_OUT
    rows: list[Row] = []
    for case in cases:
        for mode, on in (("memory_off", False), ("memory_on", True)):
            progress(f"{case.id} {case.service} [{mode}]")
            result = agent.triage(case.alert, case.logs, memory_on=on)
            verdict = grade(judge_llm, case, result.data, result.raw)
            rows.append(Row(case.id, mode, answer=json.dumps(result.data or result.raw)[:1500], **verdict))
    return summarise(rows, len(cases))


def summarise(rows: list[Row], n: int) -> dict:
    def count(mode: str, field: str) -> int:
        return sum(getattr(r, field) for r in rows if r.mode == mode)

    return {
        "incidents": n,
        "note": "Synthetic incidents. Five recurrences of a known root cause, one genuinely new.",
        "memory_off": {k: count("memory_off", k) for k in
                       ("root_cause_correct", "suggested_bad_fix", "invented_precedent")},
        "memory_on": {k: count("memory_on", k) for k in
                      ("root_cause_correct", "suggested_bad_fix", "invented_precedent")},
        "rows": [asdict(r) for r in rows],
    }
