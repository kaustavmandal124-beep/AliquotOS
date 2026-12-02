import streamlit as st
import plotly.graph_objects as go
from database.models import SessionLocal, BioEntity


def render_lineage_tree():
    st.subheader("Sample Ancestry & Derivative Lineage Map")
    db = SessionLocal()
    entities = db.query(BioEntity).all()
    db.close()

    if not entities:
        st.info("Register at least one root sample and derivative sample in Tab 1 to view lineage trees.")
        return

    id_map = {e.id: e for e in entities}
    labels, parents, hover_texts = [], [], []

    for e in entities:
        labels.append(f"{e.registry_id}\n[{e.entity_type}]")
        if e.parent_id and e.parent_id in id_map:
            p = id_map[e.parent_id]
            parents.append(f"{p.registry_id}\n[{p.entity_type}]")
        else:
            parents.append("")
        notes = (e.metadata_json or {}).get("notes", "No metadata")
        hover_texts.append(f"{e.name}<br>Type: {e.entity_type}<br>Notes: {notes}")

    fig = go.Figure(go.Treemap(
        labels=labels, parents=parents, text=hover_texts,
        hoverinfo="label+text", marker=dict(colorscale="Tealgrn")
    ))
    fig.update_layout(margin=dict(t=20, l=10, r=10, b=10), height=450)
    st.plotly_chart(fig, use_container_width=True)