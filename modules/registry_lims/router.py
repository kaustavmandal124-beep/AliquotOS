import streamlit as st
from modules.registry_lims.entity_registry import render_entity_registry
from modules.registry_lims.lineage_tree import render_lineage_tree
from modules.registry_lims.freezer_map import render_freezer_map


def render_registry_tab(current_user: dict):
    st.header("Sample Registry, Parent-Child Lineage & -80°C Cryobox / 96-Well Inventory")
    st.caption("Tracks sample ancestry (Blood -> Plasma -> cfDNA -> Library) and physical freezer coordinates.")

    t1, t2, t3 = st.tabs([
        "1. Register Entity / Derivative Sample",
        "2. Automated Parent-Child Lineage Tree",
        "3. Interactive Freezer Box / 96-Well Plate Map"
    ])
    with t1:
        render_entity_registry(current_user)
    with t2:
        render_lineage_tree()
    with t3:
        render_freezer_map(current_user)