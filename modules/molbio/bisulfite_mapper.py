import re
import streamlit as st
import pandas as pd
from Bio.Seq import Seq


def render_bisulfite_mapper():
    st.subheader("Bisulfite Conversion, Methylation Pattern & Sequencing Readout Mapper")
    st.caption("Unmethylated C -> U -> T during PCR; methylated 5mCpG remains protected as C.")

    bs_in = st.text_area("Original Genomic DNA Sequence (5' -> 3')", value="ATGCGATCGTAACCGTTAGCGCTAGCTAGCGATCG", height=85)
    clean_bs = re.sub(r"[^ACGTacgt]", "", bs_in).upper()
    if not clean_bs:
        return

    cpg_positions = [m.start() for m in re.finditer("CG", clean_bs)]
    st.markdown(f"**Detected {len(cpg_positions)} CpG site(s)** at 1-based positions: `{[p+1 for p in cpg_positions]}`")

    mode = st.radio(
        "Methylation Pattern",
        ["100% Hypermethylated (All CpGs = 5mC)", "0% Unmethylated (All Cs -> T)", "Custom CpG Pattern"],
        horizontal=True
    )

    meth_set = set()
    if mode.startswith("100%"):
        meth_set = set(cpg_positions)
    elif mode.startswith("Custom") and cpg_positions:
        cols = st.columns(min(8, max(1, len(cpg_positions))))
        for idx, pos in enumerate(cpg_positions):
            if cols[idx % len(cols)].checkbox(f"CpG @{pos+1}", value=(idx % 2 == 0), key=f"bs_cpg_{pos}"):
                meth_set.add(pos)

    annot, bs_strand, pcr_read, map_rows = [], [], [], []
    for i, base in enumerate(clean_bs):
        if base == "C":
            if i in meth_set:
                annot.append("[5mCG]" if i + 1 < len(clean_bs) and clean_bs[i + 1] == "G" else "[5mC]")
                bs_strand.append("C")
                pcr_read.append("C")
                map_rows.append({"Pos": i + 1, "Context": "CpG (5mC)", "Orig": "C", "Bisulfite": "C", "Sequencer_Read": "C (Protected)"})
            else:
                ctx = "CpG (Unmeth)" if (i + 1 < len(clean_bs) and clean_bs[i + 1] == "G") else "Non-CpG (CHH/CHG)"
                annot.append("c")
                bs_strand.append("U")
                pcr_read.append("T")
                map_rows.append({"Pos": i + 1, "Context": ctx, "Orig": "C", "Bisulfite": "U", "Sequencer_Read": "T (Converted)"})
        else:
            annot.append(base)
            bs_strand.append(base)
            pcr_read.append(base)

    pcr_str = "".join(pcr_read)
    total_c = clean_bs.count("C")
    conv_c = sum(1 for r in map_rows if r["Sequencer_Read"].startswith("T"))
    conv_rate = (conv_c / max(1, total_c - len(meth_set))) * 100

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total Cytosines", total_c)
    k2.metric("Protected 5mCpGs", len(meth_set))
    k3.metric("C -> T Converted", conv_c)
    k4.metric("Conversion Rate", f"{conv_rate:.1f}%")

    st.markdown("**1. Original Sequence (`[5mCG]` = Methylated, `c` = Unmethylated):**")
    st.code("".join(annot), language="text")
    st.markdown("**2. Post-Bisulfite Treatment Strand (`C -> U`):**")
    st.code("".join(bs_strand), language="text")
    st.markdown("**3. Final PCR / Sequencer Readout (5' -> 3', `U -> T`):**")
    st.code(pcr_str, language="text")
    st.markdown("**4. Reverse-Complement Bisulfite Strand (3' -> 5'):**")
    st.code(str(Seq(pcr_str).reverse_complement()), language="text")

    with st.expander("Base-by-Base Conversion Mapping Table"):
        st.dataframe(pd.DataFrame(map_rows), use_container_width=True)