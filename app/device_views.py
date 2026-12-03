import streamlit as st


def inject_device_responsive_views():
    """Applies isolated mobile-only (@media max-width: 768px) layout rules while keeping
    desktop (>768px) scrolling and container geometry 100% native to Streamlit.
    """
    st.markdown(
        """
        <style>
        /* =========================================================
           DESKTOP VIEW (>= 769px): Native Streamlit Scroll & Layout
           Zero overrides on stAppViewContainer or section.main
           ========================================================= */
        @media (min-width: 769px) {
            .aliquot-desktop-only { display: block !important; }
            .aliquot-mobile-only { display: none !important; }
        }

        /* =========================================================
           MOBILE VIEW (<= 768px): Touch-Safe Layout Without Scroll Lock
           ========================================================= */
        @media (max-width: 768px) {
            .aliquot-desktop-only { display: none !important; }
            .aliquot-mobile-only { display: block !important; }

            /* Prevent rubber-band pull-to-refresh bounce without breaking upward scroll */
            html, body {
                overscroll-behavior-y: contain !important;
            }

            /* Compact main block padding on phone screens */
            [data-testid="stAppViewBlockContainer"] {
                padding-left: 0.75rem !important;
                padding-right: 0.75rem !important;
                padding-top: 2.6rem !important;
            }

            /* Horizontal swipeable radio module bar on mobile */
            div[role="radiogroup"][aria-orientation="horizontal"] {
                display: flex !important;
                flex-wrap: nowrap !important;
                overflow-x: auto !important;
                -webkit-overflow-scrolling: touch !important;
                gap: 6px !important;
                padding-bottom: 6px !important;
            }
            div[role="radiogroup"][aria-orientation="horizontal"] label {
                flex: 0 0 auto !important;
                white-space: nowrap !important;
                background-color: #F4F9FA !important;
                border: 1px solid #BFD8DC !important;
                border-radius: 6px !important;
                padding: 6px 10px !important;
            }

            /* Touch-friendly full-width buttons & inputs on phones */
            .stButton > button {
                min-height: 42px !important;
                font-size: 14px !important;
            }
            [data-testid="stMetric"] {
                padding: 8px 10px !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
