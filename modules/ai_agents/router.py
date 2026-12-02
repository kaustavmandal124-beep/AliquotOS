import streamlit as st
from modules.ai_agents.sql_analytics import render_sql_analytics
from modules.ai_agents.bio_ai_tools import render_bio_ai_tools


def render_insights_tab(current_user: dict):
    st.header("Cross-Experiment SQL Insights & Bio-AI Agents")
    st.caption("Live cohort analytics, read-only SQL explorer, table extractor, and ESMFold/AlphaFold 3D prediction.")

    t1, t2 = st.tabs([
        "1. Cross-Experiment SQL Dashboards",
        "2. Table Extractor & ESMFold / AlphaFold API"
    ])
    with t1:
        render_sql_analytics(current_user)
    with t2:
        render_bio_ai_tools()