# 🚨 DejaOps: the on-call agent that remembers every outage

When production breaks at 3 AM, the fix usually lives in someone's head: "we saw this in October, it was the connection pool, we rolled back." People forget, go on leave, or quit. So teams re-debug the same failures while every minute of downtime costs money.

DejaOps gives the on-call engineer the company's **incident memory**. It uses **[Hindsight](https://github.com/vectorize-io/hindsight)** to remember every past incident (alert, key log lines, real root cause, the fix that worked, the fixes that did not help, time to resolve), then uses **Groq** to reason over the memory when a new alert arrives.

| Memory OFF | Memory ON |
|---|---|
| ![memory off](docs/screenshots/memory-off.png) | ![memory on](docs/screenshots/memory-on.png) |

*(Add your screenshots to `docs/screenshots/`.)*

## What it does

- **War room:** paste an alert and its log lines. The agent recalls similar past incidents, names the likely root cause, cites the matching incident ids, lists first actions, and lists fixes to **avoid** because they already failed before.
- **Memory ON / OFF toggle:** the same model with the same alert, with and without company memory.
- **Post-mortem loop:** after an incident, save the post-mortem. It is retained and recalled next time, so the agent improves with every incident.
- **Deploy check:** describe a planned change ("Friday 18:15, doubling the worker count"). The agent warns you using past incidents and learned patterns.
- **Learned patterns:** Hindsight `reflect` reasons across all incidents and writes down what keeps happening.
- **Proof tab:** a benchmark on 6 unseen incidents, memory OFF vs ON (see below).

## How Hindsight memory is used

One shared memory bank (`paynest-ops`) holds the company's institutional memory.

| Operation | Where | What for |
|---|---|---|
| **`retain`** | `seed.py` loads 14 past incidents, each with its real past date and the incident id as `document_id`. The app retains a fresh post-mortem after every live incident. | Hindsight extracts facts and entities and links them, so one incident becomes many searchable facts. |
| **`recall`** | Every triage and deploy check queries with the alert text plus log lines. | Finds past incidents with the same root cause even when the wording differs (`QueuePool limit reached` vs `too many clients already`). |
| **`reflect`** | The "Learned patterns" tab | Returns structured patterns across all incidents: recurring causes, fixes that work, fixes that fail, risky changes. These patterns also feed the deploy check. |

The prompt tells the model to cite only incident ids that appear in the recalled memory, to put previously failed fixes under "avoid", and to say "no precedent" with low confidence when nothing matches.

## Architecture

```
 alert + logs ──▶ Streamlit (app.py) ──▶ IncidentAgent (dejaops/agent.py)
                                              │ recall(alert + logs)        ┌──────────────────┐
                                              ├────────────────────────────▶│ Hindsight Cloud  │
                                              │◀──── similar incidents ─────│ paynest-ops bank │
                                              │ reflect() → patterns        │ retain/recall/   │
                                              │ retain(post-mortem)         │ reflect          │
                                              ▼                             └──────────────────┘
                                         Groq LLM (dejaops/llm.py, retries + clear errors)
```

| File | Job |
|---|---|
| `app.py` | Streamlit UI: war room, deploy check, patterns, proof |
| `dejaops/agent.py` | triage, deploy check, post-mortem |
| `dejaops/memory.py` | all Hindsight calls in one place |
| `dejaops/llm.py` | Groq wrapper: retries, readable errors |
| `dejaops/incidents.py` | the made-up company history and the unseen test incidents |
| `dejaops/benchmark.py`, `benchmark.py` | memory OFF vs ON measurement |
| `seed.py` | loads the history into Hindsight |
| `band_agents.py` | the Triage and Comms agents for a Band room |
| `tests/` | offline tests with a fake memory and a fake model |

## The data is synthetic

PayNest is a fictional UPI payments company. The 14 history incidents and 6 test incidents are made up (connection pool exhaustion, expired TLS certificates, full disks, SMS rate limits, Kafka poison messages, partner-bank throttling, a bad fraud model). The 6 test incidents are never retained into memory.

## Does memory help? The benchmark

```bash
python seed.py
python benchmark.py
```

It runs the 6 unseen incidents twice (memory OFF, memory ON) and a grader model compares each answer with the known root cause and the fix that worked last time. The alerts show symptoms only, as real alerts often do. Five are recurrences of an earlier root cause on a different service with different wording. One is genuinely new, to check that memory does not make the agent invent a precedent. A separate check done by code (not the grader) counts answers that cite an incident id that does not exist. It saves `results.json`, which the **Proof** tab shows.

**Results** (one live run, `qwen/qwen3.8-27b` on Groq, Hindsight Cloud, 14 retained incidents; synthetic data):

| | Memory OFF | Memory ON |
|---|---|---|
| Root cause found | 2 / 6 | 5 / 6 |
| Proposed the fix that worked last time | 1 / 6 | 4 / 6 |
| Recommended a known time-wasting fix | 1 / 6 | 0 / 6 |
| False precedent claimed (genuinely new case) | 0 / 1 | 0 / 1 |
| Cited an incident id that does not exist | 0 / 6 | 0 / 6 |

Read this with care:
- Six incidents is a small sample, it is one run, and the model is not deterministic. Treat it as a demonstration, not a statistic. Run `python benchmark.py` to get your own numbers.
- The grader is a model too. `results.json` keeps every answer so you can check its verdicts yourself.
- The "fix that worked" count includes the genuinely new case (the model guessed rollback correctly with or without memory), so on the five recurrences it is 0 / 5 vs 3 / 5.
- The first version of this benchmark put the cause in the logs ("certificate has expired"), and the model scored 6 / 6 without any memory. That test could not show anything, so I made the alerts symptom-only. I changed the cases once, after seeing that result, and the numbers above are from the changed cases.
- An end-to-end test found that, on the genuinely new case, memory ON sometimes claimed a false precedent by loose analogy ("a config change, fixed by rollback"). The triage rules now count a past incident as a match only when it shares the specific root cause, and an answer with no match is always low confidence. The numbers above are from after that change.
- Two recurrences still missed with memory ON:
  - NEW-1: the agent found the pool exhaustion and cited INC-131, but proposed the query timeout from INC-176 instead of the pgbouncer fix, so the grader marked it wrong.
  - NEW-2: the agent guessed the expired certificate but cited no past incident, so it did not reuse the certbot fix from INC-112. Retrieval and matching are not perfect.
- An earlier run with `openai/gpt-oss-120b`, before the stricter matching rule, scored the same totals (5 / 6 root cause, 4 / 6 fix with memory ON).
- When memory is ON, triage uses both `recall` (loose facts) and `reflect` (a short briefing written by searching the whole bank). With `recall` alone, alerts that only show symptoms often missed the right incident.

Limits: 6 incidents is a small sample, the data is synthetic, and an LLM grades the answers. Treat it as a demonstration of the effect, not a statistic.

## Setup

Needs Python 3.10+ (3.11+ for the optional Band agents) and two keys.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
```

1. **Groq** key: https://console.groq.com/keys
2. **Hindsight Cloud** key: https://ui.hindsight.vectorize.io, then **Connect**, then **Create API Key**
3. Put both in `.env` (git-ignored; never commit it).

```bash
python seed.py          # load the incident history (about a minute)
python benchmark.py     # optional: measure memory OFF vs ON
streamlit run app.py    # open http://localhost:8501
```

```bash
python seed.py --reset                    # wipe saved post-mortems and start clean
python -m unittest discover -s tests -t . -v   # offline tests
```

## Band: a multi-agent war room

The same brain also runs as two agents in a [Band](https://www.band.ai) room, where humans and agents work together and mention each other.

| Agent | Job | Memory use |
|---|---|---|
| **DejaOps Triage** | Takes an alert (first line) and log lines (the rest), replies with root cause, first actions and fixes to avoid, then **mentions Comms** | `recall` past incidents. A message starting `resolved: <cause> \| fix: <what worked> \| failed: <what did not> \| minutes: 12` is **retained** as a post-mortem |
| **DejaOps Comms** | Drafts the customer status update and an internal ETA | `recall` similar incidents and base the ETA on their real time to resolve |

Setup (Python 3.11+):

```bash
pip install -r requirements-band.txt
cp agent_config.example.yaml agent_config.yaml   # then fill in the two agents' id and key
```

1. In the Band web app (app.band.ai) open **Agents**, then **Connect remote agent**. Create `DejaOps Triage` and `DejaOps Comms`. Copy each ID and API key into `agent_config.yaml` (git-ignored) under `dejaops_triage` and `dejaops_comms`.
2. Start each agent in its own terminal: `python band_agents.py triage` and `python band_agents.py comms`.
3. Create a room with both agents, then post a message that mentions Triage, for example:

```
@DejaOps Triage refunds-api 504s after today's release
psycopg2.OperationalError: FATAL: sorry, too many clients already
```

Status: the message parsing, both handlers and the LangGraph node are covered by offline tests against the real SDK (`tests/test_band.py`). I could not test the live connection to Band from the build environment. If Triage's mention of Comms does not resolve, set `BAND_COMMS_MENTION` in `.env` to the Comms agent's handle.

## 2-minute demo

1. Open the **Side by side** tab, pick the `refunds-api` alert and press Compare: the left column has no memory, the right column recalls the past incidents. (This is the best view to screen-record.)
2. Or do it step by step in the War room: pick the `refunds-api` sample alert with Memory **OFF** and run triage. You get a generic checklist (restart, scale up).
3. Turn Memory **ON** and run it again. It says this matches INC-131 and INC-101, rolls back, and marks "restart pods" and "add replicas" as fixes to avoid.
4. Pick `fraud-service`, the genuinely new incident. It reports no precedent and low confidence.
5. Open **Deploy check** and press Check risk on the Friday evening change.
6. Open **Learned patterns** and press Reflect.
7. Open **Proof** for the OFF vs ON numbers.

## Notes

- All services are simulated. The agent has no access to real infrastructure and only recommends actions for a human to approve.
- Memory failures never crash a run: the agent falls back to no memory and shows a warning. Groq errors are retried with back-off, then shown as a clear message.
