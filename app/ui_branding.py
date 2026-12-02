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


def _img_to_base64(path: str) -> str:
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

        /* Navigation Tabs */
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

        /* Expanders & Metric Cards */
        [data-testid="stExpander"] {
            background-color: #F9FCFC !important;
            border: 1px solid #C5DCE0 !important;
            border-radius: 6px;
        }
        [data-testid="stMetric"] {
            background-color: #F4F9FA !important;
            border-left: 4px solid #A63A32 !important;
            border