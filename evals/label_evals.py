# Run from the project root: uv run streamlit run evals/label_evals.py
#
# Labeling tool for evals/results.json, adapted from the course's
# documentation-agent/evals/manual/app.py. Shows each question, the agent's
# full answer, and its tool-call trace (the "retrieved context" - what it
# actually searched/queried and what came back), lets you label it good/bad
# with one click, pick a failure category for bad ones, and saves to
# evals/results_labeled.json after every click so nothing is lost.

import streamlit as st
import json
import os

RESULTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results.json")
LABELED_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results_labeled.json")

FAILURE_CATEGORIES = ["hallucination", "wrong-scope", "incomplete", "incorrect-details", "other"]


def load_data(path):
    with open(path) as f:
        return json.load(f)


def save_data(data, path):
    with open(path, "w") as f:
        json.dump(data, f, indent=2, default=str)


def find_next_unlabelled(data, start_index):
    n = len(data)
    for offset in range(1, n + 1):
        i = (start_index + offset) % n
        if data[i].get("label") is None:
            return i
    return None


st.set_page_config(layout="wide", page_title="Expense Agent Eval Labeling")

# ── Load data (resume from results_labeled.json if it exists) ──────────────
if "data" not in st.session_state:
    if os.path.exists(LABELED_PATH):
        st.session_state.data = load_data(LABELED_PATH)
    else:
        st.session_state.data = load_data(RESULTS_PATH)
        for item in st.session_state.data:
            item.setdefault("label", None)
            item.setdefault("failure_category", None)
            item.setdefault("comments", "")

    first_unlabelled = next(
        (i for i, item in enumerate(st.session_state.data) if item.get("label") is None), 0
    )
    st.session_state.current_index = first_unlabelled

data = st.session_state.data

# ── Sidebar: navigation + progress ──────────────────────────────────────────
st.sidebar.header("Navigation")
selection = st.sidebar.selectbox(
    "Jump to scenario",
    range(len(data)),
    index=st.session_state.current_index,
    format_func=lambda i: (
        f"{'good' if data[i].get('label') == 'good' else 'bad' if data[i].get('label') == 'bad' else '...'} "
        f"[{i + 1}] {data[i]['question'][:45]}"
    ),
)
if selection != st.session_state.current_index:
    st.session_state.current_index = selection
    st.rerun()

labeled_count = sum(1 for item in data if item.get("label") is not None)
st.sidebar.progress(labeled_count / len(data))
st.sidebar.text(f"Labeled: {labeled_count} / {len(data)}")

if labeled_count == len(data):
    st.success("Everything is labeled.")

st.sidebar.divider()
if st.sidebar.button("Reset all labels (caution)"):
    if os.path.exists(LABELED_PATH):
        os.remove(LABELED_PATH)
    del st.session_state["data"]
    st.rerun()

# ── Main item view ──────────────────────────────────────────────────────────
item = data[st.session_state.current_index]

st.title(f"Scenario {st.session_state.current_index + 1} / {len(data)}")
st.caption(f"category: {item['category']}  |  type: {item['type']}  |  {item['execution_time']}s")

st.subheader("Question")
st.chat_message("user").write(item["question"])

st.subheader("Agent's answer")
st.chat_message("assistant").write(item.get("output", "No answer."))

st.subheader("Retrieved context (tool calls)")
tool_calls = item.get("tool_calls", [])
if not tool_calls:
    st.info("The agent didn't call any tools for this one.")
else:
    with st.expander(f"View {len(tool_calls)} tool call(s)", expanded=True):
        for i, tool in enumerate(tool_calls):
            st.markdown(f"**{i + 1}. `{tool['name']}`**")
            st.code(json.dumps(tool["args"], indent=2), language="json")
            st.markdown("Result:")
            st.code(json.dumps(tool["result"], indent=2, default=str), language="json")

st.divider()

# ── Labeling decision ───────────────────────────────────────────────────────
st.subheader("Labeling decision")

current_label = item.get("label")
label_options = ["Not labeled", "Good", "Bad"]
default_idx = {"good": 1, "bad": 2}.get(current_label, 0)

decision = st.radio(
    "Is this response good or bad?",
    label_options,
    index=default_idx,
    key=f"radio_{st.session_state.current_index}",
    horizontal=True,
)

failure_category = None
if decision == "Bad":
    current_category = item.get("failure_category")
    cat_idx = FAILURE_CATEGORIES.index(current_category) if current_category in FAILURE_CATEGORIES else 0
    failure_category = st.selectbox(
        "Failure category",
        FAILURE_CATEGORIES,
        index=cat_idx,
        key=f"category_{st.session_state.current_index}",
    )

comments = st.text_area(
    "Comments (optional)",
    value=item.get("comments", ""),
    height=80,
    key=f"comments_{st.session_state.current_index}",
)

if st.button("Save & Next", type="primary"):
    if decision == "Good":
        item["label"] = "good"
        item["failure_category"] = None
    elif decision == "Bad":
        item["label"] = "bad"
        item["failure_category"] = failure_category
    else:
        item["label"] = None
        item["failure_category"] = None
    item["comments"] = comments

    save_data(data, LABELED_PATH)

    next_idx = find_next_unlabelled(data, st.session_state.current_index)
    if next_idx is not None:
        st.session_state.current_index = next_idx
    st.rerun()
