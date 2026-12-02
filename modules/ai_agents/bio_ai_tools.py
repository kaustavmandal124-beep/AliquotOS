import io
import re
import requests
import streamlit as st
import pandas as pd


def render_bio_ai_tools():
    st.subheader("AI Instrument Table Extractor & ESMFold / AlphaFold 3D Predictor")
    t_ext, t_fold = st.tabs(["1. Raw Instrument / Paper Table Extractor", "2. ESMFold & AlphaFold 3D Structure API"])

    with t_ext:
        st.caption("Paste messy tab/comma/space-delimited qPCR, ddPCR, or ELISA readout text to normalize into a clean table.")
        raw_txt = st.text_area(
            "Paste Raw Text / Table",
            value="Sample_ID\tTarget\tCopies_per_uL\tMethylation_Pct\nPD-CRC-001\tSEPT9\t42.5\t78.4\nPD-CRC-002\tSEPT9\t1.2\t3.1\nPD-POL-001\tSEPT9\t14.8\t34.0",
            height=130
        )
        if st.button("Extract & Normalize Table", type="primary") and raw_txt.strip():
            lines = [ln.strip() for ln in raw_txt.strip().splitlines() if ln.strip()]
            normalized_lines = [re.sub(r"[\t|,;]+|\s{2,}", ",", ln) for ln in lines]
            try:
                df_parsed = pd.read_csv(io.StringIO("\n".join(normalized_lines)))
                st.success(f"Extracted {len(df_parsed)} rows × {len(df_parsed.columns)} columns!")
                edited = st.data_editor(df_parsed, num_rows="dynamic", use_container_width=True)
                st.download_button("Download Clean CSV", edited.to_csv(index=False).encode("utf-8"), "extracted_table.csv", "text/csv")
            except Exception as e:
                st.error(f"Could not parse table structure: {e}")

    with t_fold:
        st.caption("Predict 3D protein structure (PDB) directly from an amino acid sequence via Meta ESMFold API, or fetch AlphaFold DB structures by UniProt ID.")
        mode = st.radio("Structure Source", ["ESMFold De Novo Prediction (Amino Acid Sequence)", "AlphaFold DB Lookup (UniProt ID)"], horizontal=True)

        if mode.startswith("ESMFold"):
            aa_seq = st.text_area(
                "Enter Protein Amino Acid Sequence (Max ~400 aa for instant API)",
                value="MEEPQSDPSVEPPLSQETFSDLWKLLPENNVLSPLPSQAMDDLMLSPDDIEQWFTEDPGPDEAPRMPEAAPPVAPAPAAPTPAAPAPAPSWPLSSSVPSQKTYQGSYGFRLGFLHSGTAKSVTCTYSPALNKMFCQLAKTCPVQLWVDSTPPPGTRVRAMAIYKQSQHMTEVVRRCPHHERCSDSDGLAPPQHLIRVEGNLRVEYLDDRNTFRHSVVVPYEPPEVGSDCTTIHYNYMCNSSCMGGMNRRPILTIITLEDSSGNLLGRNSFEVRVCACPGRDRRTEEENLRKKGEPHHELPPGSTKRALPNNT",
                height=110
            )
            clean_aa = re.sub(r"[^ACDEFGHIKLMNPQRSTVWYacdefghiklmnpqrstvwy]", "", aa_seq).upper()
            if st.button("Fold Sequence with ESMFold API", type="primary") and clean_aa:
                with st.spinner("Querying ESMFold API (api.esmatlas.com)..."):
                    try:
                        resp = requests.post("https://api.esmatlas.com/foldSequence/v1/pdb/", data=clean_aa, timeout=45)
                        if resp.status_code == 200 and "ATOM" in resp.text:
                            st.success(f"Folded {len(clean_aa)} aa structure successfully!")
                            st.download_button("Download Predicted .PDB File", resp.text.encode("utf-8"), "esmfold_prediction.pdb", "chemical/x-pdb")
                            st.code("\n".join(resp.text.splitlines()[:25]), language="text")
                        else:
                            st.error(f"ESMFold API returned status {resp.status_code}: {resp.text[:200]}")
                    except Exception as e:
                        st.error(f"Connection error: {e}")
        else:
            uniprot_id = st.text_input("UniProt Accession ID", value="P04637", help="e.g., P04637 for Human TP53")
            if st.button("Fetch AlphaFold DB Structure", type="primary") and uniprot_id.strip():
                uid = uniprot_id.strip().upper()
                af_url = f"https://alphafold.ebi.ac.uk/files/AF-{uid}-F1-model_v4.pdb"
                try:
                    r = requests.get(af_url, timeout=20)
                    if r.status_code == 200:
                        st.success(f"Fetched AlphaFold model for `{uid}`!")
                        st.download_button(f"Download AF-{uid}.pdb", r.content, f"AF-{uid}-F1.pdb", "chemical/x-pdb")
                        st.link_button("Open Interactive 3D Viewer on AlphaFold EBI", f"https://alphafold.ebi.ac.uk/entry/{uid}")
                    else:
                        st.warning(f"No AlphaFold v4 model found for `{uid}` (HTTP {r.status_code}).")
                except Exception as e:
                    st.error(f"AlphaFold lookup error: {e}")