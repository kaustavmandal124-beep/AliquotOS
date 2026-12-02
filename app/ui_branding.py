import hmac
import os
import base64
from datetime import datetime
import streamlit as st
import streamlit.components.v1 as components
from database.models import SessionLocal, CalendarGoalEvent, ClinicalIntakeRecord

ASSETS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "assets"))
COMPANY_LOGO_PATH = os.path.join(ASSETS_DIR, "plasmadtect_logo.png")
CREATOR_LOGO_PATH = os.path.join(ASSETS_DIR, "creator_logo.png")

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
]


@st.cache_data(show_spinner=False)
def _img_to_base64(path: str) -> str:
    """Caches encoded logos in RAM so Android/mobile reruns don't re-read disk or rebuild payloads."""
    if os.path.exists(path):
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    return ""


def apply_plasmadtect_theme():
    """High-contrast White (#FFFFFF), Deep Teal (#0F5C66), and Matte Brick-Red (#A63A32) theme."""
    st.markdown(
        """
        <style>
        .stApp, [data-testid="stAppViewContainer"], [data-testid="stHeader"] {
            background-color: #FFFFFF !important;
            color: #142022 !important;
        }

        /* Force top-left sidebar expand/collapse arrow and header icons to solid BLACK */
        [data-testid="stHeader"] button,
        [data-testid="stHeader"] svg,
        [data-testid="stExpandSidebarButton"],
        [data-testid="stExpandSidebarButton"] svg,
        [data-testid="collapsedControl"],
        [data-testid="collapsedControl"] button,
        [data-testid="collapsedControl"] svg,
        [data-testid="stSidebarCollapseButton"] svg {
            color: #000000 !important;
            fill: #000000 !important;
            stroke: #000000 !important;
        }

        [data-testid="stExpandSidebarButton"],
        [data-testid="collapsedControl"] button {
            background-color: #F4F9FA !important;
            border: 1.5px solid #000000 !important;
            border-radius: 6px !important;
        }

        [data-testid="stAppViewContainer"] p,
        [data-testid="stAppViewContainer"] label,
        [data-testid="stAppViewContainer"] li,
        [data-testid="stAppViewContainer"] small,
        [data-testid="stCaptionContainer"] {
            color: #142022 !important;
        }

        /* Explicit white text protection for dark banners */
        .aliquot-banner-title, .aliquot-banner-sub {
            color: #FFFFFF !important;
        }

        /* Responsive Mobile Banner Fix */
        .aliquot-banner {
            background: linear-gradient(90deg, #A63A32 0%, #8E2F28 70%, #0F5C66 100%);
            padding: 16px 22px;
            border-radius: 10px;
            margin-bottom: 14px;
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 14px;
            box-shadow: 0 3px 10px rgba(166, 58, 50, 0.25);
            box-sizing: border-box;
            width: 100%;
        }
        .aliquot-banner-left {
            display: flex;
            align-items: center;
            gap: 14px;
            flex: 1 1 260px;
            min-width: 0;
        }
        .aliquot-architect-card {
            background-color: #FFFFFF;
            padding: 8px 14px;
            border-radius: 10px;
            border-left: 5px solid #0F5C66;
            display: flex;
            align-items: center;
            gap: 12px;
            box-shadow: 0 2px 6px rgba(0,0,0,0.15);
            flex-shrink: 0;
        }
        @media (max-width: 768px) {
            .aliquot-banner {
                padding: 12px 14px;
                gap: 10px;
            }
            .aliquot-banner-title {
                font-size: 18px !important;
            }
            .aliquot-banner-sub {
                font-size: 11.5px !important;
            }
            .aliquot-architect-card {
                width: 100%;
                box-sizing: border-box;
                padding: 7px 12px;
            }
            .aliquot-comp-logo {
                height: 48px !important;
            }
            .aliquot-creat-logo {
                height: 44px !important;
                width: 44px !important;
            }
        }

        [data-testid="stAppViewContainer"] input,
        [data-testid="stAppViewContainer"] textarea,
        [data-testid="stAppViewContainer"] select,
        [data-testid="stAppViewContainer"] div[data-baseweb="select"] > div,
        [data-testid="stAppViewContainer"] div[data-baseweb="input"] > div {
            background-color: #FFFFFF !important;
            color: #142022 !important;
            border: 1.5px solid #0F5C66 !important;
        }

        [data-testid="stAppViewContainer"] h1,
        [data-testid="stAppViewContainer"] h2,
        [data-testid="stAppViewContainer"] h3,
        [data-testid="stAppViewContainer"] h4 {
            color: #0F5C66 !important;
            font-weight: 700 !important;
        }

        /* Force high-contrast readable styling on all st.info / st.warning / st.success / st.error boxes */
        [data-testid="stAlert"] {
            background-color: #F0F7F8 !important;
            border: 1px solid #B8D8DC !important;
            border-left: 4px solid #0F5C66 !important;
            border-radius: 6px !important;
            color: #142022 !important;
        }
        [data-testid="stAlert"] p,
        [data-testid="stAlert"] span,
        [data-testid="stAlert"] strong,
        [data-testid="stAlert"] code {
            color: #142022 !important;
            background-color: transparent !important;
        }

        /* Deep Teal Sidebar */
        [data-testid="stSidebar"] {
            background-color: #0F5C66 !important;
            border-right: 3px solid #A63A32;
        }
        [data-testid="stSidebar"] p,
        [data-testid="stSidebar"] span,
        [data-testid="stSidebar"] label,
        [data-testid="stSidebar"] h1,
        [data-testid="stSidebar"] h2,
        [data-testid="stSidebar"] h3,
        [data-testid="stSidebar"] small {
            color: #FFFFFF !important;
        }
        [data-testid="stSidebar"] input,
        [data-testid="stSidebar"] div[data-baseweb="select"] > div {
            background-color: #093E45 !important;
            color: #FFFFFF !important;
            border: 1px solid #4CA3AE !important;
        }

        /* Primary Buttons: Matte Brick-Red */
        .stButton > button[kind="primary"], button[data-testid="baseButton-primary"] {
            background-color: #A63A32 !important;
            color: #FFFFFF !important;
            border: 1px solid #872B24 !important;
            border-radius: 6px !important;
            font-weight: 600 !important;
        }
        .stButton > button[kind="primary"] p,
        button[data-testid="baseButton-primary"] p {
            color: #FFFFFF !important;
        }
        .stButton > button[kind="primary"]:hover {
            background-color: #872B24 !important;
        }

        /* Secondary Buttons */
        .stButton > button[kind="secondary"], button[data-testid="baseButton-secondary"] {
            background-color: #EEF6F7 !important;
            color: #0F5C66 !important;
            border: 1.5px solid #0F5C66 !important;
            border-radius: 6px !important;
            font-weight: 600 !important;
        }
        .stButton > button[kind="secondary"] p {
            color: #0F5C66 !important;
        }

        /* Navigation Tabs (horizontal scroll on mobile) */
        .stTabs [data-baseweb="tab-list"] {
            gap: 6px;
            background-color: #EAF3F4;
            padding: 6px;
            border-radius: 8px;
            border-bottom: 2px solid #0F5C66;
            overflow-x: auto;
            flex-wrap: nowrap;
        }
        .stTabs [data-baseweb="tab"] {
            background-color: #FFFFFF !important;
            border: 1px solid #BFD8DC !important;
            border-radius: 5px;
            padding: 8px 14px;
            white-space: nowrap;
        }
        .stTabs [data-baseweb="tab"] p {
            color: #0F5C66 !important;
            font-weight: 600 !important;
        }
        .stTabs [aria-selected="true"] {
            background-color: #0F5C66 !important;
            border-bottom: 3px solid #A63A32 !important;
        }
        .stTabs [aria-selected="true"] p {
            color: #FFFFFF !important;
        }

        /* Expanders & Metric Cards */
        [data-testid="stExpander"] {
            background-color: #F9FCFC !important;
            border: 1px solid #C5DCE0 !important;
            border-radius: 6px;
        }
        [data-testid="stMetric"] {
            background-color: #F4F9FA !important;
            border-left: 4px solid #A63A32 !important;
            border: 1px solid #CFE2E5;
            padding: 10px 14px;
            border-radius: 6px;
        }
        [data-testid="stMetricValue"] {
            color: #0F5C66 !important;
        }
        /* Unify scrolling at the root window level for Android WebView */
html, body {
    overflow-y: auto !important;
    overflow-x: hidden !important;
    height: auto !important;
    min-height: 100% !important;
    overscroll-behavior-y: none !important;
    -webkit-overflow-scrolling: touch !important;
}
.stApp,
[data-testid="stAppViewContainer"],
[data-testid="stAppViewBlockContainer"],
[data-testid="stMain"],
section.main {
    overflow: visible !important;
    height: auto !important;
    max-height: none !important;
    position: static !important;
}
[data-testid="stHeader"] {
    position: sticky !important;
    top: 0 !important;
    z-index: 999 !important;
}
</style>
        """,
        unsafe_allow_html=True,
    )


def render_opening_banner():
    """Renders the responsive Matte Brick-Red AliquotOS header + Architect badge."""
    comp_b64 = _img_to_base64(COMPANY_LOGO_PATH)
    creat_b64 = _img_to_base64(CREATOR_LOGO_PATH)

    comp_img_html = (
        f'<img class="aliquot-comp-logo" src="data:image/png;base64,{comp_b64}" style="height:60px; border-radius:8px; background:#FFFFFF; padding:4px; flex-shrink:0;" />'
        if comp_b64
        else '<div style="width:54px;height:54px;border-radius:8px;background:#0F5C66;color:#FFF;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:20px;flex-shrink:0;">PD</div>'
    )

    creat_img_html = (
        f'<img class="aliquot-creat-logo" src="data:image/png;base64,{creat_b64}" style="height:58px; width:58px; border-radius:10px; border:2.5px solid #0F5C66; object-fit:contain; background:#FFFFFF; padding:2px; flex-shrink:0;" />'
        if creat_b64
        else '<div style="width:52px;height:52px;border-radius:10px;background:#0F5C66;color:#FFF;border:2.5px solid #A63A32;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:18px;flex-shrink:0;">KM</div>'
    )

    st.markdown(
        f"""
        <div class="aliquot-banner">
            <div class="aliquot-banner-left">
                {comp_img_html}
                <div>
                    <span class="aliquot-banner-title" style="display:block; color:#FFFFFF !important; font-size:22px; font-weight:800; line-height:1.2;">
                        PlasmaDtect Pvt. Ltd. — AliquotOS
                    </span>
                    <span class="aliquot-banner-sub" style="display:block; color:#FBECEB !important; font-size:12.5px; margin-top:3px;">
                        Liquid Biopsy • ctDNA Methylation • Clinical Biobanking &amp; Molecular Suite
                    </span>
                </div>
            </div>
            <div class="aliquot-architect-card">
                {creat_img_html}
                <div style="text-align:left;">
                    <span style="display:block; color:#A63A32 !important; font-size:10px; font-weight:800; text-transform:uppercase; letter-spacing:0.06em;">
                        Platform Architect
                    </span>
                    <span style="display:block; color:#0F5C66 !important; font-size:15px; font-weight:800; line-height:1.2;">
                        Kaustav Mandal
                    </span>
                    <span style="display:block; color:#3A4B4E !important; font-size:11px; font-weight:600;">
                        Associate Scientist
                    </span>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


@st.dialog("🔔 AliquotOS — Active Lab Goals & Reminders", width="small")
def show_goals_reminders_popup(current_user: dict):
    """Compact pop-up modal showing scheduled lab goals, reminders, and flagged clinical QC items."""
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

    st.markdown("#### 📅 Upcoming Lab Goals & Reminders")
    if not active_goals:
        st.caption("No pending goals or scheduled lab reminders right now.")
    else:
        for g in active_goals:
            badge = "🔴" if g.urgency == "Critical" else ("🟠" if g.urgency == "High" else "🟢")
            c1, c2 = st.columns([3.2, 1.1])
            c1.markdown(
                f"{badge} **{g.title}**<br><small>{g.owner_email} • {g.start_time.strftime('%d %b %H:%M')}</small>",
                unsafe_allow_html=True,
            )
            if c2.button("Done", key=f"pop_done_{g.id}"):
                g.status = "Completed"
                db.commit()
                st.rerun()

    if flagged_clin:
        st.divider()
        st.markdown("#### ⚠️ Incomplete Clinical QC Records")
        for fc in flagged_clin:
            st.warning(f"**{fc.patient_anon_id}** ({fc.cohort}): {fc.missing_fields_summary}")

    db.close()
    st.divider()
    if st.button("Close Window", type="primary", use_container_width=True):
        st.rerun()


def render_login_gate() -> dict | None:
    """Blocks access to all lab modules until an authorized team member logs in."""
    if st.session_state.get("authenticated_user"):
        return st.session_state["authenticated_user"]

    render_opening_banner()

    _, col_center, _ = st.columns([1, 1.4, 1])
    with col_center:
        st.markdown(
            """
            <div style="background:#F4F9FA; padding:18px; border-radius:10px; border-top:4px solid #A63A32; border:1px solid #C5DCE0;">
                <h3 style="margin-top:0; color:#0F5C66;">AliquotOS — Authorized Operator Sign-In</h3>
                <p style="font-size:13px; color:#142022; margin-bottom:0;">
                    Data changes are logged with the selected operator name. Note: this interim version uses a shared lab passcode; individual sign-in arrives with AliquotOS v2.
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.write("")
        member_names = [m["name"] for m in TEAM_ROSTER]
        selected_name = st.selectbox("Select Your Name *", member_names, index=2)
        member_info = next(m for m in TEAM_ROSTER if m["name"] == selected_name)

        st.markdown(
            f"""
            <div style="background-color:#F0F7F8; border:1px solid #B8D8DC; border-left:4px solid #0F5C66;
                        border-radius:6px; padding:10px 14px; margin:6px 0 12px 0; color:#142022; font-size:13.5px;">
                <strong>Designation:</strong> {member_info['title']} &nbsp;|&nbsp;
                <strong>Access Level:</strong> <span style="color:#0F5C66; font-weight:700;">{member_info['role']}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        email_input = st.text_input("Operator Email", value=member_info["email"], disabled=True)
        passcode = st.text_input(
            "Lab Session Passcode *",
            type="password",
            placeholder="Enter lab passcode",
        )

        if st.button("Sign In & Unlock AliquotOS", type="primary", use_container_width=True):
            expected_code = ""
            try:
                expected_code = str(st.secrets.get("LAB_ACCESS_PASSCODE", "")).strip()
            except Exception:
                expected_code = ""
            expected_code = expected_code or os.getenv("LAB_ACCESS_PASSCODE", "").strip()
            if len(expected_code) < 12:
                st.error("Sign-in is disabled: LAB_ACCESS_PASSCODE is not configured (minimum 12 characters). Contact the administrator.")
            elif not hmac.compare_digest(passcode.strip().encode(), expected_code.encode()):
                st.error("Invalid Lab Session Passcode.")
            elif not email_input.strip():
                st.error("Operator email is required.")
            else:
                user_obj = {
                    "name": member_info["name"],
                    "title": member_info["title"],
                    "email": email_input.strip(),
                    "role": member_info["role"],
                }
                st.session_state["authenticated_user"] = user_obj
                st.session_state["show_startup_popup"] = True
                st.rerun()

    return None


def keep_session_awake():
    """Prevents Streamlit WebSocket & browser tab idle sleep during long lab runs."""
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


