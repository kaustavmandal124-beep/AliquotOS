from datetime import datetime, date, time, timedelta
import streamlit as st
import pandas as pd
import plotly.express as px
from database.models import SessionLocal, CalendarGoalEvent
from storage_router.vault_router import MultiAccountVaultRouter


def _find_next_free_slot(events: list, duration_mins: int, search_start: datetime) -> tuple[datetime, datetime]:
    """Finds the earliest non-overlapping slot on the same day or next morning."""
    candidate_start = search_start
    sorted_evs = sorted(events, key=lambda e: e.start_time)
    for _ in range(48):
        candidate_end = candidate_start + timedelta(minutes=duration_mins)
        overlap = any(
            (candidate_start < ev.end_time and candidate_end > ev.start_time)
            for ev in sorted_evs
        )
        if not overlap:
            return candidate_start, candidate_end
        candidate_start += timedelta(minutes=30)
    return search_start, search_start + timedelta(minutes=duration_mins)


def render_team_calendar(current_user: dict):
    st.subheader("Multi-Person Unified Calendar & Conflict Auto-Rescheduler")
    db = SessionLocal()

    with st.form("new_cal_event_form"):
        c1, c2, c3, c4 = st.columns([2, 1.2, 1.2, 1])
        title = c1.text_input("Event / Lab Run Title *", placeholder="e.g., ddPCR Bio-Rad Droplet Reader Slot")
        owner = c2.text_input("Assigned Member Email", value=current_user["email"])
        cat = c3.selectbox("Category", ["Lab_Run", "Sample_Collection", "Meeting", "Grant_Deadline", "Deep_Work"])
        urgency = c4.selectbox("Urgency", ["Normal", "High", "Critical"])

        d1, d2, d3, d4, d5 = st.columns([1.2, 1, 1, 1, 1])
        ev_date = d1.date_input("Date", value=date.today())
        s_time = d2.time_input("Start Time", value=time(10, 0))
        e_time = d3.time_input("End Time", value=time(11, 30))
        is_flexible = d4.checkbox("Flexible (Auto-Shiftable)", value=True)
        is_private = d5.checkbox("Private Block", value=False)

        if st.form_submit_button("Add to Team Schedule", type="primary"):
            if not title.strip():
                st.error("Event title is required.")
            else:
                dt_start = datetime.combine(ev_date, s_time)
                dt_end = datetime.combine(ev_date, e_time)
                if dt_end <= dt_start:
                    dt_end = dt_start + timedelta(minutes=30)

                existing_for_owner = db.query(CalendarGoalEvent).filter_by(owner_email=owner.strip()).all()
                conflicts = [
                    ev for ev in existing_for_owner
                    if (dt_start < ev.end_time and dt_end > ev.start_time)
                ]

                if conflicts and is_flexible:
                    dur = int((dt_end - dt_start).total_seconds() // 60)
                    dt_start, dt_end = _find_next_free_slot(existing_for_owner, dur, dt_start)
                    st.warning(f"Schedule conflict detected! Auto-shifted flexible block to {dt_start.strftime('%H:%M')} - {dt_end.strftime('%H:%M')}.")
                elif conflicts and not is_flexible:
                    st.warning("Time conflict detected with an existing block (saved as fixed override).")

                new_ev = CalendarGoalEvent(
                    owner_email=owner.strip(),
                    title=title.strip(),
                    event_category=cat,
                    start_time=dt_start,
                    end_time=dt_end,
                    is_private=is_private,
                    is_flexible=is_flexible,
                    urgency=urgency
                )
                db.add(new_ev)
                db.commit()

                MultiAccountVaultRouter.sync_payload(
                    "OPS",
                    f"CAL_{owner.strip()}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                    {"owner": owner.strip(), "title": title.strip(), "start": str(dt_start), "end": str(dt_end), "urgency": urgency}
                )
                st.success(f"Scheduled `{title}`!")
                st.rerun()

    events = db.query(CalendarGoalEvent).order_by(CalendarGoalEvent.start_time.asc()).all()
    if not events:
        st.info("No calendar events scheduled yet.")
        db.close()
        return

    timeline_rows = []
    for ev in events:
        display_title = ev.title
        if ev.is_private and ev.owner_email != current_user["email"] and current_user["role"] != "Admin_PI":
            display_title = "Busy (Private Block)"
        timeline_rows.append({
            "Member": ev.owner_email,
            "Task": display_title,
            "Category": ev.event_category,
            "Start": ev.start_time,
            "End": ev.end_time,
            "Urgency": ev.urgency,
            "Status": ev.status
        })

    df_cal = pd.DataFrame(timeline_rows)
    fig = px.timeline(
        df_cal, x_start="Start", x_end="End", y="Member",
        color="Category", text="Task", hover_data=["Urgency", "Status"]
    )
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(height=360, margin=dict(t=20, l=10, r=10, b=10))
    st.plotly_chart(fig, use_container_width=True)
    st.dataframe(df_cal, use_container_width=True)
    db.close()