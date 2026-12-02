import streamlit as st
from modules.molbio.sequence_plasmid import render_sequence_plasmid
from modules.molbio.bisulfite_mapper import render_bisulfite_mapper
from modules.molbio.primers_align import render_primers_and_assembly


def render_molbio_tab(current_user: dict):
    st.header("Molecular Biology Suite, Plasmid Mapper & Bisulfite Simulator")
    st.caption("GenBank / Chromosomal import, circular plasmid maps, bisulfite conversion readout, and primer/assembly tools.")

    t1, t2, t3 = st.tabs([
        "1. Sequence Studio, NCBI Import & Plasmid Map",
        "2. Bisulfite Conversion & Methylation Mapper",
        "3. Oligo Designer, Alignment & Assembly"
    ])
    with t1:
        render_sequence_plasmid(current_user)
    with t2:
        render_bisulfite_mapper()
    with t3:
        render_primers_and_assembly()