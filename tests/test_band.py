"""Offline tests for the Band agents: parsing, handlers, and the real LangGraph node with a fake send tool."""

import importlib.util
import unittest

import band_agents as ba
from dejaops.agent import IncidentAgent
from dejaops.memory import Memory
from tests.test_dejaops import ANSWER, FakeLLM, FakeMemory


class ParsingTests(unittest.TestCase):
    def test_split_message_strips_sender_and_mentions(self):
        sender, text = ba.split_message("[Priya Rao]: @dejaops_triage refunds 504s\nFATAL: too many clients")
        self.assertEqual(sender, "Priya Rao")
        self.assertEqual(text, "refunds 504s\nFATAL: too many clients")

    def test_split_message_without_sender(self):
        self.assertEqual(ba.split_message("hello"), ("there", "hello"))

    def test_parse_alert(self):
        self.assertEqual(ba.parse_alert("alert one\nlog a\n\nlog b"), ("alert one", ["log a", "log b"]))
        self.assertEqual(ba.parse_alert(""), ("", []))

    def test_parse_resolved(self):
        r = ba.parse_resolved("resolved: pool exhausted | fix: rollback | failed: restart | minutes: 12")
        self.assertEqual(r, {"root_cause": "pool exhausted", "worked": "rollback", "failed": "restart", "minutes": 12})
        self.assertIsNone(ba.parse_resolved("resolved: only a cause"))
        self.assertIsNone(ba.parse_resolved("refunds 504s"))


class HandlerTests(unittest.TestCase):
    def test_triage_replies_then_hands_off_to_comms(self):
        agent = IncidentAgent(FakeMemory(), FakeLLM())
        out = ba.handle_triage(agent, "refunds 504s\nFATAL: too many clients", "DejaOps Comms")
        self.assertIn("db pool exhausted", out[0][0])
        self.assertIsNone(out[0][1])
        self.assertEqual(out[1][1], "DejaOps Comms")
        self.assertIn("draft the customer status update", out[1][0])

    def test_empty_message_gets_usage_help(self):
        out = ba.handle_triage(IncidentAgent(FakeMemory(), FakeLLM()), "", "DejaOps Comms")
        self.assertIn("first line", out[0][0])

    def test_resolved_saves_postmortem(self):
        mem = FakeMemory()
        out = ba.handle_triage(IncidentAgent(mem, FakeLLM()),
                               "resolved: pool | fix: rollback | minutes: 9", "DejaOps Comms")
        self.assertIn("Saved", out[0][0])
        self.assertIn("Root cause: pool", mem.saved[0][0])

    def test_comms_uses_recalled_incidents_and_survives_memory_failure(self):
        llm = FakeLLM(["STATUS UPDATE: we are fixing it."])
        text = ba.handle_comms(IncidentAgent(FakeMemory(), llm), "draft update")
        self.assertIn("INC-101", llm.calls[0][0]["content"])
        self.assertIn("STATUS UPDATE", text)
        down = ba.handle_comms(IncidentAgent(FakeMemory(fail=True), FakeLLM(["ok"])), "draft update")
        self.assertIn("Memory unavailable", down)


@unittest.skipUnless(importlib.util.find_spec("langgraph"), "langgraph not installed")
class GraphTests(unittest.IsolatedAsyncioTestCase):
    async def test_node_sends_replies_and_survives_handler_errors(self):
        from langchain_core.messages import HumanMessage

        sent = []

        class FakeSend:
            name = "band_send_message"

            async def ainvoke(self, args):
                sent.append(args)

        def boom(text):
            raise RuntimeError("hindsight down")

        for handler, expect in ((lambda t: [("hello", None), ("hand off", "DejaOps Comms")], "hello"),
                                (boom, "I hit an error")):
            sent.clear()
            graph = ba.build_graph_factory(handler)([FakeSend()])
            await graph.ainvoke({"messages": [HumanMessage("[Priya]: @bot some alert")]},
                                config={"configurable": {"thread_id": expect}})
            self.assertIn(expect, sent[0]["content"])
            self.assertEqual(sent[0]["mentions"], ["Priya"])
        # the first handler also hands off to the Comms agent
        graph = ba.build_graph_factory(lambda t: [("a", None), ("b", "DejaOps Comms")])([FakeSend()])
        sent.clear()
        await graph.ainvoke({"messages": [HumanMessage("[Priya]: x")]}, config={"configurable": {"thread_id": "z"}})
        self.assertEqual([m["mentions"] for m in sent], [["Priya"], ["DejaOps Comms"]])


if __name__ == "__main__":
    unittest.main()
