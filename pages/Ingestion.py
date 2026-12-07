"""
Ingestion monitoring - one of the pages behind app.py's shared sidebar.
Shows the audit trail of every bank-statement CSV dropped into
data/stage/bank_statements/{real,synthetic}/ for this household: when it
arrived, how long processing took, whether it succeeded or failed, and
which table (expenses vs real_expenses) its data landed in - see
ingest.py's list_staged_files and README's "Local-only processing for
real bank data".

Also lets you trigger a run directly from the UI (ingest.run_ingestion),
so dropping a real bank CSV into data/stage/bank_statements/real/ and
checking it got processed never requires the command line.
"""

import pandas as pd
import streamlit as st

from db.clear_database import TABLES, clear_database
from db.seed_expenses import reset_and_seed
from ingest import list_staged_files, run_ingestion

st.title("Imports")
st.caption(
    "Audit trail for files dropped into data/stage/ - arrival, processing time, "
    "result, and which table the data was written to."
)

# Household/data-source are picked once in app.py's shared sidebar, not
# duplicated here.
household_id = st.session_state["household"]["id"]
is_real_data = st.session_state["data_source"] == "Real data"

st.info(
    "Drop a real bank CSV into **data/stage/bank_statements/real/** (always "
    "processed locally, never a paid LLM) or a test/demo one into "
    "**data/stage/bank_statements/synthetic/** (cloud LLM), then run below. "
    "Running processes both at once - the table below only shows "
    f"**{'real' if is_real_data else 'demo'}** files, matching the "
    "Demo/Real switch."
)

if st.button("▶ Run ingestion now", type="primary"):
    with st.spinner("Scanning stage folders and processing any waiting files…"):
        run_ingestion(household_id)
    st.rerun()

rows = list_staged_files(household_id, is_real_data=is_real_data)

if not rows:
    st.info("No files have been staged for this household yet.")
else:
    RESULT_BADGE = {
        "success": "✅ Success",
        "duplicate": "🔁 Duplicate",
        "needs_human_review": "⚠️ Needs review",
        "failed": "❌ Failed",
    }
    DESTINATION_LABEL = {
        "expenses": "expenses (demo)",
        "real_expenses": "real_expenses (real)",
    }

    def _duration(r):
        if not r["processing_started_at"] or not r["processing_ended_at"]:
            return None
        return (r["processing_ended_at"] - r["processing_started_at"]).total_seconds()

    table = pd.DataFrame([
        {
            "Document": r["file_name"],
            "Source": r["source_type"],
            "Arrived": r["arrived_at"],
            "Status": r["status"],
            "Result": RESULT_BADGE.get(r["result"], r["result"] or "—"),
            "Processing time (s)": _duration(r),
            "Written at": r["processing_ended_at"],
            "Written to": DESTINATION_LABEL.get(r["destination_table"], r["destination_table"] or "—"),
            "Notes": r["notes"] or "",
        }
        for r in rows
    ])

    def _highlight_result(row):
        # Translucent over the dark "Control Room" surface, same hues as
        # app.py's status pills (good/info/accent/critical).
        color = {
            "✅ Success": "background-color: rgba(95,174,122,0.18)",
            "🔁 Duplicate": "background-color: rgba(91,141,239,0.15)",
            "⚠️ Needs review": "background-color: rgba(217,164,65,0.18)",
            "❌ Failed": "background-color: rgba(226,87,76,0.18)",
        }.get(row["Result"], "")
        return [color] * len(row)

    styled = table.style.apply(_highlight_result, axis=1)
    st.dataframe(styled, hide_index=True)

    in_progress = [r for r in rows if r["status"] == "in_progress"]
    if in_progress:
        st.warning(
            f"{len(in_progress)} file(s) still `in_progress` - either a run is "
            "currently working on them, or a previous run was interrupted "
            "mid-file. Re-run ingestion to retry, or check logs if this persists."
        )

st.divider()
with st.expander("🔄 Reset demo data"):
    st.warning(
        "Destructive reset, demo households only: deletes every existing "
        "demo expense and budget (The Original Household + The Chen "
        "Household), then reloads the bundled sample dataset from scratch. "
        "Real data (`real_expenses`) and other households' data are never "
        "touched by this."
    )
    confirm_demo_reset = st.checkbox("I understand this replaces all demo data")
    if st.button("Reset demo data", disabled=not confirm_demo_reset):
        with st.spinner("Resetting and reseeding demo data…"):
            reset_and_seed()
        st.success("Demo data reset.")
        st.rerun()

st.divider()
with st.expander("🗑️ Danger zone: clear the database"):
    st.error(
        f"Deletes **every row** from `{'`, `'.join(TABLES)}` - both branches "
        "(demo and real), **every household**, not just the one selected above. "
        "This is not scoped or reversible from here. Clearing `expenses` also "
        "wipes the seeded demo dataset most of the test suite depends on - "
        "use **Reset demo data** above, or re-run "
        "`uv run python db/seed_expenses.py`, afterward if you need it back."
    )
    confirmation = st.text_input('Type "DELETE ALL" to enable the button below:')
    if st.button("Clear database completely", disabled=confirmation != "DELETE ALL"):
        clear_database(confirm=True)
        st.success("Cleared.")
        st.rerun()
