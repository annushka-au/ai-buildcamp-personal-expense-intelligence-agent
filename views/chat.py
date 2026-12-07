"""
The Chat page - one of three top-nav destinations defined in app.py's
st.navigation(position="top") router (the others are pages/Dashboard.py
and pages/Ingestion.py). Moved out of app.py so app.py can be a thin
router with no sidebar.

Lets you type a question, see the agent's answer, and expand a panel
showing which tools were called (name, arguments, result) for that
interaction. Every call goes through agent.run_agent_traced, which is
already instrumented with Logfire (logfire.instrument_openai + a
logfire.span("agent_session") around the whole run), so every
interaction run from this app shows up as its own trace in the Logfire
dashboard - no extra monitoring wiring needed here.
"""

import streamlit as st

from agent import list_households, run_agent_traced

st.title("💬 Chat")
st.caption("Ask about your spending. Every question is traced in Logfire.")

col1, col2 = st.columns([2, 1])
with col1:
    households = list_households()
    selected_household = st.selectbox(
        "Household", households, format_func=lambda h: h["name"], key="household"
    )
    household_id = selected_household["id"]
with col2:
    # Same session_state key as pages/Dashboard.py's picker, so a choice
    # made on either page is remembered when you switch between them.
    data_source = st.radio(
        "Data source", ["Demo data", "Real data"], key="data_source", horizontal=True,
    )
    is_real_data = data_source == "Real data"

if is_real_data:
    st.warning("🔴 **REAL DATA** - this household's actual spending, answered locally (never a paid LLM).")
else:
    st.info("🟢 **DEMO DATA** - the seeded synthetic dataset, for testing/presentation.")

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


for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        render_answer(msg["content"])
        if msg["role"] == "assistant":
            render_tool_calls(msg.get("tool_calls"))

prompt = st.chat_input("e.g. Why were my expenses unusually high in September?")

if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        render_answer(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Thinking…"):
            answer, tool_calls = run_agent_traced(prompt, household_id, is_real_data=is_real_data)
        render_answer(answer)
        render_tool_calls(tool_calls)

    st.session_state.messages.append(
        {"role": "assistant", "content": answer, "tool_calls": tool_calls}
    )
