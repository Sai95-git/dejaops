"""All Hindsight calls live here: retain, recall and reflect.

One shared memory bank holds the whole company's incident history ("institutional memory").

    retain   store a past incident or a fresh post-mortem
    recall   find past incidents that look like the alert in front of us
    reflect  let Hindsight reason across ALL incidents and name the patterns
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from hindsight_client import Hindsight

from .incidents import Incident

BANK_MISSION = (
    "I am the incident memory of PayNest, an Indian UPI payments company. I remember every "
    "production incident: the alert, the key log lines, the real root cause, the fix that worked, "
    "the fixes that did not help, how long it took and who fixed it. I help on-call engineers "
    "recognise a repeat failure fast, skip fixes that already failed, and spot risky changes."
)

PATTERN_QUERY = (
    "Across all incidents, what recurring patterns do you see? Cover: the most common root "
    "causes, fixes that reliably work, fixes that reliably fail or waste time, and which kinds "
    "of changes or times (for example Friday evening deploys) tend to cause outages. "
    "Cite incident ids."
)

PATTERN_SCHEMA = {
    "type": "object",
    "properties": {
        "recurring_causes": {"type": "array", "items": {"type": "string"}},
        "fixes_that_work": {"type": "array", "items": {"type": "string"}},
        "fixes_that_fail": {"type": "array", "items": {"type": "string"}},
        "risky_changes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["recurring_causes", "fixes_that_work", "fixes_that_fail", "risky_changes"],
}


def explain_memory_error(exc: Exception) -> str:
    """Turn a Hindsight failure into one short sentence that is safe to show in the UI.

    The SDK's own message dumps HTTP headers and the response body, which is unreadable on screen.
    """
    status = getattr(exc, "status", None)
    if status in (401, 403):
        return "Hindsight rejected the API key. Check HINDSIGHT_API_KEY in your .env file."
    if status == 404:
        return "Hindsight could not find the memory bank. Check HINDSIGHT_BANK_ID, then run python seed.py."
    if status == 429:
        return "Hindsight is rate limiting requests. Wait a moment and try again."
    if isinstance(status, int):
        return f"Hindsight returned an error (HTTP {status}). Try again in a moment."
    if isinstance(exc, (ConnectionError, TimeoutError)) or "connect" in type(exc).__name__.lower():
        return "Could not reach Hindsight. Check HINDSIGHT_BASE_URL and your internet connection."
    return f"Hindsight error ({type(exc).__name__})."


@dataclass
class Memory:
    text: str
    kind: str = "fact"  # world | experience | observation
    when: str = ""


@dataclass
class Patterns:
    text: str
    data: dict | None = None


def narrative(inc: Incident, when: datetime) -> str:
    """Write an incident the way a post-mortem would, so Hindsight can extract clean facts."""
    parts = [
        f"Incident {inc.id} on {when.strftime('%d %b %Y')} ({when.strftime('%A')}), service {inc.service}, "
        f"severity {inc.sev}.",
        f"Alert: {inc.alert}.",
        "Key log lines: " + " | ".join(inc.logs) + ".",
        f"Root cause: {inc.root_cause}",
        f"What fixed it: {inc.worked}",
        f"What did NOT help: {inc.failed}",
        f"Time to resolve: {inc.minutes} minutes. Resolved by {inc.resolver}.",
    ]
    if inc.change:
        parts.append(f"Triggered by: {inc.change}.")
    return " ".join(parts)


class _OneShotClient:
    """A fresh Hindsight client for every call, closed right after.

    The SDK keeps an HTTP session bound to the event loop of the thread that first used it.
    Streamlit runs every click on a different thread, and Band handlers run in worker threads,
    so a long-lived client fails with "Event loop is closed" on the second call.
    """

    def __init__(self, factory):
        self._factory = factory

    def __getattr__(self, name):
        def call(*args, **kwargs):
            client = self._factory()
            try:
                return getattr(client, name)(*args, **kwargs)
            finally:
                client.close()

        return call


class HindsightMemory:
    def __init__(self, base_url: str, api_key: str, bank_id: str = "paynest-ops"):
        self.bank_id = bank_id
        self._client = _OneShotClient(lambda: Hindsight(base_url=base_url, api_key=api_key, timeout=120.0))

    # ---- setup -------------------------------------------------------------------------
    def create_bank(self) -> None:
        self._client.create_bank(
            bank_id=self.bank_id,
            name="PayNest incident memory",
            mission=BANK_MISSION,
            disposition_skepticism=4,
            disposition_empathy=2,
        )

    def delete_bank(self) -> None:
        self._client.delete_bank(self.bank_id)

    # ---- retain ------------------------------------------------------------------------
    def retain_incidents(self, incidents: list[Incident], now: datetime | None = None) -> None:
        """Load past incidents in one batch, each with its real past date."""
        now = now or datetime.now(timezone.utc)
        items = []
        for inc in incidents:
            when = now - timedelta(days=inc.days_ago)
            items.append(
                {
                    "content": narrative(inc, when),
                    "timestamp": when.isoformat(),
                    "context": "Past production incident post-mortem",
                    "document_id": inc.id,  # re-seeding updates instead of duplicating
                    "tags": ["incident", inc.service, *inc.tags],
                }
            )
        self._client.retain_batch(bank_id=self.bank_id, items=items)

    def retain_postmortem(self, text: str, service: str) -> None:
        """Store a fresh post-mortem written after a live incident."""
        self._client.retain(
            bank_id=self.bank_id,
            content=text,
            timestamp=datetime.now(timezone.utc),
            context="Post-mortem of a live incident handled with DejaOps",
            tags=["incident", "live", service],
        )

    # ---- recall ------------------------------------------------------------------------
    def recall(self, query: str, limit: int = 6) -> list[Memory]:
        response = self._client.recall(
            bank_id=self.bank_id, query=query[:2000], max_tokens=1200, budget="mid"
        )
        return [
            Memory(text=r.text, kind=r.type or "fact", when=str(r.occurred_start or r.mentioned_at or "")[:10])
            for r in response.results[:limit]
        ]

    def briefing(self, alert: str, logs: list[str]) -> Memory | None:
        """Hindsight reflect: it searches the whole bank and writes a short briefing on the alert.

        Plain recall returns loose facts. When an alert only shows symptoms, reflect is much better
        at finding the past incident with the same root cause.
        """
        query = (
            "A new production alert has fired. Search the incident history for past incidents that share "
            "its specific root cause (the same failing component and the same mechanism), even if the "
            "service or the wording differs. For each match give the incident id, the root cause, what "
            "fixed it and what failed or wasted time. A loose analogy is NOT a match: 'a change was "
            "deployed', 'a config changed', 'a rollback fixed it' or 'errors went up' on their own do not "
            "make two incidents the same. If no past incident shares the specific root cause, start your "
            "answer with 'NO MATCH' and do not list comparable incidents.\n\n"
            f"ALERT: {alert}\nLOGS:\n" + "\n".join(logs)
        )
        response = self._client.reflect(bank_id=self.bank_id, query=query[:3000], budget="mid", max_tokens=700)
        text = (response.text or "").strip()
        return Memory(text=text, kind="reflect briefing", when="") if text else None

    # ---- reflect -----------------------------------------------------------------------
    def patterns(self) -> Patterns:
        response = self._client.reflect(
            bank_id=self.bank_id,
            query=PATTERN_QUERY,
            budget="mid",
            max_tokens=900,
            response_schema=PATTERN_SCHEMA,
        )
        data = response.structured_output if isinstance(response.structured_output, dict) else None
        return Patterns(text=response.text or "", data=data)
