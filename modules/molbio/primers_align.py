import re
import streamlit as st
from Bio.Seq import Seq
from Bio.SeqUtils import gc_fraction, MeltingTemp as mt
from Bio.Align import PairwiseAligner


def render_primers_and_assembly():
    st.subheader("Oligo / Primer Analyzer")
    oligo = re.sub(r"[^ACGTacgt]", "", st.text_input("Primer Sequence (5' -> 3')", value="GTTAGCGCTAGCTAGCGATCG")).upper()
    if len(oligo) >= 8:
        o1, o2, o3, o4 = st.columns(4)
        o1.metric("Length", f"{len(oligo)} nt")
        o2.metric("GC %", f"{gc_fraction(oligo)*100:.1f}%")
        o3.metric("Tm (NN)", f"{mt.Tm_NN(Seq(oligo)):.1f} C")
        o4.metric("3' GC Clamp", "Yes" if oligo[-1] in "GC" else "No")
        st.code(f"Reverse Complement: {Seq(oligo).reverse_complement()}", language="text")

    st.divider()
    st.subheader("Pairwise Alignment & Overlap Assembly")
    a1, a2 = st.columns(2)
    s1 = re.sub(r"[^ACGTacgt]", "", a1.text_area("Reference / Fragment 1", value="ATGCGATCGTAACCGTTAGCGCTAGCT", height=80)).upper()
    s2 = re.sub(r"[^ACGTacgt]", "", a2.text_area("Query / Fragment 2", value="CCGTTAGCGCTAGCTAGCGATCGTTAA", height=80)).upper()

    if s1 and s2:
        aln = PairwiseAligner().align(s1, s2)[0]
        st.metric("Alignment Score", f"{aln.score:.1f}")
        st.code(str(aln), language="text")

        overlap = 0
        for k in range(min(len(s1), len(s2)), 3, -1):
            if s1.endswith(s2[:k]):
                overlap = k
                break
        if overlap > 0:
            contig = s1 + s2[overlap:]
            st.success(f"Assembled Contig ({len(contig)} bp, {overlap} bp overlap):")
            st.code(contig, language="text")
        else:
            st.info("No >= 4 bp 3'->5' terminal overlap detected.")
