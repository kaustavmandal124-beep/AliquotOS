import io
import re
import streamlit as st
import matplotlib.pyplot as plt
from Bio.Seq import Seq
from Bio import Entrez, SeqIO
from Bio.SeqUtils import gc_fraction
from dna_features_viewer import GraphicFeature, GraphicRecord, CircularGraphicRecord
from database.models import SessionLocal, BioEntity, ProjectWorkspace

Entrez.email = "pdtect@gmail.com"


def _plot_construct(seq_str: str, title: str, circular: bool = True):
    clean = re.sub(r"[^ACGTacgt]", "", seq_str).upper()
    if len(clean) < 10:
        st.warning("Sequence too short to map.")
        return

    enzymes = {
        "EcoRI": "GAATTC", "BamHI": "GGATCC", "HindIII": "AAGCTT",
        "NotI": "GCGGCCGC", "XhoI": "CTCGAG", "NheI": "GCTAGC",
        "SalI": "GTCGAC", "SmaI": "CCCGGG", "KpnI": "GGTACC"
    }
    features = []
    for enz, motif in enzymes.items():
        for m in re.finditer(motif, clean):
            features.append(GraphicFeature(start=m.start(), end=m.end(), strand=+1, color="#ffd166", label=enz))

    step = max(50, len(clean) // 12)
    for i in range(0, len(clean) - step, step):
        chunk = clean[i:i + step]
        cpg_oe = (chunk.count("CG") * len(chunk)) / max(1, (chunk.count("C") * chunk.count("G")))
        if cpg_oe > 0.6 and gc_fraction(chunk) > 0.5:
            features.append(GraphicFeature(start=i, end=i + step, strand=+1, color="#06d6a0", label="CpG_Island"))

    cls = CircularGraphicRecord if circular else GraphicRecord
    rec = cls(sequence_length=len(clean), features=features)
    ax, _ = rec.plot(figure_width=7.5)
    ax.set_title(f"{title} ({len(clean)} bp)")
    st.pyplot(ax.figure)
    plt.close(ax.figure)


def render_sequence_plasmid(current_user: dict):
    db = SessionLocal()
    projects = [p.project_name for p in db.query(ProjectWorkspace).all()] or ["CRC_Liquid_Biopsy"]

    c_left, c_right = st.columns([1.2, 1.3])
    with c_left:
        st.subheader("Create, Upload, or Import Sequence")
        target_proj = st.selectbox("Save to Project Folder", projects, key="mb_proj")
        src = st.radio("Source", ["Manual Entry", "Upload FASTA / GenBank", "NCBI GenBank / Chromosomal Region"], horizontal=True)
        seq_name = st.text_input("Sequence / Construct Name", value="SEPT9_Promoter")
        seq_type = st.selectbox("Molecule Type", ["DNA", "RNA", "Amino_Acid", "Oligo", "Plasmid"])
        raw_seq = ""

        if src == "Manual Entry":
            raw_seq = st.text_area(
                "Paste Sequence (5' -> 3')",
                value="GCGCCCGCGGCCGGCCAGCTCCGGCGCCGCGCACGGTTTGAGCGCCCGACGCGGCCGAGGCGGCCGGAGTCCCGAGCTAGCCCCGGCGCCGCCGCC",
                height=130
            )
        elif src == "Upload FASTA / GenBank":
            up = st.file_uploader("Upload .fasta, .fa, .gb, or .txt", type=["fasta", "fa", "gb", "gbk", "txt"])
            if up:
                txt = up.getvalue().decode("utf-8", errors="ignore")
                fmt = "genbank" if up.name.endswith((".gb", ".gbk")) else "fasta"
                try:
                    parsed = next(SeqIO.parse(io.StringIO(txt), fmt))
                    seq_name = parsed.id
                    raw_seq = str(parsed.seq)
                except Exception:
                    raw_seq = txt
        else:
            acc = st.text_input("NCBI Accession / RefSeq Chromosome ID", value="NC_000017.11")
            r1, r2 = st.columns(2)
            s_start = r1.number_input("Start (bp)", min_value=1, value=7668402)
            s_stop = r2.number_input("Stop (bp)", min_value=2, value=7668650)
            if st.button("Fetch Region from NCBI"):
                try:
                    h = Entrez.efetch(db="nucleotide", id=acc.strip(), rettype="fasta", retmode="text", seq_start=int(s_start), seq_stop=int(s_stop))
                    rec = SeqIO.read(h, "fasta")
                    st.session_state["ncbi_seq"] = str(rec.seq)
                    st.success(f"Fetched {len(rec.seq)} bp from {acc}")
                except Exception as e:
                    st.error(f"NCBI error: {e}")
            raw_seq = st.text_area("Fetched Sequence", value=st.session_state.get("ncbi_seq", ""), height=110)

        if st.button("Save Sequence to Project", type="primary") and raw_seq.strip():
            clean_s = "".join(raw_seq.split()).upper()
            reg_id = f"SEQ-{seq_name.strip().replace(' ', '_')}-{len(clean_s)}bp"
            if not db.query(BioEntity).filter_by(registry_id=reg_id).first():
                db.add(BioEntity(
                    registry_id=reg_id, name=seq_name.strip(), entity_type=seq_type,
                    project_name=target_proj, sequence_data=clean_s,
                    metadata_json={"created_by": current_user["email"], "length": len(clean_s)}
                ))
                db.commit()
                st.success(f"Saved `{reg_id}` under `{target_proj}`!")
            else:
                st.warning("Sequence ID already exists in registry.")

    with c_right:
        st.subheader("Plasmid / Linear Map")
        topo = st.radio("Topology", ["Circular Plasmid Map", "Linear Map"], horizontal=True)
        if raw_seq.strip() and seq_type in ["DNA", "Plasmid", "Oligo"]:
            dna = re.sub(r"[^ACGTacgt]", "", raw_seq).upper()
            if dna:
                m1, m2, m3 = st.columns(3)
                m1.metric("Length", f"{len(dna)} bp")
                m2.metric("GC %", f"{gc_fraction(dna)*100:.1f}%")
                m3.metric("CpGs", str(dna.count("CG")))
                _plot_construct(dna, seq_name, circular=("Circular" in topo))
                st.code(f"Complement (3'->5'): {str(Seq(dna).complement())[:250]}", language="text")
    db.close()