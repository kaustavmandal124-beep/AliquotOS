import streamlit as st
from modules.calendar_goals.team_calendar import render_team_calendar
from modules.calendar_goals.goals_escalations import render_goals_and_escalations


def render_calendar_tab(current_user: dict):
    st.header("Multi-Person Calendar, Time-Blocked Goals & Escalation Engine")
    st.caption("Routed to Account #3 (`grantsplasmadtect@gmail.com` — Ops & Reminder Vault)")

    t1, t2 = st.tabs([
        "1. Unified Team Calendar & Auto-Rescheduler",
        "2. Daily/Weekly Goals, Quiet Hours & Escalations"
    ])
    with t1:
        render_team_calendar(current_user)
    with t2:
        render_goals_and_escalations(current_user)