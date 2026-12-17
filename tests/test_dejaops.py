"""Offline tests with fake memory and fake LLM: no keys, no network.

Run:  python -m unittest discover -s tests -v
"""

import pathlib
import unittest
from datetime import datetime, timezone

from dejaops.agent import IncidentAgent, memory_block, parse_json
from dejaops.benchmark import grade, run_benchmark
from dejaops.incidents import HELD_OUT, HISTORY
from dejaops.llm import LLMError
from dejaops.memory import Memory, narrative

ROOT = pathlib.Path(__file__).resolve().parent.parent
ANSWER = '{"summary": "s", "likely_root_cause": "db pool exhausted", "confidence": "high", ' \
         '"matches": ["INC-101"], "first_actions": ["roll back"], "avoid": ["restart pods"], "needs_human": "approve"}'


class FakeMemory:
    def __init__(self, fail=False):
        self.fail, self.queries, self.saved = fail, [], []

    def recall(self, query, limit=6):
        if self.fail:
            raise ConnectionError("hindsight down")
        self.queries.append(query)
        return [Memory("Incident INC-101: pool exhausted after deploy.", "world", "2026-07-20")]

    def retain_postmortem(self, text, service):
        if self.fail:
            raise ConnectionError("hindsight down")
        self.saved.append((text, service))


class FakeLLM:
    def __init__(self, replies=None, fail=False):
        self.replies, self.fail, self.calls = list(replies or [ANSWER]), fail, []

    def chat(self, messages, temperature=0.4, max_tokens=2048):
        self.calls.append(messages)
        if self.fail:
            raise LLMError("groq down")
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


class AgentTests(unittest.TestCase):
    def test_memory_off_never_recalls_and_prompt_has_no_history(self):
        mem, llm = FakeMemory(), FakeLLM()
        IncidentAgent(mem, llm).triage("5xx spike", ["log"], memory_on=False)
        self.assertEqual(mem.queries, [])
        self.assertNotIn("INC-101", llm.calls[0][0]["content"])

    def test_memory_on_recalls_and_grounds_prompt(self):
        mem, llm = FakeMemory(), FakeLLM()
        result = IncidentAgent(mem, llm).triage("5xx spike", ["QueuePool limit"], memory_on=True)
        self.assertIn("QueuePool limit", mem.queries[0])
        self.assertIn("INC-101", llm.calls[0][0]["content"])
        self.assertEqual(result.data["confidence"], "high")
        self.assertEqual(len(result.recalled), 1)

    def test_memory_failure_degrades_to_no_memory(self):
        result = IncidentAgent(FakeMemory(fail=True), FakeLLM()).triage("x", ["y"], memory_on=True)
        self.assertTrue(result.warnings)
        self.assertIsNotNone(result.data)

    def test_llm_failure_reaches_the_ui_as_llm_error(self):
        with self.assertRaises(LLMError):
            IncidentAgent(FakeMemory(), FakeLLM(fail=True)).triage("x", ["y"], memory_on=False)

    def test_non_json_answer_is_kept_raw(self):
        result = IncidentAgent(FakeMemory(), FakeLLM(["just prose"])).triage("x", ["y"], memory_on=False)
        self.assertIsNone(result.data)
        self.assertEqual(result.raw, "just prose")

    def test_postmortem_saved_and_failure_reported(self):
        mem = FakeMemory()
        self.assertEqual(IncidentAgent(mem, FakeLLM()).save_postmortem(
            "payments-api", "5xx", "pool", "rollback", "restart", 9, "Rahul"), [])
        self.assertIn("Root cause: pool", mem.saved[0][0])
        errors = IncidentAgent(FakeMemory(fail=True), FakeLLM()).save_postmortem(
            "payments-api", "5xx", "pool", "rollback", "", 9, "Rahul")
        self.assertTrue(errors)


class BenchmarkTests(unittest.TestCase):
    def test_grade_reads_judge_json(self):
        judge = FakeLLM(['{"root_cause_correct": true, "fix_correct": true, "suggested_bad_fix": false, "invented_precedent": true}'])
        v = grade(judge, HELD_OUT[0], {"x": 1}, "")
        # NEW-1 is a recurrence, so a "false precedent" verdict is ignored
        self.assertEqual(v, {"root_cause_correct": True, "fix_correct": True, "suggested_bad_fix": False,
                             "invented_precedent": False})

    def test_run_benchmark_counts_modes_separately(self):
        judge = FakeLLM(['{"root_cause_correct": true, "fix_correct": true, "suggested_bad_fix": false, "invented_precedent": true}'])
        out = run_benchmark(IncidentAgent(FakeMemory(), FakeLLM()), judge, HELD_OUT[:2], progress=lambda _: None)
        self.assertEqual(out["incidents"], 2)
        self.assertEqual(len(out["rows"]), 4)
        self.assertEqual(out["memory_on"]["root_cause_correct"], 2)


class DataTests(unittest.TestCase):
    def test_history_is_well_formed(self):
        ids = [i.id for i in HISTORY]
        self.assertEqual(len(ids), len(set(ids)))
        for inc in HISTORY:
            text = narrative(inc, datetime.now(timezone.utc))
            self.assertIn(inc.id, text)
            self.assertIn("Root cause:", text)

    def test_held_out_recurrences_point_at_real_incidents(self):
        ids = {i.id for i in HISTORY}
        for case in HELD_OUT:
            self.assertTrue(case.recurrence_of == "" or case.recurrence_of in ids)
        self.assertEqual(sum(c.recurrence_of == "" for c in HELD_OUT), 1)  # exactly one new problem

    def test_parse_json_and_memory_block(self):
        self.assertEqual(parse_json('xx {"a": 1} yy'), {"a": 1})
        self.assertIsNone(parse_json("{nope"))
        self.assertIn("(none found)", memory_block([]))


class RepoRuleTests(unittest.TestCase):
    def test_banned_word_never_appears_in_the_repo(self):
        banned = "hack" + "athon"  # built from pieces so this file does not trip its own check
        for path in ROOT.rglob("*"):
            if path.is_file() and ".venv" not in path.parts and ".git" not in path.parts \
                    and path.suffix in {".py", ".md", ".txt", ".example", ".json", ""}:
                self.assertNotIn(banned, path.read_text(errors="ignore").lower(), str(path))


if __name__ == "__main__":
    unittest.main()


class OneShotClientTests(unittest.TestCase):
    def test_each_call_gets_a_fresh_client_that_is_closed(self):
        from dejaops.memory import _OneShotClient

        made = []

        class Fake:
            closed = False

            def recall(self, **kw):
                return kw

            def close(self):
                self.closed = True

        def factory():
            made.append(Fake())
            return made[-1]

        client = _OneShotClient(factory)
        self.assertEqual(client.recall(query="a"), {"query": "a"})
        client.recall(query="b")
        self.assertEqual(len(made), 2)  # a new client per call
        self.assertTrue(all(c.closed for c in made))


class FixRegressionTests(unittest.TestCase):
    def test_no_matches_forces_low_confidence(self):
        reply = '{"summary": "s", "likely_root_cause": "c", "confidence": "high", "matches": [], ' \
                '"first_actions": [], "avoid": [], "needs_human": ""}'
        result = IncidentAgent(FakeMemory(), FakeLLM([reply])).triage("x", ["y"], memory_on=True)
        self.assertEqual(result.data["confidence"], "low")

    def test_matches_keep_model_confidence(self):
        result = IncidentAgent(FakeMemory(), FakeLLM()).triage("x", ["y"], memory_on=True)
        self.assertEqual(result.data["confidence"], "high")

    def test_unicode_dash_ids_are_checked(self):
        from dejaops.benchmark import cited_ids, cites_unknown_incident

        self.assertTrue(cites_unknown_incident({"matches": ["INC‑999 fake"]}))
        self.assertTrue(cites_unknown_incident({"matches": ["INC-999 fake"]}))
        self.assertFalse(cites_unknown_incident({"matches": ["INC‑131 and INC–101"]}))
        self.assertEqual(cited_ids({"a": "INC‑131, INC-101"}), {"INC-131", "INC-101"})

    def test_memory_errors_are_short_and_readable(self):
        from dejaops.memory import explain_memory_error

        class ApiError(Exception):
            def __init__(self, status):
                super().__init__(f"({status})\nReason: x\nHTTP response headers: <lots of headers>")
                self.status = status

        self.assertIn("HINDSIGHT_API_KEY", explain_memory_error(ApiError(401)))
        self.assertIn("HTTP 500", explain_memory_error(ApiError(500)))
        self.assertIn("Could not reach Hindsight", explain_memory_error(ConnectionError("down")))
        self.assertNotIn("headers", explain_memory_error(ApiError(401)))

    def test_one_warning_when_all_memory_fails(self):
        class DeadMemory(FakeMemory):
            def briefing(self, alert, logs):
                raise ConnectionError("down")

        result = IncidentAgent(DeadMemory(fail=True), FakeLLM()).triage("x", ["y"], memory_on=True)
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("unavailable", result.warnings[0])
