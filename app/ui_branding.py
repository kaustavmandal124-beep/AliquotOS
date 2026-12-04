import hmac
import os
import base64
from datetime import datetime
import streamlit as st
import streamlit.components.v1 as components
from database.models import SessionLocal, CalendarGoalEvent, ClinicalIntakeRecord
from app.banners_and_contrast import (
    ASSETS_DIR,
    COMPANY_LOGO_PATH,
    CREATOR_LOGO_PATH,
    inject_banner_and_contrast_css,
    render_clean_top_banner,
)

TEAM_ROSTER = [
    {
        "name": "Dr. Shalini Datta",
        "title": "Main PI, Founder & Director",
        "role": "Admin_PI",
        "email": "pdtect@gmail.com",
    },
    {
        "name": "Dr. Kankadeb Mishra",
        "title": "Co-PI, Co-Founder & Director",
        "role": "Admin_PI",
        "email": "dtectplasma@gmail.com",
    },
    {
        "name": "Kaustav Mandal",
        "title": "Associate Scientist (Platform Architect)",
        "role": "Researcher",
        "email": "pdtect@gmail.com",
    },
    {
        "name": "Kuntal Mondal",
        "title": "Associate Scientist",
        "role": "Researcher",
        "email": "dtectplasma@gmail.com",
    },
    {
        "name": "Satadha Patra",
        "title": "Laboratory Operations Associate",
        "role": "Associate",
        "email": "grantsplasmadtect@gmail.com",
    },
    {
        "name": "Ipsha Acharya",
        "title": "Laboratory Operations Associate",
        "role": "Associate",
        "email": "grantsplasmadtect@gmail.com",
    },
    {
        "name": "External Visitor / Observer (Anonymized Mode)",
        "title": "Read-Only De-Identified View (Zero Patient PII)",
        "role": "Visitor_Observer",
        "email": "visitor.observer@plasmadtect.local",
    },
]


@st.cache_data(show_spinner=False)
def _img_to_base64(path: str) -> str:
    if os.path.exists(path):
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    return ""


def apply_plasmadtect_theme():
    inject_banner_and_contrast_css()


def render_opening_banner():
    render_clean_top_banner()
    if st.session_state.get("authenticated_user", {}).get("role") == "Visitor_Observer":
        st.warning(
            "VISITOR / OBSERVER PRIVACY MODE ACTIVE: All patient names, clinical consent scans, and personal identifiers are encrypted and hidden."
        )


@st.dialog("AliquotOS - Active Lab Goals & Reminders", width="small")
def show_goals_reminders_popup(current_user: dict):
    db = SessionLocal()
    active_goals = (
        db.query(CalendarGoalEvent)
        .filter(CalendarGoalEvent.status != "Completed")
        .order_by(CalendarGoalEvent.start_time.asc())
        .limit(8)
        .all()
    )
    flagged_clin = (
        db.query(ClinicalIntakeRecord)
        .filter(ClinicalIntakeRecord.qc_status == "Incomplete_Flagged")
        .limit(5)
        .all()
    )

    st.markdown(f"**Operator:** `{current_user['name']}` ({datetime.now().strftime('%d %b %Y, %H:%M')})")
    st.divider()
    st.markdown("#### Upcoming Lab Goals & Reminders")
    if not active_goals:
        st.caption("No pending goals or scheduled lab reminders right now.")
    else:
        for g in active_goals:
            badge = "[CRITICAL]" if g.urgency == "Critical" else ("[HIGH]" if g.urgency == "High" else "[NORMAL]")
            c1, c2 = st.columns([3.2, 1.1])
            c1.markdown(
                f"**{badge} {g.title}**<br><small>{g.owner_email} | {g.start_time.strftime('%d %b %H:%M')}</small>",
                unsafe_allow_html=True,
            )
            if current_user.get("role") != "Visitor_Observer" and c2.button("Done", key=f"pop_done_{g.id}"):
                g.status = "Completed"
                db.commit()
                st.rerun()

    if flagged_clin:
        st.divider()
        st.markdown("#### Incomplete Clinical QC Records")
        for fc in flagged_clin:
            st.warning(f"**{fc.patient_anon_id}** ({fc.cohort}): {fc.missing_fields_summary}")

    db.close()
    st.divider()
    if st.button("Close Window", type="primary", use_container_width=True):
        st.rerun()


def render_login_gate() -> dict | None:
    if st.session_state.get("authenticated_user"):
        return st.session_state["authenticated_user"]

    render_opening_banner()
    _, col_center, _ = st.columns([1, 1.45, 1])
    with col_center:
        st.markdown(
            """
            <div style="background:#F4F9FA; padding:18px; border-radius:10px; border-top:4px solid #A63A32; border:1px solid #C5DCE0;">
                <h3 style="margin-top:0; color:#0F5C66;">AliquotOS - Authorized Operator &amp; Visitor Sign-In</h3>
                <p style="font-size:13px; color:#142022; margin-bottom:0;">
                    Select your operator profile for full encrypted-key access, or choose <b>External Visitor / Observer</b> when guests are present to mask all patient identities.
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.write("")
        member_names = [m["name"] for m in TEAM_ROSTER]
        selected_name = st.selectbox("Select Access Profile", member_names, index=2)
        member_info = next(m for m in TEAM_ROSTER if m["name"] == selected_name)
        is_visitor = member_info["role"] == "Visitor_Observer"

        st.markdown(
            f"""
            <div style="background-color:#F0F7F8; border:1px solid #B8D8DC; border-left:4px solid {'#D48806' if is_visitor else '#0F5C66'};
                        border-radius:6px; padding:10px 14px; margin:6px 0 12px 0; color:#142022; font-size:13.5px;">
                <strong>Designation:</strong> {member_info['title']} &nbsp;|&nbsp;
                <strong>Clearance:</strong> <span style="color:{'#9A6700' if is_visitor else '#0F5C66'}; font-weight:700;">{member_info['role']}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        visitor_guest_name = ""
        if is_visitor:
            visitor_guest_name = st.text_input("Visitor / Auditor Name & Organization", placeholder="e.g., Dr. R. Sen (Hospital Ethics Audit)")
            passcode = st.text_input(
                "Visitor / Guest Passcode (or Lab Passcode)",
                type="password",
                placeholder="Enter visitor passcode",
            )
        else:
            st.text_input("Operator Email", value=member_info["email"], disabled=True)
            passcode = st.text_input(
                "Lab Session Passcode",
                type="password",
                placeholder="Enter lab passcode",
            )

        if st.button("Sign In & Unlock AliquotOS", type="primary", use_container_width=True):
            lab_code = ""
            visitor_code = ""
            try:
                lab_code = str(st.secrets.get("LAB_ACCESS_PASSCODE", "")).strip()
                visitor_code = str(st.secrets.get("VISITOR_ACCESS_PASSCODE", "")).strip()
            except Exception:
                pass
            lab_code = lab_code or os.getenv("LAB_ACCESS_PASSCODE", "").strip()
            visitor_code = visitor_code or os.getenv("VISITOR_ACCESS_PASSCODE", "").strip()

            if len(lab_code) < 12:
                st.error("Sign-in is disabled: LAB_ACCESS_PASSCODE is not configured (minimum 12 characters).")
            elif is_visitor:
                valid_visitor = (
                    (len(visitor_code) >= 8 and hmac.compare_digest(passcode.strip().encode(), visitor_code.encode()))
                    or hmac.compare_digest(passcode.strip().encode(), lab_code.encode())
                )
                if not valid_visitor:
                    st.error("Invalid Visitor Passcode.")
                else:
                    disp_name = f"Visitor: {visitor_guest_name.strip()}" if visitor_guest_name.strip() else "External Visitor / Observer"
                    st.session_state["authenticated_user"] = {
                        "name": disp_name,
                        "title": member_info["title"],
                        "email": member_info["email"],
                        "role": "Visitor_Observer",
                    }
                    st.session_state["_visitor_privacy_shield"] = True
                    st.session_state["show_startup_popup"] = False
                    st.rerun()
            else:
                if not hmac.compare_digest(passcode.strip().encode(), lab_code.encode()):
                    st.error("Invalid Lab Session Passcode.")
                else:
                    st.session_state["authenticated_user"] = {
                        "name": member_info["name"],
                        "title": member_info["title"],
                        "email": member_info["email"],
                        "role": member_info["role"],
                    }
                    st.session_state["_visitor_privacy_shield"] = False
                    st.session_state["show_startup_popup"] = True
                    st.rerun()
    return None


def keep_session_awake():
    components.html(
        """
        <script>
        if (!window.parent._aliquotAwakeBound) {
            window.parent._aliquotAwakeBound = true;
            setInterval(() => {
                window.parent.dispatchEvent(new Event('mousemove'));
            }, 60000);
        }
        </script>
        """,
        height=0,
        width=0,
    )