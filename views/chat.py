"""
The Ask page - one of three top-nav destinations defined in app.py's
st.navigation(position="top") router (the others are pages/Dashboard.py
and pages/Ingestion.py). Moved out of app.py so app.py can be a thin
router with no sidebar.

The household and data-source choice is rendered once, in app.py's shared
header (not duplicated here) - this page reads household_id/is_real_data
from st.session_state, same as Dashboard.py and Ingestion.py do.

Lets you type a question, see the agent's answer, and expand a panel
showing which tools were called (name, arguments, result) for that
interaction. Every call goes through agent.run_agent_traced, which is
already instrumented with Logfire (logfire.instrument_openai + a
logfire.span("agent_session") around the whole run), so every
interaction run from this app shows up as its own trace in the Logfire
dashboard - no extra monitoring wiring needed here.
"""

import json

import logfire
import streamlit as st

from agent import run_agent_traced

household_id = st.session_state["household"]["id"]
is_real_data = st.session_state["data_source"] == "Real data"

st.title("Ask AI")
st.caption(
    "A conversation with an AI about your spending, in plain language. Every question is traced in Logfire."
    + (" Answered locally - never a paid LLM." if is_real_data else " Answered over the demo dataset.")
)

if "messages" not in st.session_state:
    st.session_state.messages = []
if (
    st.session_state.get("messages_household") != household_id
    or st.session_state.get("messages_is_real_data") != is_real_data
):
    # Switching households OR data source starts a fresh chat - neither
    # picker should ever let a leftover conversation imply the wrong
    # household's or the wrong data source's answers.
    st.session_state.messages = []
    st.session_state.messages_household = household_id
    st.session_state.messages_is_real_data = is_real_data


def render_answer(text):
    # Streamlit's markdown renders "$...$" as LaTeX math. Dollar amounts
    # like "$648.00 ... $389.00" otherwise get swallowed into a garbled
    # math span, so escape literal dollar signs before rendering.
    st.markdown(text.replace("$", "\\$"))


def render_tool_calls(tool_calls):
    if not tool_calls:
        return
    names = ", ".join(tc["name"] for tc in tool_calls)
    with st.expander(f"🔧 Tools called: {names}"):
        for tc in tool_calls:
            st.markdown(f"**{tc['name']}**")
            st.json({"args": tc["args"], "result": tc["result"]})


def render_feedback(idx, msg):
    # Logged into the SAME trace as the question that produced this answer
    # (logfire.attach_context re-enters the "chat_message" span captured
    # when the answer was generated, rather than starting a fresh one) -
    # see "Monitoring" below for how this feeds the eval pipeline.
    ctx = msg.get("logfire_context")
    if ctx is None:
        return
    # tool_calls is logged as a JSON string, not a nested object - Logfire
    # attributes are flat; a nested list of dicts would otherwise render as
    # an opaque blob in the dashboard and isn't reliably query-able back out.
    tool_calls_json = json.dumps(msg.get("tool_calls") or [], default=str)
    col1, col2 = st.columns(2)
    if col1.button("👍", key=f"upvote_{idx}"):
        with logfire.attach_context(ctx):
            logfire.info(
                "user_feedback", feedback=1, question=msg["question"], answer=msg["content"],
                tool_calls=tool_calls_json, household_id=household_id, is_real_data=is_real_data,
            )
        st.toast("Thanks for the feedback!", icon="👍")
    if col2.button("👎", key=f"downvote_{idx}"):
        with logfire.attach_context(ctx):
            logfire.info(
                "user_feedback", feedback=-1, question=msg["question"], answer=msg["content"],
                tool_calls=tool_calls_json, household_id=household_id, is_real_data=is_real_data,
            )
        st.toast("Thanks for the feedback - this gets flagged for review.", icon="👎")


for idx, msg in enumerate(st.session_state.messages):
    with st.chat_message(msg["role"]):
        render_answer(msg["content"])
        if msg["role"] == "assistant":
            render_tool_calls(msg.get("tool_calls"))
            render_feedback(idx, msg)

prompt = st.chat_input("e.g. Why were my expenses unusually high in September?")

if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        render_answer(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Thinking…"):
            with logfire.span("chat_message", question=prompt):
                logfire_context = logfire.get_context()
                answer, tool_calls = run_agent_traced(prompt, household_id, is_real_data=is_real_data)
        render_answer(answer)
        render_tool_calls(tool_calls)

    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": answer,
            "tool_calls": tool_calls,
            "question": prompt,
            "logfire_context": logfire_context,
        }
    )
    st.rerun()  # re-render through the history loop above, so feedback buttons appear immediately
