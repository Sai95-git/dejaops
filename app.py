"""DejaOps war room (Streamlit): triage an alert, check a deploy, save a post-mortem, see the proof."""

import json
import os

import streamlit as st

from dejaops.agent import IncidentAgent
from dejaops.config import ConfigError, load_settings
from dejaops.incidents import HELD_OUT
from dejaops.llm import GroqLLM, LLMError
from dejaops.memory import HindsightMemory, explain_memory_error

st.set_page_config(page_title="DejaOps", page_icon="🚨", layout="wide")
# Static styling only (no user data goes into this block): bigger text reads better in a screen recording.
st.markdown("<style>html{font-size:17px}.block-container{padding-top:2rem}</style>", unsafe_allow_html=True)


@st.cache_resource
def get_agent() -> IncidentAgent:
    s = load_settings()
    return IncidentAgent(HindsightMemory(s.hindsight_base_url, s.hindsight_api_key, s.bank_id),
                         GroqLLM(s.groq_api_key, s.groq_model))


try:
    agent = get_agent()
except ConfigError as exc:
    st.error(str(exc))
    st.stop()

with st.sidebar:
    st.title("🚨 DejaOps")
    st.caption("The on-call agent that remembers every outage. PayNest war room.")
    memory_on = st.toggle("🧠 Memory ON", value=True,
                          help="OFF: the agent sees only the alert and logs. Nothing is recalled.")
    st.caption("Memory ON: recalls similar past incidents from Hindsight." if memory_on
               else "Memory OFF: a generic first-responder with no company history.")


def show_memories(memories, empty="No past incidents recalled."):
    if not memories:
        st.caption(empty)
    for m in memories:
        st.markdown(f"`{m.kind}` {m.when}  \n{m.text}")


def bullets(title, items):
    if items:
        st.markdown(f"**{title}**\n" + "\n".join(f"- {x}" for x in items))


def render_triage(res):
    """Show one triage answer (used by the side-by-side view)."""
    for w in res.warnings:
        st.warning(w)
    d = res.data
    if not d:
        st.write(res.raw)
        return
    st.markdown(f"**{d.get('summary', '')}**")
    st.markdown(f"**Likely root cause** ({d.get('confidence', '?')} confidence): {d.get('likely_root_cause', '')}")
    bullets("Matches past incidents", d.get("matches"))
    bullets("First actions", d.get("first_actions"))
    bullets("Avoid (already failed before)", d.get("avoid"))


tab_room, tab_compare, tab_deploy, tab_memory, tab_proof = st.tabs(
    ["🚨 War room", "⚖️ Side by side", "🚦 Deploy check", "🧠 Learned patterns", "📊 Proof"])

# ---- war room --------------------------------------------------------------------------
with tab_room:
    samples = {f"{c.service}: {c.alert}": c for c in HELD_OUT}
    choice = st.selectbox("Load a sample alert (new incidents the agent has never seen)", list(samples))
    case = samples[choice]
    alert = st.text_input("Alert", value=case.alert, key=f"alert-{case.id}")
    logs = st.text_area("Key log lines", value="\n".join(case.logs), height=110, key=f"logs-{case.id}")
    left, right = st.columns([3, 2], gap="large")

    if st.button("🔎 Run triage", type="primary"):
        with st.spinner("Recalling past incidents and reasoning…"):
            try:
                st.session_state["triage"] = agent.triage(alert, [l for l in logs.splitlines() if l.strip()],
                                                          memory_on)
                st.session_state["triage_case"] = case
            except LLMError as exc:
                st.session_state.pop("triage", None)
                st.error(str(exc))

    res = st.session_state.get("triage")
    with left:
        if res:
            for w in res.warnings:
                st.warning(w)
            d = res.data
            if d:
                st.markdown(f"#### 🤖 Triage agent: _{d.get('summary', '')}_")
                st.markdown(f"**Likely root cause** ({d.get('confidence', '?')} confidence): "
                            f"{d.get('likely_root_cause', '')}")
                bullets("Matches past incidents", d.get("matches"))
                bullets("First actions", d.get("first_actions"))
                bullets("Avoid (known to waste time)", d.get("avoid"))
                if d.get("needs_human"):
                    st.info(f"👤 Needs a human: {d['needs_human']}")
            else:
                st.write(res.raw)

            st.divider()
            st.markdown("##### ✅ Incident resolved? Save the post-mortem so the next on-call remembers.")
            with st.form("postmortem"):
                root = st.text_input("Root cause", value=(d or {}).get("likely_root_cause", ""))
                worked = st.text_input("What fixed it")
                failed = st.text_input("What did NOT help")
                c1, c2 = st.columns(2)
                minutes = c1.number_input("Minutes to resolve", 1, 600, 15)
                who = c2.text_input("Resolved by", value="On-call engineer")
                if st.form_submit_button("💾 Save to memory (Hindsight retain)", disabled=not memory_on):
                    if not (root and worked):
                        st.error("Root cause and what fixed it are required.")
                    else:
                        errs = agent.save_postmortem(
                            st.session_state["triage_case"].service, alert, root, worked, failed,
                            int(minutes), who)
                        for e in errs:
                            st.error(e)
                        if not errs:
                            st.success("Saved. Hindsight will recall this next time something similar happens.")
            if not memory_on:
                st.caption("Turn Memory ON in the sidebar to save post-mortems.")
        else:
            st.info("Pick a sample alert and press Run triage. Then flip Memory OFF and run it again.")
    with right:
        st.subheader("🧠 What I remember")
        if not memory_on:
            st.info("Memory is OFF. Nothing recalled.")
        elif res:
            show_memories(res.recalled, "Hindsight found no similar incidents (no precedent).")
        else:
            st.caption("Recalled incidents will appear here.")

# ---- side by side (made for screen recording) -------------------------------------------
with tab_compare:
    st.write("One click, same alert, same model. **Left: no memory. Right: with Hindsight memory.**")
    pick = st.selectbox("Alert", list(samples), key="compare-pick")
    c = samples[pick]
    st.code(c.alert + "\n" + "\n".join(c.logs), language="text")
    if st.button("⚖️ Compare memory OFF vs ON", type="primary"):
        off_col, on_col = st.columns(2, gap="large")
        with off_col:
            st.subheader("🧊 Memory OFF")
            with st.spinner("Thinking without memory…"):
                try:
                    render_triage(agent.triage(c.alert, c.logs, memory_on=False))
                except LLMError as exc:
                    st.error(str(exc))
        with on_col:
            st.subheader("🧠 Memory ON")
            with st.spinner("Recalling past incidents…"):
                try:
                    on = agent.triage(c.alert, c.logs, memory_on=True)
                    render_triage(on)
                    with st.expander(f"What Hindsight recalled ({len(on.recalled)})"):
                        show_memories(on.recalled, "No similar incident found (no precedent).")
                except LLMError as exc:
                    st.error(str(exc))

# ---- deploy check ----------------------------------------------------------------------
with tab_deploy:
    st.write("Describe a change you are about to ship. DejaOps checks it against company history.")
    change = st.text_area("Planned change",
                          value="Deploying payments-api v3.2.0 on Friday 18:15. It raises the worker count "
                                "from 48 to 96 and adds a new reconciliation endpoint.")
    if st.button("🚦 Check risk"):
        with st.spinner("Checking history…"):
            try:
                pats = st.session_state.get("patterns") if memory_on else None
                out = agent.deploy_check(change, memory_on, pats)
                for w in out.warnings:
                    st.warning(w)
                d = out.data
                if d:
                    badge = {"low": "🟢", "medium": "🟠", "high": "🔴"}.get(str(d.get("risk")).lower(), "⚪")
                    st.markdown(f"### {badge} Risk: {d.get('risk', '?')}")
                    bullets("Why", d.get("reasons"))
                    bullets("Similar past incidents", d.get("similar_incidents"))
                    st.success(d.get("recommendation", ""))
                else:
                    st.write(out.raw)
            except LLMError as exc:
                st.error(str(exc))

# ---- learned patterns ------------------------------------------------------------------
with tab_memory:
    st.write("Hindsight `reflect` reasons across every incident and writes down what keeps happening.")
    if not memory_on:
        st.info("Memory is OFF.")
    else:
        if st.button("🔄 Reflect on all incidents"):
            with st.spinner("Reflecting…"):
                try:
                    st.session_state["patterns"] = agent.memory.patterns()
                except Exception as exc:
                    st.error(f"Could not reflect. {explain_memory_error(exc)}")
        p = st.session_state.get("patterns")
        if p and p.data:
            bullets("Recurring root causes", p.data.get("recurring_causes"))
            bullets("Fixes that work", p.data.get("fixes_that_work"))
            bullets("Fixes that fail or waste time", p.data.get("fixes_that_fail"))
            bullets("Risky changes", p.data.get("risky_changes"))
        elif p:
            st.write(p.text)

# ---- proof -----------------------------------------------------------------------------
with tab_proof:
    st.write("Same 6 unseen incidents, same model. The only difference: memory OFF vs ON. "
             "Synthetic incidents; numbers come from `python benchmark.py`.")
    if not os.path.exists("results.json"):
        st.info("No results yet. Run `python benchmark.py`, then refresh this page.")
    else:
        with open("results.json") as f:
            r = json.load(f)
        n = r["incidents"]
        c0, c1, c2, c3 = st.columns(4)
        c0.metric("Right fix proposed", f"{r['memory_on']['fix_correct']}/{n}",
                  f"{r['memory_on']['fix_correct'] - r['memory_off']['fix_correct']:+d} vs memory OFF")
        c1.metric("Root cause found", f"{r['memory_on']['root_cause_correct']}/{n}",
                  f"{r['memory_on']['root_cause_correct'] - r['memory_off']['root_cause_correct']:+d} vs memory OFF")
        c2.metric("Suggested a known-bad fix", f"{r['memory_on']['suggested_bad_fix']}/{n}",
                  f"{r['memory_on']['suggested_bad_fix'] - r['memory_off']['suggested_bad_fix']:+d} vs memory OFF",
                  delta_color="inverse")
        c3.metric("Invented a false precedent", f"{r['memory_on']['invented_precedent']}/{n}",
                  f"{r['memory_on']['invented_precedent'] - r['memory_off']['invented_precedent']:+d} vs memory OFF",
                  delta_color="inverse")
        import pandas as pd

        chart = pd.DataFrame(
            {"Memory OFF": [r["memory_off"]["root_cause_correct"], r["memory_off"]["fix_correct"]],
             "Memory ON": [r["memory_on"]["root_cause_correct"], r["memory_on"]["fix_correct"]]},
            index=["Root cause found", "Right fix proposed"])
        st.bar_chart(chart, stack=False)
        st.caption(f"Chart: out of {n} unseen incidents. Memory OFF vs ON, side by side.")
        with st.expander("Every answer"):
            st.dataframe(r["rows"])
