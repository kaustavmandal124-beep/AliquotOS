import os
from datetime import datetime
import streamlit as st
from database.models import SessionLocal, User, CalendarGoalEvent
from storage_router.vault_router import MultiAccountVaultRouter


def _is_within_quiet_hours(q_start: str, q_end: str) -> bool:
    try:
        now_hm = datetime.now().strftime("%H:%M")
        if q_start <= q_end:
            return q_start <= now_hm <= q_end
        return now_hm >= q_start or now_hm <= q_end
    except Exception:
        return False


def render_goals_and_escalations(current_user: dict):
    db = SessionLocal()
    c_left, c_right = st.columns([1.2, 1.5])

    # ---------------------------------------------------------
    # LEFT: COLLABORATOR QUIET HOURS & CHANNEL PREFERENCES
    # ---------------------------------------------------------
    with c_left:
        st.subheader("Notification & Quiet-Hours Rules")
        u_obj = db.query(User).filter_by(email=current_user["email"]).first()
        with st.form("user_prefs_form"):
            phone = st.text_input("Mobile Number (for SMS/Voice Webhook)", value=u_obj.phone if u_obj else "+91")
            channel = st.selectbox(
                "Primary Escalation Channel",
                ["Email", "Email + SMS", "Email + SMS + Voice Call"],
                index=0
            )
            q1, q2 = st.columns(2)
            q_start = q1.text_input("Quiet Hours Start (24h)", value=u_obj.quiet_hours_start if u_obj else "22:00")
            q_end = q2.text_input("Quiet Hours End (24h)", value=u_obj.quiet_hours_end if u_obj else "07:00")

            if st.form_submit_button("Save Notification Preferences"):
                if u_obj:
                    u_obj.phone = phone.strip()
                    u_obj.preferred_channel = channel
                    u_obj.quiet_hours_start = q_start.strip()
                    u_obj.quiet_hours_end = q_end.strip()
                else:
                    db.add(User(
                        full_name=current_user["name"],
                        email=current_user["email"],
                        phone=phone.strip(),
                        role=current_user["role"],
                        preferred_channel=channel,
                        quiet_hours_start=q_start.strip(),
                        quiet_hours_end=q_end.strip()
                    ))
                db.commit()
                st.success("Notification & quiet-hour guardrails updated!")

        in_quiet = _is_within_quiet_hours(q_start, q_end)
        if in_quiet:
            st.warning(f"Quiet Hours Active ({q_start}–{q_end}): Non-critical alerts are held until morning.")
        else:
            st.info(f"Active Dispatch Window (Outside {q_start}–{q_end}).")

    # ---------------------------------------------------------
    # RIGHT: DAILY/WEEKLY GOALS & LIVE ESCALATION ENGINE
    # ---------------------------------------------------------
    with c_right:
        st.subheader("Daily / Weekly Goals & Escalation Queue")
        events = db.query(CalendarGoalEvent).order_by(CalendarGoalEvent.start_time.asc()).all()

        if not events:
            st.info("No active goals or tasks yet. Add one in the Team Calendar tab.")
        else:
            for ev in events:
                col_a, col_b, col_c = st.columns([2.2, 1.1, 1.1])
                badge = "🔴" if ev.urgency == "Critical" else ("🟠" if ev.urgency == "High" else "🟢")
                col_a.markdown(f"{badge} **{ev.title}**<br><small>{ev.owner_email} | Due: {ev.end_time.strftime('%Y-%m-%d %H:%M')}</small>", unsafe_allow_html=True)

                new_status = col_b.selectbox(
                    "Status",
                    ["In Progress", "Completed", "Overdue"],
                    index=["In Progress", "Completed", "Overdue"].index(ev.status if ev.status in ["In Progress", "Completed", "Overdue"] else "In Progress"),
                    key=f"st_ev_{ev.id}",
                    label_visibility="collapsed"
                )
                if new_status != ev.status:
                    ev.status = new_status
                    db.commit()
                    st.rerun()

                if col_c.button("Escalate Now", key=f"esc_{ev.id}"):
                    target_u = db.query(User).filter_by(email=ev.owner_email).first()
                    quiet_blocked = (
                        target_u
                        and _is_within_quiet_hours(target_u.quiet_hours_start, target_u.quiet_hours_end)
                        and ev.urgency != "Critical"
                    )
                    if quiet_blocked:
                        st.warning(f"Held due to {ev.owner_email}'s quiet hours (non-critical).")
                    else:
                        subj = f"[BioSync Ops Escalation - {ev.urgency}] {ev.title}"
                        body = (
                            f"Action Required for {ev.owner_email}:\n\n"
                            f"Task/Goal: {ev.title}\nCategory: {ev.event_category}\n"
                            f"Scheduled Window: {ev.start_time} to {ev.end_time}\nUrgency: {ev.urgency}\n\n"
                            f"Please mark this task Completed in BioSync Ops."
                        )
                        sent, msg = MultiAccountVaultRouter.send_reminder_email(ev.owner_email, subj, body)
                        twilio_sid = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
                        sms_note = "Twilio SMS/Voice ready" if twilio_sid else "Email dispatched (set TWILIO_ACCOUNT_SID in .env for SMS/Voice)"
                        if sent:
                            st.success(f"Escalated to {ev.owner_email}! ({msg} | {sms_note})")
                        else:
                            st.warning(f"Escalation logged ({msg})")
    db.close()