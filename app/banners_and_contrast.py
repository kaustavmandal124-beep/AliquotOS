import os
import base64
import streamlit as st

ASSETS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "assets"))
COMPANY_LOGO_PATH = os.path.join(ASSETS_DIR, "plasmadtect_logo.png")
CREATOR_LOGO_PATH = os.path.join(ASSETS_DIR, "creator_logo.png")


@st.cache_data(show_spinner=False)
def _cached_logo_b64(path: str) -> str:
    if os.path.exists(path):
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    return ""


def inject_banner_and_contrast_css():
    """Enforces strict contrast across all screens, banners, metric pills, alert boxes, and modal dialogs:
    - White text ONLY inside dark brick/teal banners and the dark teal sidebar.
    - Crisp light background (#FFFFFF / #F4F9FA) with dark ink text (#142022) on main views, metrics, alerts, and @st.dialog modals.
    """
    st.markdown(
        """
        <style>
        /* Base Light Canvas */
        .stApp, [data-testid="stAppViewContainer"], [data-testid="stHeader"] {
            background-color: #FFFFFF !important;
            color: #142022 !important;
        }

        /* Header Navigation & Sidebar Toggle Buttons */
        [data-testid="stHeader"] button,
        [data-testid="stHeader"] svg,
        [data-testid="stExpandSidebarButton"],
        [data-testid="stExpandSidebarButton"] svg,
        [data-testid="collapsedControl"],
        [data-testid="collapsedControl"] button,
        [data-testid="collapsedControl"] svg {
            color: #0F292E !important;
            fill: #0F292E !important;
            stroke: #0F292E !important;
        }

        /* Main Area Text: Strictly Dark on Light */
        [data-testid="stAppViewContainer"] p,
        [data-testid="stAppViewContainer"] label,
        [data-testid="stAppViewContainer"] li,
        [data-testid="stAppViewContainer"] small,
        [data-testid="stCaptionContainer"],
        [data-testid="stMarkdownContainer"] p,
        [data-testid="stMarkdownContainer"] li {
            color: #142022 !important;
        }

        [data-testid="stAppViewContainer"] h1,
        [data-testid="stAppViewContainer"] h2,
        [data-testid="stAppViewContainer"] h3,
        [data-testid="stAppViewContainer"] h4 {
            color: #0F5C66 !important;
            font-weight: 700 !important;
        }

        /* Fix st.metric Cards, Truncation & Dark-Green Delta Pills */
        [data-testid="stMetric"] {
            background-color: #F4F9FA !important;
            border: 1px solid #C5DCE0 !important;
            border-left: 4px solid #0F5C66 !important;
            border-radius: 8px !important;
            padding: 10px 12px !important;
        }
        [data-testid="stMetricLabel"],
        [data-testid="stMetricLabel"] * {
            color: #3A4B4E !important;
            font-size: 12.5px !important;
            font-weight: 700 !important;
            white-space: normal !important;
            overflow: visible !important;
        }
        [data-testid="stMetricValue"],
        [data-testid="stMetricValue"] * {
            color: #0F292E !important;
            font-size: 1.35rem !important;
            font-weight: 800 !important;
            white-space: normal !important;
            overflow: visible !important;
            text-overflow: unset !important;
            line-height: 1.25 !important;
        }
        [data-testid="stMetricDelta"],
        [data-testid="stMetricDelta"] > div {
            background-color: #E0F2F1 !important;
            color: #0F5C66 !important;
            border: 1px solid #9CC6CC !important;
            border-radius: 12px !important;
            padding: 2px 8px !important;
            font-size: 11.5px !important;
            font-weight: 700 !important;
            white-space: normal !important;
            overflow: visible !important;
            width: fit-content !important;
        }
        [data-testid="stMetricDelta"] *,
        [data-testid="stMetricDelta"] svg {
            color: #0F5C66 !important;
            fill: #0F5C66 !important;
        }

        /* Fix @st.dialog Pop-Up Modals (Force Crisp Light Surface + High-Contrast Text) */
        [data-testid="stDialog"] > div,
        [role="dialog"],
        [role="dialog"] > div {
            background-color: #FFFFFF !important;
            color: #142022 !important;
            border: 2px solid #0F5C66 !important;
            border-top: 5px solid #A63A32 !important;
            border-radius: 12px !important;
        }
        [role="dialog"] h1,
        [role="dialog"] h2,
        [role="dialog"] h3,
        [role="dialog"] h4,
        [role="dialog"] [data-testid="stDialogHeader"],
        [role="dialog"] [data-testid="stDialogHeader"] * {
            color: #0F5C66 !important;
            background-color: transparent !important;
        }
        [role="dialog"] p,
        [role="dialog"] span,
        [role="dialog"] small,
        [role="dialog"] label,
        [role="dialog"] [data-testid="stCaptionContainer"],
        [role="dialog"] [data-testid="stMarkdownContainer"] p {
            color: #142022 !important;
        }
        [role="dialog"] code {
            background-color: #EAF3F4 !important;
            color: #0F5C66 !important;
            padding: 2px 6px !important;
            border-radius: 4px !important;
        }
        [role="dialog"] button[aria-label="Close"],
        [role="dialog"] button[aria-label="Close"] svg {
            color: #142022 !important;
            fill: #142022 !important;
        }

        /* Dark Banner Text Protection: Strictly White on Dark Gradient */
        .aliquot-dark-banner,
        .aliquot-dark-banner span,
        .aliquot-dark-banner div,
        .aliquot-banner-title,
        .aliquot-banner-sub {
            color: #FFFFFF !important;
        }

        /* White Architect Card Inside Banner: Strictly Dark Text on White Card */
        .aliquot-architect-card,
        .aliquot-architect-card span,
        .aliquot-architect-card div {
            background-color: #FFFFFF !important;
            color: #142022 !important;
        }
        .aliquot-architect-role { color: #A63A32 !important; }
        .aliquot-architect-name { color: #0F5C66 !important; }
        .aliquot-architect-sub  { color: #3A4B4E !important; }

        /* Fix Streamlit Alert Boxes (st.info, st.warning, st.success, st.error) */
        [data-testid="stAlert"],
        [data-testid="stAlert"] > div,
        [data-baseweb="notification"] {
            background-color: #EEF7F8 !important;
            color: #0F292E !important;
            border: 1px solid #9CC6CC !important;
            border-left: 5px solid #0F5C66 !important;
            border-radius: 6px !important;
        }
        [data-testid="stAlert"] p,
        [data-testid="stAlert"] span,
        [data-testid="stAlert"] strong,
        [data-testid="stAlert"] code,
        [data-baseweb="notification"] div,
        [data-baseweb="notification"] p,
        [data-baseweb="notification"] span {
            color: #0F292E !important;
            background-color: transparent !important;
        }

        /* Inputs & Dropdowns */
        [data-testid="stAppViewContainer"] input,
        [data-testid="stAppViewContainer"] textarea,
        [data-testid="stAppViewContainer"] select,
        [data-testid="stAppViewContainer"] div[data-baseweb="select"] > div,
        [data-testid="stAppViewContainer"] div[data-baseweb="input"] > div {
            background-color: #FFFFFF !important;
            color: #142022 !important;
            border: 1.5px solid #0F5C66 !important;
        }

        /* Sidebar: Deep Teal Background with White Text */
        [data-testid="stSidebar"] {
            background-color: #0F5C66 !important;
            border-right: 3px solid #A63A32 !important;
        }
        [data-testid="stSidebar"] p,
        [data-testid="stSidebar"] span,
        [data-testid="stSidebar"] label,
        [data-testid="stSidebar"] h1,
        [data-testid="stSidebar"] h2,
        [data-testid="stSidebar"] h3,
        [data-testid="stSidebar"] small,
        [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {
            color: #FFFFFF !important;
        }
        [data-testid="stSidebar"] input,
        [data-testid="stSidebar"] div[data-baseweb="select"] > div {
            background-color: #093E45 !important;
            color: #FFFFFF !important;
            border: 1px solid #4CA3AE !important;
        }
        [data-testid="stSidebar"] [data-testid="stAlert"],
        [data-testid="stSidebar"] [data-testid="stAlert"] > div {
            background-color: #093E45 !important;
            border-left: 4px solid #F4A261 !important;
        }
        [data-testid="stSidebar"] [data-testid="stAlert"] p,
        [data-testid="stSidebar"] [data-testid="stAlert"] span {
            color: #FFFFFF !important;
        }

        /* Primary & Secondary Buttons (Both Main Page & Inside Modals) */
        .stButton > button[kind="primary"],
        button[data-testid="baseButton-primary"],
        [role="dialog"] button[kind="primary"] {
            background-color: #A63A32 !important;
            color: #FFFFFF !important;
            border: 1px solid #872824 !important;
            border-radius: 6px !important;
            font-weight: 600 !important;
        }
        .stButton > button[kind="primary"] p,
        button[data-testid="baseButton-primary"] p,
        [role="dialog"] button[kind="primary"] p {
            color: #FFFFFF !important;
        }
        .stButton > button[kind="secondary"],
        button[data-testid="baseButton-secondary"] {
            background-color: #EEF6F7 !important;
            color: #0F5C66 !important;
            border: 1.5px solid #0F5C66 !important;
            border-radius: 6px !important;
            font-weight: 600 !important;
        }
        .stButton > button[kind="secondary"] p {
            color: #0F5C66 !important;
        }

        /* Tabs */
        .stTabs [data-baseweb="tab-list"] {
            gap: 6px;
            background-color: #EAF3F4;
            padding: 6px;
            border-radius: 8px;
            border-bottom: 2px solid #0F5C66;
        }
        .stTabs [data-baseweb="tab"] {
            background-color: #FFFFFF !important;
            border: 1px solid #BFD8DC !important;
            border-radius: 5px;
            padding: 8px 14px;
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

        /* Left Slide-Out Patient Drawer Styling */
        .aliquot-left-drawer {
            background-color: #F7FBFC;
            border: 2px solid #0F5C66;
            border-left: 6px solid #A63A32;
            border-radius: 8px;
            padding: 16px;
            box-shadow: 4px 0 18px rgba(15, 92, 102, 0.16);
            animation: slideInFromLeft 0.22s ease-out;
        }
        @keyframes slideInFromLeft {
            from { opacity: 0; transform: translateX(-24px); }
            to   { opacity: 1; transform: translateX(0); }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_clean_top_banner():
    """Renders the clean ASCII top banner with guaranteed white-on-dark and dark-on-light contrast."""
    comp_b64 = _cached_logo_b64(COMPANY_LOGO_PATH)
    creat_b64 = _cached_logo_b64(CREATOR_LOGO_PATH)

    comp_html = (
        f'<img src="data:image/png;base64,{comp_b64}" style="height:58px; border-radius:8px; background:#FFFFFF; padding:4px;" />'
        if comp_b64
        else '<div style="width:54px;height:54px;border-radius:8px;background:#0F5C66;color:#FFFFFF;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:20px;">PD</div>'
    )
    creat_html = (
        f'<img src="data:image/png;base64,{creat_b64}" style="height:56px;width:56px;border-radius:10px;border:2px solid #0F5C66;object-fit:contain;background:#FFFFFF;padding:2px;" />'
        if creat_b64
        else '<div style="width:52px;height:52px;border-radius:10px;background:#0F5C66;color:#FFFFFF;border:2px solid #A63A32;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:18px;">KM</div>'
    )

    st.markdown(
        f"""
        <div class="aliquot-dark-banner" style="
            background: linear-gradient(90deg, #A63A32 0%, #8E2F28 68%, #0F5C66 100%);
            padding: 14px 20px;
            border-radius: 10px;
            margin-bottom: 14px;
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 12px;
            box-shadow: 0 3px 10px rgba(166, 58, 50, 0.25);
        ">
            <div style="display:flex; align-items:center; gap:14px; flex:1 1 260px;">
                {comp_html}
                <div>
                    <span class="aliquot-banner-title" style="display:block; color:#FFFFFF !important; font-size:21px; font-weight:800; line-height:1.2;">
                        PlasmaDtect Pvt. Ltd. - AliquotOS
                    </span>
                    <span class="aliquot-banner-sub" style="display:block; color:#FFFFFF !important; font-size:12.5px; margin-top:3px;">
                        Liquid Biopsy | ctDNA Methylation | Clinical Biobanking &amp; Molecular Suite
                    </span>
                </div>
            </div>
            <div class="aliquot-architect-card" style="
                background-color:#FFFFFF !important;
                padding:8px 14px;
                border-radius:10px;
                border-left:5px solid #0F5C66;
                display:flex;
                align-items:center;
                gap:12px;
                box-shadow:0 2px 6px rgba(0,0,0,0.15);
            ">
                {creat_html}
                <div style="text-align:left; background:#FFFFFF !important;">
                    <span class="aliquot-architect-role" style="display:block; color:#A63A32 !important; font-size:10px; font-weight:800; text-transform:uppercase; letter-spacing:0.06em;">
                        Platform Architect
                    </span>
                    <span class="aliquot-architect-name" style="display:block; color:#0F5C66 !important; font-size:15px; font-weight:800; line-height:1.2;">
                        Kaustav Mandal
                    </span>
                    <span class="aliquot-architect-sub" style="display:block; color:#3A4B4E !important; font-size:11px; font-weight:600;">
                        Associate Scientist
                    </span>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )