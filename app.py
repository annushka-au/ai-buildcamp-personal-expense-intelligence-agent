"""
App entry point and router. "Household HQ" visual direction - the
synthesis picked from four mockup concepts (see the "Three directions for
the household dashboard" Claude Artifact): Control Room's dark navy/amber
palette and sidebar structure, carrying Ask's warmth, Imports kept as its
own page. Three real Streamlit pages - Ask, Dashboard (Overview +
Categories + Recurring, scrollable within one page), Imports (renamed
from "Ingestion Monitor") - behind a single shared, styled sidebar
(mascot + brand, a loud pink Demo/Real data switch right under it so
that choice is never ambiguous, then the nav itself).

Because app.py's top-level code runs on every navigation (Streamlit
reruns the whole script; pg.run() only swaps which page's body renders),
anything placed in the sidebar here before pg.run() is a persistent
header visible on every page, not duplicated per-page.

Run:
    uv run streamlit run app.py
"""

import streamlit as st

from agent import list_households
from ingest import list_staged_files

st.set_page_config(page_title="Household HQ", page_icon="assets/mascot.png", layout="wide")

st.markdown(
    """
    <style>
    :root {
        --bg: #ffffff;
        --surface: #ffffff;
        --surface2: #f0f0f0;
        --line: #d9d9d9;
        --ink: #000000;
        --ink-soft: #595959;
        --accent: #b8860b;
        --good: #1a7f37;
        --critical: #c0392b;
        --info: #1a5fb4;
        /* The mascot's own ear blue, darkened just enough to clear WCAG AA
           (4.5:1) as the pill's solid fill with white text - the raw pixel
           color (#7dbaf9) only reaches 2.05:1 against white and fails
           outright. Same hue/saturation as the mascot artwork, L lowered
           from 0.73 to 0.45 - confirmed via direct contrast-ratio
           computation, not eyeballed. */
        --live: #0a71db;
    }

    /* Raise the main content closer to the top of the viewport - the
       default top padding left a large empty gap above the page title
       on every page. */
    div[data-testid="stMainBlockContainer"] {
        padding-top: 1rem;
    }
    section[data-testid="stSidebar"] div[data-testid="stMainBlockContainer"],
    section[data-testid="stSidebar"] .block-container {
        padding-top: 0.5rem;
    }

    /* No sidebar-collapse control in this version - also frees up the
       ~60px it reserved, raising the brand/switch/nav block higher. */
    div[data-testid="stSidebarHeader"] {
        display: none;
    }
    div[data-testid="stSidebarContent"] {
        padding-top: 0.5rem;
    }

    /* Sidebar: Household HQ's .side column (180px in the mockup;
       Streamlit's minimum usable width is wider, so this is the closest
       practical match, not a literal 180px). */
    section[data-testid="stSidebar"] {
        background: var(--surface2);
        border-right: 1px solid var(--line);
        min-width: 230px;
        max-width: 260px;
    }
    section[data-testid="stSidebar"] .stMarkdown p { margin: 0; }

    .hq-brand b { font-size: 0.98rem; color: var(--ink); }
    .hq-brand div { font-size: 0.64rem; letter-spacing: 0.08em; text-transform: uppercase; color: var(--ink-soft); }

    /* The pink "Demo / Real data" switch - loud and in the same spot on
       every page, since this is the one setting that must never be
       ambiguous (mirrors a local vs. cloud LLM for every real action). */
    section[data-testid="stSidebar"] div[data-testid="stRadio"] {
        background: #ffffff;
        border: 1px solid var(--line);
        border-radius: 999px;
        padding: 3px;
        margin-bottom: 18px;
    }
    section[data-testid="stSidebar"] div[data-testid="stRadio"] > div {
        gap: 0;
    }
    section[data-testid="stSidebar"] div[data-testid="stRadio"] label {
        flex: 1;
        justify-content: center;
        border-radius: 999px;
        padding: 7px 4px;
        font-size: 0.7rem;
        font-weight: 700;
        letter-spacing: 0.03em;
        text-transform: uppercase;
        color: var(--ink-soft);
        margin: 0;
    }
    section[data-testid="stSidebar"] div[data-testid="stRadio"] label:has(input:checked) {
        background: var(--live);
        /* White, not a dark tint - #0a71db is dark enough itself (4.78:1
           against white, confirmed) that white text reads correctly here,
           unlike the old pink's near-black text. */
        color: #ffffff;
        box-shadow: 0 0 0 1px rgba(10,113,219,0.5), 0 0 16px rgba(10,113,219,0.45);
    }
    section[data-testid="stSidebar"] div[data-testid="stRadio"] label div[data-testid="stMarkdownContainer"] p {
        color: inherit;
    }
    section[data-testid="stSidebar"] div[data-testid="stRadio"] input { display: none; }

    /* Household selector, below the switch. */
    section[data-testid="stSidebar"] div[data-testid="stSelectbox"] {
        margin-bottom: 18px;
    }

    /* Nav links (st.navigation's own list, rendered after our custom
       sidebar content since it's written later in the script run). */
    section[data-testid="stSidebar"] [data-testid="stPageLink"] {
        border-radius: 8px;
    }

    /* Card surfaces for expanders and metric tiles, same tokens as the
       sidebar - amber left-accent on KPI tiles, matching the mockup's
       .kpi { border-left: 3px solid var(--accent) }. */
    div[data-testid="stExpander"] {
        background: var(--surface);
        border: 1px solid var(--line);
        border-radius: 12px;
    }
    /* Expand/collapse chevron, in the accent color instead of default
       ink - makes the toggle affordance stand out from the plain-text
       section title next to it. */
    div[data-testid="stExpander"] [data-testid="stIconMaterial"] {
        color: var(--accent);
    }
    div[data-testid="stMetric"] {
        background: var(--surface);
        border: 1px solid var(--line);
        border-left: 3px solid var(--accent);
        border-radius: 10px;
        padding: 0.75rem 1rem;
    }
    .stButton button, .stDownloadButton button {
        border-radius: 999px;
    }

    /* The mascot used elsewhere (manual-entry forms etc.) - round badge
       treatment instead of a plain rectangular image. */
    div[data-testid="stImage"] img {
        border-radius: 50%;
        box-shadow: 0 0 0 2px rgba(0,0,0,0.12);
    }

    /* A soft amber pulse on the Ask page's chat input - the one control
       on this whole app that's actually talking to an LLM, styled to
       say so. */
    div[data-testid="stChatInput"] {
        border-radius: 999px;
        animation: ask-glow 3.2s ease-in-out infinite;
    }
    div[data-testid="stChatInput"]:focus-within {
        animation: none;
        box-shadow: 0 0 0 1px rgba(217,164,65,0.5), 0 0 22px rgba(217,164,65,0.28);
    }
    @keyframes ask-glow {
        0%, 100% { box-shadow: 0 0 0 1px rgba(217,164,65,0.18), 0 0 14px rgba(217,164,65,0.1); }
        50% { box-shadow: 0 0 0 1px rgba(217,164,65,0.4), 0 0 22px rgba(217,164,65,0.22); }
    }
    @media (prefers-reduced-motion: reduce) {
        div[data-testid="stChatInput"] { animation: none; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    # No household picker in this version - single-household deployment,
    # always the first (and only) one returned by list_households().
    # Multi-household isolation in agent.py is untouched (household_id is
    # still a required, code-bound parameter on every tool) - this just
    # removes the picker UI, not the backend guarantee.
    households = list_households()
    selected_household = households[0]
    st.session_state["household"] = selected_household
    household_id = selected_household["id"]

    # Stacked, not side-by-side columns - at this size (112px, double the
    # original 56px) a narrow sidebar column would squeeze the image.
    st.image("assets/mascot.png", width=112)
    st.markdown('<div class="hq-brand"><b>Household</b></div>', unsafe_allow_html=True)

    data_source = st.radio(
        "Data source", ["Demo", "Real data"], key="data_source",
        horizontal=True, label_visibility="collapsed",
    )
    is_real_data = data_source == "Real data"

    # Both branches, regardless of the Demo/Real toggle above - this
    # badge is a global "something's still processing" signal, visible
    # on every page, not scoped to whichever mode happens to be selected
    # right now.
    in_progress = sum(
        1
        for is_real in (False, True)
        for r in list_staged_files(household_id, is_real_data=is_real)
        if r["status"] == "in_progress"
    )
    imports_title = f"Imports ({in_progress})" if in_progress else "Imports"

    # position="hidden" below suppresses st.navigation's own auto-rendered
    # nav block, which Streamlit otherwise always pins at the TOP of the
    # sidebar regardless of script order - these st.page_link calls are
    # the real nav, placed here (after brand + the data switch) so the
    # order matches the mockup: brand -> switch -> nav links.
    overview_page = st.Page("pages/Overview.py", title="Overview", icon="📊", default=True)
    subscriptions_page = st.Page("pages/Subscriptions.py", title="Subscriptions", icon="🔁")
    recurring_page = st.Page("pages/Recurring.py", title="Recurring charges", icon="📆")
    anomalies_page = st.Page("pages/Anomalies.py", title="Anomalies", icon="⚠️")
    transactions_page = st.Page("pages/Transactions.py", title="Transactions", icon="🧾")
    ask_page = st.Page("views/chat.py", title="Ask AI", icon="🗨️")
    imports_page = st.Page("pages/Ingestion.py", title=imports_title, icon="📥")

    report_pages = [overview_page, subscriptions_page, recurring_page, anomalies_page, transactions_page]
    all_pages = report_pages + [ask_page, imports_page]

    # Three fenced-off sections - reports, then the AI conversation, then
    # imports - not one flat list, so "Ask AI" (a conversation with an
    # LLM) reads as a distinct kind of page from the report pages around
    # it, not just one more item among them.
    st.caption("REPORTS")
    for page in report_pages:
        st.page_link(page)
    st.divider()
    st.page_link(ask_page)
    st.divider()
    st.page_link(imports_page)

pg = st.navigation(all_pages, position="hidden")
pg.run()
