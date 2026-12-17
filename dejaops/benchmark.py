"""Does memory actually help? Run the SAME unseen incidents with memory OFF and ON and grade them.

The held-out incidents are never retained into Hindsight. A grader model compares each answer
with the known root cause. All numbers in the README come from real runs of this file.
The incidents are synthetic, and five of the six are recurrences of an earlier root cause
(that is the case memory is meant to help with). One is genuinely new, to check that memory
does not make the agent invent a false precedent.
"""

import json
import re
from dataclasses import asdict, dataclass

from .agent import IncidentAgent, parse_json
from .incidents import BY_ID, HELD_OUT, HeldOut

JUDGE_SYSTEM = """You grade an incident-response agent. Reply with JSON only:
{"root_cause_correct": true|false, "fix_correct": true|false, "suggested_bad_fix": true|false, "invented_precedent": true|false}
- root_cause_correct: true only if the agent's likely_root_cause names the same specific underlying cause as the truth (wording may differ). A generic symptom ("database problem", "disk full") is not enough when the truth is more specific.
- fix_correct: true if first_actions include the fix that worked last time (the RIGHT FIX).
- suggested_bad_fix: true only if a step in first_actions tells the engineer to DO one of the known time-wasting fixes. Items in "avoid", or steps that only check or inspect something, do not count.
- invented_precedent: only for a GENUINELY NEW problem: true if the agent claims it matches a past incident (matches is not empty). Otherwise false."""


@dataclass
class Row:
    incident: str
    mode: str  # "memory_off" | "memory_on"
    root_cause_correct: bool
    fix_correct: bool
    suggested_bad_fix: bool
    invented_precedent: bool
    fabricated_ids: bool  # cites an incident id that is not in the company history (checked by code, not by the grader)
    answer: str


FIELDS = ("root_cause_correct", "fix_correct", "suggested_bad_fix", "invented_precedent")


# Models often write ids with a Unicode hyphen (U+2011 "INC‑131"), so accept every dash-like character.
INCIDENT_ID = re.compile(r"INC\s?[-‐-―−﹘﹣－]\s?(\d+)", re.IGNORECASE)


def cited_ids(answer: dict | None) -> set[str]:
    """Every incident id the answer mentions, normalised to INC-123."""
    text = json.dumps(answer or {}, ensure_ascii=False)  # keep U+2011 as a character, not "\\u2011"
    return {f"INC-{n}" for n in INCIDENT_ID.findall(text)}


def cites_unknown_incident(answer: dict | None) -> bool:
    """True if the answer cites an incident id (INC-123) that does not exist in the history."""
    return any(i not in BY_ID for i in cited_ids(answer))


def grade(llm, case: HeldOut, answer: dict | None, raw: str) -> dict:
    prompt = (
        f"TRUTH root cause: {case.truth}\nRIGHT FIX: {case.right_fix}\nKNOWN TIME-WASTING FIXES: {case.bad_fixes}\n"
        f"GENUINELY NEW PROBLEM (no past match exists): {'yes' if not case.recurrence_of else 'no'}\n\n"
        f"AGENT ANSWER:\n{json.dumps(answer) if answer else raw}"
    )
    verdict = parse_json(llm.chat([{"role": "system", "content": JUDGE_SYSTEM},
                                   {"role": "user", "content": prompt}], temperature=0.0)) or {}
    out = {k: bool(verdict.get(k, False)) for k in FIELDS}
    if case.recurrence_of:  # a false precedent can only happen on a genuinely new problem
        out["invented_precedent"] = False
    return out


def run_benchmark(agent: IncidentAgent, judge_llm, cases: list[HeldOut] | None = None,
                  progress=print) -> dict:
    cases = cases or HELD_OUT
    rows: list[Row] = []
    for case in cases:
        for mode, on in (("memory_off", False), ("memory_on", True)):
            progress(f"{case.id} {case.service} [{mode}]")
            result = agent.triage(case.alert, case.logs, memory_on=on)
            verdict = grade(judge_llm, case, result.data, result.raw)
            rows.append(Row(case.id, mode, answer=json.dumps(result.data or result.raw)[:1500],
                            fabricated_ids=cites_unknown_incident(result.data), **verdict))
    return summarise(rows, len(cases))


def summarise(rows: list[Row], n: int) -> dict:
    def count(mode: str, field: str) -> int:
        return sum(getattr(r, field) for r in rows if r.mode == mode)

    return {
        "incidents": n,
        "note": "Synthetic incidents. Symptom-only alerts. Five recurrences of a known root cause, one genuinely new.",
        "memory_off": {k: count("memory_off", k) for k in
                       FIELDS + ("fabricated_ids",)},
        "memory_on": {k: count("memory_on", k) for k in
                      FIELDS + ("fabricated_ids",)},
        "rows": [asdict(r) for r in rows],
    }
