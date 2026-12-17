"""DejaOps agents for Band: two agents that work together in one Band room.

    python band_agents.py triage    # "DejaOps Triage": recalls past incidents, finds the root cause
    python band_agents.py comms     # "DejaOps Comms": drafts the status update, with a memory-based ETA

In a Band room, a human posts an alert and mentions the Triage agent. Triage answers in the room
and then mentions Comms, which writes the customer status update. When the incident is over, a
human posts "resolved: ..." to Triage, which retains the post-mortem in Hindsight.

Each agent runs as its own process and connects to Band with its own id and key, read from
agent_config.yaml (see agent_config.example.yaml). Needs Python 3.11+ and requirements-band.txt.
"""

import asyncio
import logging
import os
import re
import sys

from dejaops.agent import IncidentAgent
from dejaops.config import ConfigError, load_settings
from dejaops.llm import GroqLLM
from dejaops.memory import HindsightMemory

# Band hands each message to the graph as "[Sender Name]: content".
SENDER = re.compile(r"^\[(?P<sender>[^\]]+)\]:\s*(?P<text>.*)$", re.DOTALL)
RESOLVED = re.compile(r"^\s*resolved\s*:", re.IGNORECASE)

COMMS_SYSTEM = """You are DejaOps Comms at PayNest, an Indian UPI payments company. Given an incident summary,
write two short things:
1. STATUS UPDATE (for customers): 2 to 3 plain sentences. No jargon, no blame, no promises.
2. INTERNAL ETA: one line. Base it on the typical time to resolve in the past incidents given to you,
   and say it is an estimate. If there are no past incidents, say there is no basis for an ETA."""


# ---- pure helpers (tested offline) ---------------------------------------------------------
def split_message(content: str) -> tuple[str, str]:
    """Return (sender, text) from Band's "[Sender]: text" format, without leading @mentions."""
    match = SENDER.match(content.strip())
    sender, text = (match.group("sender"), match.group("text")) if match else ("there", content)
    text = re.sub(r"^\s*(?:@\S+\s*)+", "", text).strip()
    return sender, text


def parse_alert(text: str) -> tuple[str, list[str]]:
    """First line is the alert, the remaining lines are log lines."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return (lines[0] if lines else ""), lines[1:]


def parse_resolved(text: str) -> dict | None:
    """Parse: resolved: <root cause> | fix: <what worked> | failed: <what did not> | minutes: 12"""
    if not RESOLVED.match(text):
        return None
    parts = {}
    for chunk in text.split("|"):
        key, _, value = chunk.partition(":")
        parts[key.strip().lower()] = value.strip()
    if not parts.get("resolved") or not parts.get("fix"):
        return None
    minutes = re.search(r"\d+", parts.get("minutes", ""))
    return {"root_cause": parts["resolved"], "worked": parts["fix"],
            "failed": parts.get("failed", ""), "minutes": int(minutes.group()) if minutes else 15}


def format_triage(result) -> str:
    d = result.data
    if not d:
        return result.raw
    def lines(title, items):
        return [f"{title}:"] + [f"- {i}" for i in items] if items else []
    out = [f"Summary: {d.get('summary', '')}",
           f"Likely root cause ({d.get('confidence', '?')} confidence): {d.get('likely_root_cause', '')}"]
    out += lines("Matches past incidents", d.get("matches"))
    out += lines("First actions", d.get("first_actions"))
    out += lines("Avoid (already failed before)", d.get("avoid"))
    if d.get("needs_human"):
        out.append(f"Needs a human: {d['needs_human']}")
    for w in result.warnings:
        out.append(f"Note: {w}")
    return "\n".join(out)


def handle_triage(agent: IncidentAgent, text: str, comms_mention: str) -> list[tuple[str, str | None]]:
    """Return messages to post, as (content, who_to_mention). who=None means reply to the sender."""
    resolved = parse_resolved(text)
    if resolved:
        errors = agent.save_postmortem("band-room", "Incident handled in the Band room", resolved["root_cause"],
                                       resolved["worked"], resolved["failed"], resolved["minutes"], "On-call engineer")
        if errors:
            return [(errors[0], None)]
        return [("Saved the post-mortem to Hindsight. Next time a similar alert comes in, I will remember this.", None)]
    alert, logs = parse_alert(text)
    if not alert:
        return [("Send the alert on the first line and the key log lines after it. Example:\n"
                 "refunds-api 504s after release\nFATAL: sorry, too many clients already", None)]
    result = agent.triage(alert, logs, memory_on=True)
    d = result.data or {}
    handoff = (f"Please draft the customer status update and an internal ETA. Alert: {alert}. "
               f"Likely root cause: {d.get('likely_root_cause', 'unknown')}. "
               f"Matches: {'; '.join(d.get('matches', []) or ['none'])}.")
    return [(format_triage(result), None), (handoff, comms_mention)]


def handle_comms(agent: IncidentAgent, text: str) -> str:
    try:
        recalled = agent.memory.recall(text, limit=4)
    except Exception as exc:
        recalled = []
        note = f"\n(Memory unavailable, so no ETA basis: {exc})"
    else:
        note = ""
    past = "\n".join(f"- {m.text}" for m in recalled) or "(none)"
    return agent.llm.chat([{"role": "system", "content": COMMS_SYSTEM + f"\n\nPAST INCIDENTS:\n{past}"},
                           {"role": "user", "content": text}], temperature=0.3) + note


# ---- Band wiring -----------------------------------------------------------------------------
def build_graph_factory(handler):
    """handler(text) -> list[(content, mention or None)]. Wraps it in a one-node LangGraph for Band."""
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, MessagesState, StateGraph

    checkpointer = InMemorySaver()

    def graph_factory(band_tools):
        send_message = next(t for t in band_tools if t.name == "band_send_message")

        async def reply(state: MessagesState) -> dict:
            if not state["messages"]:
                return {"messages": []}
            sender, text = split_message(str(state["messages"][-1].content))
            try:
                outputs = await asyncio.to_thread(handler, text)  # blocking Hindsight/Groq calls
            except Exception as exc:  # never leave the room in silence
                outputs = [(f"I hit an error and could not finish: {exc}", None)]
            for content, mention in outputs:
                await send_message.ainvoke({"content": content, "mentions": [mention or sender]})
            return {"messages": []}

        builder = StateGraph(MessagesState)
        builder.add_node("reply", reply)
        builder.add_edge(START, "reply")
        builder.add_edge("reply", END)
        return builder.compile(checkpointer=checkpointer)

    return graph_factory


def make_agent() -> IncidentAgent:
    s = load_settings()
    return IncidentAgent(HindsightMemory(s.hindsight_base_url, s.hindsight_api_key, s.bank_id),
                         GroqLLM(s.groq_api_key, s.groq_model))


async def run(role: str) -> None:
    from band import Agent, configure_logging
    from band.adapters import LangGraphAdapter

    configure_logging(logging.INFO)
    brain = make_agent()
    comms_mention = os.getenv("BAND_COMMS_MENTION", "DejaOps Comms")
    if role == "triage":
        handler = lambda text: handle_triage(brain, text, comms_mention)  # noqa: E731
    else:
        handler = lambda text: [(handle_comms(brain, text), None)]  # noqa: E731
    adapter = LangGraphAdapter(graph_factory=build_graph_factory(handler))
    await Agent.from_config(f"dejaops_{role}", adapter=adapter).run()


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ("triage", "comms"):
        print("Usage: python band_agents.py triage|comms")
        return 1
    try:
        asyncio.run(run(sys.argv[1]))
    except ConfigError as exc:
        print(f"Config error: {exc}")
        return 1
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
