"""
App entry point and router. No sidebar - st.navigation(position="top")
renders the three pages (Chat, Dashboard, Ingestion Monitor) as a top
menu bar instead of Streamlit's default sidebar page list, and this file
injects a shared CSS pass on top of .streamlit/config.toml's indigo
theme (both ported from ~/Code/cats-neo4j-demo2's index.css tokens -
card surfaces, pill shapes, soft shadows - see that file's
--color-primary/--radius-*/--shadow-* custom properties).

Run:
    uv run streamlit run app.py
"""

import streamlit as st

st.set_page_config(page_title="Expense Agent", page_icon="💰", layout="wide")

st.markdown(
    """
    <style>
    /* Card surfaces for expanders and metric tiles - same radius/shadow
       tokens as cats-neo4j-demo2's --radius-lg/--shadow-sm. */
    div[data-testid="stExpander"] {
        border: 1px solid #e5e7eb;
        border-radius: 16px;
        box-shadow: 0 1px 2px rgba(17, 24, 39, 0.06), 0 1px 3px rgba(17, 24, 39, 0.08);
    }
    div[data-testid="stMetric"] {
        background: #ffffff;
        border: 1px solid #e5e7eb;
        border-radius: 12px;
        padding: 0.75rem 1rem;
        box-shadow: 0 1px 2px rgba(17, 24, 39, 0.06);
    }
    /* Pill-shaped buttons, matching .pill-nav/button's radius-pill. */
    .stButton button, .stDownloadButton button {
        border-radius: 999px;
    }
    /* Pill-shaped segmented control / radio, matching .pill-nav. */
    div[data-testid="stRadio"] > div {
        gap: 0.4rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

pg = st.navigation(
    [
        st.Page("views/chat.py", title="Chat", icon="💬", default=True),
        st.Page("pages/Dashboard.py", title="Dashboard", icon="📊"),
        st.Page("pages/Ingestion.py", title="Ingestion Monitor", icon="📥"),
    ],
    position="top",
)
pg.run()
