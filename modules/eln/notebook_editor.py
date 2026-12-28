import json
import os
import re
import shutil
from datetime import datetime
import streamlit as st
import streamlit.components.v1 as components

_WORD_COMP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "word_component")
_WORD_COMP = components.declare_component("aliquotos_word_editor", path=_WORD_COMP_DIR)
from database.models import (
    SessionLocal, ELNEntry, ELNVersionLog, ClinicalIntakeRecord, BioEntity, backup_after_commit
)
from app.audit_logger import log_activity

F_VAULT = r"F:\AliquotOS_Vault"
E_VAULT = r"E:\AliquotOS_Temp_Vault"


def _template_store_path() -> str:
    root = F_VAULT if os.path.exists("F:\\") else E_VAULT
    os.makedirs(root, exist_ok=True)
    return os.path.join(root, "eln_word_templates.json")


def _load_templates() -> dict:
    p = _template_store_path()
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def _save_templates(templates: dict) -> None:
    p = _template_store_path()
    with open(p, "w", encoding="utf-8") as f:
        json.dump(templates, f, indent=2, ensure_ascii=False)
    if os.path.exists("E:\\") and p.startswith("F:\\"):
        try:
            os.makedirs(E_VAULT, exist_ok=True)
            shutil.copy2(p, os.path.join(E_VAULT, "eln_word_templates.json"))
        except Exception:
            pass


def _extract_mentions_from_html(html_str: str, known_ids: list[str]) -> list[str]:
    if not html_str:
        return []
    plain = re.sub(r"<[^>]+>", " ", html_str)
    found = []
    for kid in sorted(known_ids, key=len, reverse=True):
        if kid == "None":
            continue
        if re.search(r"@" + re.escape(kid) + r"(?=$|[\s,.;:)\]])", plain, flags=re.IGNORECASE):
            if kid not in found:
                found.append(kid)
    for m in re.findall(r"@([A-Za-z0-9_\-]+)", plain):
        clean_m = m.rstrip("-_,.")
        if clean_m:
            exact = next((k for k in known_ids if k.lower() == clean_m.lower()), clean_m)
            if exact not in found:
                found.append(exact)
    return found


def render_notebook_editor(current_user: dict, selected_project: str, chosen_label: str) -> str:
    db = SessionLocal()
    is_new = chosen_label.startswith("+ Create New")

    # Gather all clinical samples and BioEntity derivatives for live @Sample autocomplete
    sample_catalog = []
    known_ids = []
    for r in db.query(ClinicalIntakeRecord).order_by(ClinicalIntakeRecord.patient_anon_id).all():
        known_ids.append(r.patient_anon_id)
        sample_catalog.append({
            "id": r.patient_anon_id,
            "meta": f"{r.cohort or 'Cohort'} | {r.qc_status or 'Pending'}",
        })
    for e in db.query(BioEntity).order_by(BioEntity.registry_id).all():
        if e.registry_id not in known_ids:
            known_ids.append(e.registry_id)
            sample_catalog.append({
                "id": e.registry_id,
                "meta": f"{e.entity_type} | {e.project_name or ''}",
            })

    existing_entry = None
    if not is_new:
        exp_code_target = chosen_label.split("|")[0].strip()
        existing_entry = db.query(ELNEntry).filter_by(experiment_code=exp_code_target).first()

    if existing_entry:
        exp_code = existing_entry.experiment_code
        init_title = existing_entry.title
        init_html = existing_entry.content_markdown or "<p>Start typing your experiment notes, protocol, or type <b>@</b> to link a sample...</p>"
        if not init_html.strip().startswith("<"):
            init_html = "<p>" + init_html.replace("\n", "<br>") + "</p>"
    else:
        if "eln_new_exp_code" not in st.session_state:
            st.session_state["eln_new_exp_code"] = f"EXP-{datetime.now().strftime('%y%m%d-%H%M%S')}"
        exp_code = st.session_state["eln_new_exp_code"]
        init_title = ""
        init_html = "<p>Start typing your experiment notes, protocol, or type <b>@</b> to tag a sample...</p>"

    operator_default = current_user.get("full_name") or current_user.get("email", "Lab Operator")
    last_stamp = ""
    if existing_entry and isinstance(existing_entry.comments_json, dict):
        last_stamp = existing_entry.comments_json.get("login_stamp", "")
    if not last_stamp:
        last_stamp = f"Account: {current_user.get('email')} | Operator: {operator_default} | Created: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"

    h1, h2 = st.columns([2.4, 1.2])
    title_val = h1.text_input(
        "Document Title",
        value=init_title,
        placeholder="e.g., Bisulfite Conversion & Methylation qPCR Run 01",
        key=f"word_title_{exp_code}",
    )
    entered_by = h2.text_input(
        "Operator Login Stamp",
        value=operator_default,
        key=f"word_op_{exp_code}",
    )

    templates_dict = _load_templates()

    # Build the self-contained MS Word-like Rich Document Editor inside a single unified canvas
    doc_payload_json = json.dumps({
        "exp_code": exp_code,
        "stamp": last_stamp,
        "initial_html": init_html,
        "samples": sample_catalog,
        "templates": templates_dict,
    })

    word_html = f"""
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; font-family: 'Segoe UI', Calibri, Arial, sans-serif; }}
  body {{ margin: 0; padding: 0; background: #F1F5F9; }}
  .word-shell {{
    border: 1px solid #CBD5E1;
    border-radius: 10px;
    background: #F8FAFC;
    overflow: hidden;
    box-shadow: 0 2px 8px rgba(15, 23, 42, 0.06);
  }}
  .ribbon {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: center;
    padding: 8px 12px;
    background: #FFFFFF;
    border-bottom: 1px solid #CBD5E1;
    position: sticky;
    top: 0;
    z-index: 50;
  }}
  .ribbon button, .ribbon select {{
    border: 1px solid #CBD5E1;
    background: #F8FAFC;
    color: #1E293B;
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }}
  .ribbon button:hover {{ background: #E2E8F0; }}
  .ribbon button.primary {{
    background: #0F5C66;
    color: #FFFFFF;
    border-color: #0F5C66;
  }}
  .ribbon button.primary:hover {{ background: #0B464E; }}
  .ribbon .sep {{ width: 1px; height: 22px; background: #CBD5E1; margin: 0 2px; }}

  .page-container {{
    padding: 18px 22px;
    max-height: 760px;
    overflow-y: auto;
    background: #E2E8F0;
  }}
  .word-page {{
    background: #FFFFFF;
    min-height: 640px;
    max-width: 960px;
    margin: 0 auto;
    padding: 28px 36px;
    border: 1px solid #CBD5E1;
    box-shadow: 0 4px 14px rgba(15, 23, 42, 0.08);
    border-radius: 4px;
  }}
  .doc-header {{
    border-bottom: 2px solid #0F5C66;
    padding-bottom: 8px;
    margin-bottom: 16px;
    display: flex;
    justify-content: space-between;
    font-size: 11px;
    color: #475569;
  }}
  #editor {{
    min-height: 520px;
    outline: none;
    font-size: 14px;
    line-height: 1.6;
    color: #0F172A;
  }}

  /* Resizable, MS Word-style inline tables inside the document */
  #editor table.eln-table {{
    border-collapse: collapse;
    margin: 14px 0;
    width: 100%;
    table-layout: fixed;
  }}
  #editor table.eln-table th, #editor table.eln-table td {{
    border: 1px solid #94A3B8;
    padding: 6px 8px;
    min-width: 60px;
    vertical-align: top;
    word-wrap: break-word;
    resize: horizontal;
    overflow: auto;
  }}
  #editor table.eln-table th {{
    background: #F1F5F9;
    font-weight: 700;
    color: #0F172A;
  }}

  /* Inline 96-Well Plate inside the Word Document */
  .plate-block {{
    border: 1px solid #94A3B8;
    border-radius: 8px;
    padding: 10px;
    margin: 14px 0;
    background: #F8FAFC;
    user-select: none;
  }}
  .plate-toolbar {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: center;
    margin-bottom: 8px;
    font-size: 12px;
  }}
  .plate-toolbar input, .plate-toolbar select, .plate-toolbar button {{
    font-size: 11px;
    padding: 4px 7px;
    border: 1px solid #CBD5E1;
    border-radius: 5px;
  }}
  table.well-grid {{
    border-collapse: collapse;
    width: 100%;
    background: #FFFFFF;
    table-layout: fixed;
  }}
  table.well-grid th, table.well-grid td {{
    border: 1px solid #CBD5E1;
    text-align: center;
    font-size: 10px;
    padding: 4px 2px;
    height: 34px;
    overflow: hidden;
  }}
  table.well-grid td.well-cell {{
    cursor: pointer;
    user-select: text;
  }}
  table.well-grid td.well-selected {{
    outline: 2px solid #0F5C66;
    outline-offset: -2px;
  }}

  /* @Sample Pill Tag inside Document */
  .sample-pill {{
    display: inline-block;
    background: #CCFBF1;
    color: #0F766E;
    border: 1px solid #14B8A6;
    border-radius: 999px;
    padding: 1px 8px;
    font-size: 12px;
    font-weight: 700;
    margin: 0 2px;
  }}

  /* Floating @Autocomplete Menu */
  #atPopup {{
    display: none;
    position: fixed;
    background: #FFFFFF;
    border: 1px solid #0F5C66;
    border-radius: 8px;
    box-shadow: 0 8px 20px rgba(15, 23, 42, 0.16);
    z-index: 9999;
    min-width: 240px;
    max-height: 200px;
    overflow-y: auto;
  }}
  .at-item {{
    padding: 7px 12px;
    cursor: pointer;
    border-bottom: 1px solid #F1F5F9;
    font-size: 12px;
  }}
  .at-item:hover {{ background: #E0F2F1; }}

  /* Windows-Style Modal Popups inside the Word Canvas */
  .modal-backdrop {{
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(15, 23, 42, 0.45);
    z-index: 9990;
    align-items: center;
    justify-content: center;
  }}
  .modal-box {{
    background: #FFFFFF;
    border-radius: 10px;
    padding: 18px 20px;
    width: 380px;
    max-width: 92vw;
    box-shadow: 0 12px 28px rgba(15, 23, 42, 0.25);
  }}
  .modal-box h4 {{ margin: 0 0 10px 0; color: #0F172A; }}
  .modal-row {{ margin-bottom: 10px; font-size: 12px; }}
  .modal-row label {{ display: block; font-weight: 600; margin-bottom: 4px; color: #334155; }}
  .modal-row input, .modal-row select {{
    width: 100%;
    padding: 6px 8px;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
  }}
  .modal-actions {{ display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; }}
</style>
</head>
<body>
<div class="word-shell">
  <!-- MS WORD STYLE RIBBON -->
  <div class="ribbon">
    <button type="button" onclick="fmt('bold')" title="Bold"><b>B</b></button>
    <button type="button" onclick="fmt('italic')" title="Italic"><i>I</i></button>
    <button type="button" onclick="fmt('underline')" title="Underline"><u>U</u></button>
    <button type="button" onclick="fmt('formatBlock', 'H3')" title="Section Heading">H3</button>
    <button type="button" onclick="fmt('insertUnorderedList')" title="Bullet List">• List</button>
    <div class="sep"></div>
    <button type="button" class="primary" onclick="openTableModal()">+ Insert Table</button>
    <button type="button" onclick="tableAddRow()">+ Row</button>
    <button type="button" onclick="tableDelRow()">- Row</button>
    <button type="button" onclick="tableAddCol()">+ Col</button>
    <button type="button" onclick="tableDelCol()">- Col</button>
    <div class="sep"></div>
    <button type="button" class="primary" onclick="insert96WellPlate()">+ Insert 96-Well Plate</button>
    <div class="sep"></div>
    <button type="button" onclick="openSaveTemplateModal()">Save Selection as Template</button>
    <button type="button" onclick="openLoadTemplateModal()">Insert Previous Template</button>
  </div>

  <!-- MS WORD DOCUMENT SHEET -->
  <div class="page-container">
    <div class="word-page">
      <div class="doc-header">
        <span><b>Entry ID:</b> <span id="hdrExpCode"></span></span>
        <span id="hdrStamp"></span>
      </div>
      <div id="editor" contenteditable="true" spellcheck="true"></div>
    </div>
  </div>
</div>

<!-- FLOATING @SAMPLE AUTOCOMPLETE POPUP -->
<div id="atPopup"></div>

<!-- POPUP 1: INSERT TABLE (ROWS x COLS) -->
<div id="tableModal" class="modal-backdrop">
  <div class="modal-box">
    <h4>Insert Table into Document</h4>
    <div class="modal-row">
      <label>Number of Rows</label>
      <input type="number" id="tblRowsInp" value="4" min="1" max="50" />
    </div>
    <div class="modal-row">
      <label>Number of Columns</label>
      <input type="number" id="tblColsInp" value="4" min="1" max="20" />
    </div>
    <div class="modal-actions">
      <button type="button" onclick="closeModals()">Cancel</button>
      <button type="button" style="background:#0F5C66;color:#fff;border:none;padding:6px 12px;border-radius:6px;" onclick="confirmInsertTable()">Insert Table</button>
    </div>
  </div>
</div>

<!-- POPUP 2: SAVE SELECTION / DOCUMENT AS TEMPLATE -->
<div id="saveTplModal" class="modal-backdrop">
  <div class="modal-box">
    <h4>Save Selection or Page as Template</h4>
    <div class="modal-row">
      <label>Template Name</label>
      <input type="text" id="tplNameInp" placeholder="e.g., Bisulfite_qPCR_Run_Sheet" />
    </div>
    <div class="modal-row">
      <label>What to Save</label>
      <select id="tplScopeInp">
        <option value="selection">Selected Text / Table / Plate (Highlighted)</option>
        <option value="whole">Entire Notebook Document</option>
      </select>
    </div>
    <div class="modal-actions">
      <button type="button" onclick="closeModals()">Cancel</button>
      <button type="button" style="background:#0F5C66;color:#fff;border:none;padding:6px 12px;border-radius:6px;" onclick="confirmSaveTemplate()">Save Template</button>
    </div>
  </div>
</div>

<!-- POPUP 3: INSERT PREVIOUS TEMPLATE -->
<div id="loadTplModal" class="modal-backdrop">
  <div class="modal-box">
    <h4>Insert Previous Template</h4>
    <div class="modal-row">
      <label>Choose Saved Template</label>
      <select id="tplSelectList"></select>
    </div>
    <div class="modal-actions">
      <button type="button" onclick="closeModals()">Cancel</button>
      <button type="button" style="background:#0F5C66;color:#fff;border:none;padding:6px 12px;border-radius:6px;" onclick="confirmLoadTemplate()">Insert at Cursor</button>
    </div>
  </div>
</div>

<script>
  const INIT_DATA = {doc_payload_json};
  const editor = document.getElementById('editor');
  const atPopup = document.getElementById('atPopup');
  let savedRange = null;
  let activeTable = null;
  let activeCell = null;
  let localTemplates = Object.assign({{}}, INIT_DATA.templates || {{}});

  document.getElementById('hdrExpCode').textContent = INIT_DATA.exp_code;
  document.getElementById('hdrStamp').textContent = INIT_DATA.stamp;
  editor.innerHTML = INIT_DATA.initial_html;

  function saveSelection() {{
    const sel = window.getSelection();
    if (sel.rangeCount > 0) {{
      const r = sel.getRangeAt(0);
      if (editor.contains(r.commonAncestorContainer)) {{
        savedRange = r.cloneRange();
      }}
    }}
  }}

  function restoreSelection() {{
    editor.focus();
    if (savedRange) {{
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(savedRange);
    }}
  }}

  function syncToStreamlit(extraAction) {{
    const payload = {{
      html: editor.innerHTML,
      templates: localTemplates,
      action: extraAction || 'sync'
    }};
    window.parent.postMessage({{
      isStreamlitMessage: true,
      type: 'streamlit:setComponentValue',
      value: JSON.stringify(payload)
    }}, '*');
  }}

  editor.addEventListener('keyup', () => {{ saveSelection(); checkAtMention(); syncToStreamlit(); }});
  editor.addEventListener('mouseup', () => {{ saveSelection(); trackActiveTable(); }});
  editor.addEventListener('input', () => {{ syncToStreamlit(); }});

  function fmt(cmd, val) {{
    restoreSelection();
    document.execCommand(cmd, false, val || null);
    syncToStreamlit();
  }}

  function trackActiveTable() {{
    const sel = window.getSelection();
    if (!sel.rangeCount) return;
    let node = sel.anchorNode;
    activeCell = null;
    activeTable = null;
    while (node && node !== editor) {{
      if (node.nodeName === 'TD' || node.nodeName === 'TH') activeCell = node;
      if (node.nodeName === 'TABLE' && node.classList.contains('eln-table')) {{
        activeTable = node;
        break;
      }}
      node = node.parentNode;
    }}
  }}

  function closeModals() {{
    document.getElementById('tableModal').style.display = 'none';
    document.getElementById('saveTplModal').style.display = 'none';
    document.getElementById('loadTplModal').style.display = 'none';
  }}

  function openTableModal() {{
    saveSelection();
    document.getElementById('tableModal').style.display = 'flex';
  }}

  function confirmInsertTable() {{
    const rCount = Math.max(1, parseInt(document.getElementById('tblRowsInp').value || '4', 10));
    const cCount = Math.max(1, parseInt(document.getElementById('tblColsInp').value || '4', 10));
    closeModals();
    restoreSelection();

    let html = '<table class="eln-table"><thead><tr>';
    for (let c = 0; c < cCount; c++) html += '<th>Col ' + (c + 1) + '</th>';
    html += '</tr></thead><tbody>';
    for (let r = 0; r < rCount; r++) {{
      html += '<tr>';
      for (let c = 0; c < cCount; c++) html += '<td></td>';
      html += '</tr>';
    }}
    html += '</tbody></table><p><br></p>';
    document.execCommand('insertHTML', false, html);
    syncToStreamlit();
  }}

  function tableAddRow() {{
    trackActiveTable();
    if (!activeTable) return alert('Click inside any table cell first.');
    const cols = activeTable.rows[0].cells.length;
    const row = activeTable.insertRow(activeCell ? activeCell.parentNode.rowIndex + 1 : -1);
    for (let i = 0; i < cols; i++) row.insertCell(i).innerHTML = '';
    syncToStreamlit();
  }}

  function tableDelRow() {{
    trackActiveTable();
    if (!activeTable || activeTable.rows.length <= 1) return;
    const idx = activeCell ? activeCell.parentNode.rowIndex : activeTable.rows.length - 1;
    if (idx > 0) activeTable.deleteRow(idx);
    syncToStreamlit();
  }}

  function tableAddCol() {{
    trackActiveTable();
    if (!activeTable) return alert('Click inside any table cell first.');
    for (let r = 0; r < activeTable.rows.length; r++) {{
      const cell = r === 0 ? document.createElement('th') : document.createElement('td');
      cell.innerHTML = r === 0 ? 'New Col' : '';
      activeTable.rows[r].appendChild(cell);
    }}
    syncToStreamlit();
  }}

  function tableDelCol() {{
    trackActiveTable();
    if (!activeTable || activeTable.rows[0].cells.length <= 1) return;
    const colIdx = activeCell ? activeCell.cellIndex : activeTable.rows[0].cells.length - 1;
    for (let r = 0; r < activeTable.rows.length; r++) {{
      activeTable.rows[r].deleteCell(colIdx);
    }}
    syncToStreamlit();
  }}

  function insert96WellPlate() {{
    saveSelection();
    restoreSelection();
    const rows = ['A','B','C','D','E','F','G','H'];
    const uid = 'plt_' + Date.now();
    let html = `<div class="plate-block" contenteditable="false" id="${{uid}}">
      <div class="plate-toolbar">
        <b contenteditable="true">96-Well Assay Plate</b>
        <select id="${{uid}}_color">
          <option value="#CCFBF1">Plasma / Sample (Teal)</option>
          <option value="#DBEAFE">cfDNA Extract (Blue)</option>
          <option value="#EDE9FE">Bisulfite DNA (Purple)</option>
          <option value="#FEE2E2">100% Meth Ctrl (Red)</option>
          <option value="#FEF3C7">0% Unmeth Ctrl (Amber)</option>
          <option value="#E2E8F0">NTC / Blank (Gray)</option>
          <option value="#FFFFFF">Clear / Empty</option>
        </select>
        <input type="text" id="${{uid}}_lbl" placeholder="Well label (e.g. A001-cfDNA)" />
        <button type="button" onclick="applyPlateStyle('${{uid}}')">Apply Color & Label to Selected Wells</button>
        <button type="button" onclick="document.getElementById('${{uid}}').remove(); syncToStreamlit();">Remove Plate</button>
      </div>
      <table class="well-grid"><tr><th style="width:26px;"></th>`;
    for (let c = 1; c <= 12; c++) html += `<th>${{c}}</th>`;
    html += '</tr>';
    for (const r of rows) {{
      html += `<tr><th>${{r}}</th>`;
      for (let c = 1; c <= 12; c++) {{
        html += `<td class="well-cell" contenteditable="true" onclick="this.classList.toggle('well-selected'); syncToStreamlit();" oninput="syncToStreamlit();">${{r}}${{c}}</td>`;
      }}
      html += '</tr>';
    }}
    html += '</table></div><p><br></p>';
    document.execCommand('insertHTML', false, html);
    syncToStreamlit();
  }}

  window.applyPlateStyle = function(uid) {{
    const box = document.getElementById(uid);
    if (!box) return;
    const color = document.getElementById(uid + '_color').value;
    const lbl = document.getElementById(uid + '_lbl').value.trim();
    box.querySelectorAll('td.well-selected').forEach(td => {{
      td.style.backgroundColor = color;
      if (lbl) td.textContent = lbl;
      td.classList.remove('well-selected');
    }});
    syncToStreamlit();
  }};

  function checkAtMention() {{
    const sel = window.getSelection();
    if (!sel.rangeCount) return;
    const range = sel.getRangeAt(0);
    const node = range.startContainer;
    if (node.nodeType !== 3) {{ atPopup.style.display = 'none'; return; }}
    const textBefore = node.textContent.slice(0, range.startOffset);
    const match = textBefore.match(/@([A-Za-z0-9_,-]*)$/);
    if (!match) {{ atPopup.style.display = 'none'; return; }}

    const q = match[1].toLowerCase();
    const matches = (INIT_DATA.samples || []).filter(s => s.id.toLowerCase().includes(q));
    if (!matches.length) {{ atPopup.style.display = 'none'; return; }}

    const rect = range.getBoundingClientRect();
    atPopup.style.left = Math.min(rect.left, window.innerWidth - 260) + 'px';
    atPopup.style.top = (rect.bottom + 6) + 'px';
    atPopup.innerHTML = matches.map(m =>
      `<div class="at-item" onmousedown="insertSamplePill('${{m.id.replace(/'/g, "\\'")}}')"><b>@${{m.id}}</b><br><small style="color:#475569;">${{m.meta}}</small></div>`
    ).join('');
    atPopup.style.display = 'block';
  }}

  window.insertSamplePill = function(sampleId) {{
    atPopup.style.display = 'none';
    const sel = window.getSelection();
    if (!sel.rangeCount) return;
    const range = sel.getRangeAt(0);
    const node = range.startContainer;
    if (node.nodeType === 3) {{
      const textBefore = node.textContent.slice(0, range.startOffset);
      const atPos = textBefore.lastIndexOf('@');
      if (atPos >= 0) {{
        range.setStart(node, atPos);
        range.deleteContents();
      }}
    }}
    const pill = document.createElement('span');
    pill.className = 'sample-pill';
    pill.contentEditable = 'false';
    pill.textContent = '@' + sampleId;
    const space = document.createTextNode('\u00A0');
    range.insertNode(space);
    range.insertNode(pill);
    range.setStartAfter(space);
    range.collapse(true);
    sel.removeAllRanges();
    sel.addRange(range);
    syncToStreamlit();
  }};

  function openSaveTemplateModal() {{
    saveSelection();
    document.getElementById('saveTplModal').style.display = 'flex';
  }}

  function confirmSaveTemplate() {{
    const name = document.getElementById('tplNameInp').value.trim();
    if (!name) return alert('Enter a template name.');
    const scope = document.getElementById('tplScopeInp').value;
    let snippetHtml = editor.innerHTML;
    if (scope === 'selection' && savedRange && !savedRange.collapsed) {{
      const div = document.createElement('div');
      div.appendChild(savedRange.cloneContents());
      snippetHtml = div.innerHTML;
    }}
    localTemplates[name] = {{
      name: name,
      html: snippetHtml,
      saved_at: new Date().toISOString()
    }};
    closeModals();
    syncToStreamlit('save_template');
    alert('Template "' + name + '" saved!');
  }}

  function openLoadTemplateModal() {{
    saveSelection();
    const sel = document.getElementById('tplSelectList');
    const keys = Object.keys(localTemplates);
    if (!keys.length) return alert('No saved templates yet. Highlight any section and click "Save Selection as Template" first.');
    sel.innerHTML = keys.map(k => `<option value="${{k}}">${{k}}</option>`).join('');
    document.getElementById('loadTplModal').style.display = 'flex';
  }}

  function confirmLoadTemplate() {{
    const key = document.getElementById('tplSelectList').value;
    const tpl = localTemplates[key];
    closeModals();
    if (!tpl) return;
    restoreSelection();
    document.execCommand('insertHTML', false, tpl.html + '<p><br></p>');
    syncToStreamlit();
  }}

  // Notify Streamlit iframe height & initial mount
  window.parent.postMessage({{ isStreamlitMessage: true, type: 'streamlit:componentReady', apiVersion: 1 }}, '*');
  window.parent.postMessage({{ isStreamlitMessage: true, type: 'streamlit:setFrameHeight', height: 830 }}, '*');
</script>
  <!-- ALIQUOTOS_MD_TABLE_PASTE -->
  <script>
  (function () {{
    function escapeHtml(s) {{
      return String(s || '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
    }}

    function parsePipeRow(line) {{
      let trimmed = line.trim();
      if (trimmed.startsWith('|')) trimmed = trimmed.slice(1);
      if (trimmed.endsWith('|')) trimmed = trimmed.slice(0, -1);
      return trimmed.split('|').map(c => c.trim());
    }}

    function isSepRow(line) {{
      const cells = parsePipeRow(line);
      return cells.length >= 2 && cells.every(c => /^:?-{2,}:?$/.test(c));
    }}

    function getAlign(cell) {{
      const c = cell.trim();
      if (c.startsWith(':') && c.endsWith(':')) return 'center';
      if (c.endsWith(':')) return 'right';
      return 'left';
    }}

    function markdownTableToHtml(raw) {{
      const lines = raw.trim().split(/\r?\n/).map(l => l.trim()).filter(Boolean);
      if (lines.length < 2) return null;
      if (!lines[0].includes('|') || !isSepRow(lines[1])) return null;

      const headers = parsePipeRow(lines[0]);
      const aligns = parsePipeRow(lines[1]).map(getAlign);
      const bodyLines = lines.slice(2).filter(l => l.includes('|'));

      let html = '<table style="border-collapse:collapse;width:100%;margin:10px 0;font-size:13px;">';
      html += '<thead><tr>';
      headers.forEach((h, i) => {{
        const al = aligns[i] || 'left';
        html += `<th style="border:1px solid #B8D0D0;background:#E6F2F2;color:#102A2E;padding:6px 10px;text-align:${{al}};font-weight:600;">${{escapeHtml(h)}}</th>`;
      }});
      html += '</tr></thead><tbody>';

      bodyLines.forEach((rowLine, rIdx) => {{
        const cells = parsePipeRow(rowLine);
        const bg = rIdx % 2 === 1 ? '#F7FBFB' : '#FFFFFF';
        html += `<tr style="background:${{bg}};">`;
        headers.forEach((_, i) => {{
          const al = aligns[i] || 'left';
          const val = cells[i] !== undefined ? cells[i] : '';
          html += `<td style="border:1px solid #C8D9D9;padding:6px 10px;text-align:${{al}};">${{escapeHtml(val)}}</td>`;
        }});
        html += '</tr>';
      }});

      html += '</tbody></table><p><br></p>';
      return html;
    }}

    document.addEventListener('paste', function (e) {{
      const target = e.target && e.target.closest ? e.target.closest('[contenteditable="true"]') : null;
      if (!target) return;
      const clip = e.clipboardData || window.clipboardData;
      if (!clip) return;
      const text = clip.getData('text/plain');
      if (!text || !text.includes('|')) return;

      const tableHtml = markdownTableToHtml(text);
      if (!tableHtml) return;

      e.preventDefault();
      document.execCommand('insertHTML', false, tableHtml);
      target.dispatchEvent(new Event('input', {{ bubbles: true }}));
    }});
  }})();
  </script>
</body>
</html>
"""

    _ver_tag = existing_entry.version_number if existing_entry else 0
    comp_val = _WORD_COMP(
        html=word_html,
        render_key=f"{exp_code}_v{_ver_tag}",
        height=835,
        key=f"word_comp_{exp_code}",
    )

    # Parse live synced HTML & templates from the MS Word document canvas
    live_html = init_html
    if isinstance(comp_val, str) and comp_val.startswith("{"):
        try:
            parsed = json.loads(comp_val)
            if parsed.get("html"):
                live_html = parsed["html"]
                st.session_state[f"word_live_html_{exp_code}"] = live_html
            if isinstance(parsed.get("templates"), dict) and parsed["templates"] != templates_dict:
                _save_templates(parsed["templates"])
        except Exception:
            pass
    elif f"word_live_html_{exp_code}" in st.session_state:
        live_html = st.session_state[f"word_live_html_{exp_code}"]

    detected_mentions = _extract_mentions_from_html(live_html, known_ids)
    if detected_mentions:
        st.caption("**Auto-Detected `@Sample` Tags in Document:** " + ", ".join(f"`@{s}`" for s in detected_mentions))

    if st.button("Save Document to Electronic Lab Notebook", type="primary", use_container_width=True, key=f"word_save_{exp_code}"):
        if not title_val.strip():
            st.error("Please enter a Document Title before saving.")
            db.close()
            return exp_code

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        stamp_str = f"Account: {current_user.get('email')} | Operator: {entered_by.strip() or operator_default} | Saved: {now_str}"
        linked_str = ", ".join(detected_mentions)

        target_entry = existing_entry or db.query(ELNEntry).filter_by(experiment_code=exp_code).first()
        if target_entry:
            existing_entry = target_entry
            existing_entry.title = title_val.strip()
            existing_entry.linked_sample_id = linked_str or None
            existing_entry.content_markdown = live_html
            existing_entry.version_number = (existing_entry.version_number or 1) + 1
            existing_entry.comments_json = {
                "login_stamp": stamp_str,
                "operator": entered_by.strip(),
                "tagged_samples": detected_mentions,
            }
            db.add(ELNVersionLog(
                experiment_code=exp_code,
                version_number=existing_entry.version_number,
                edited_by=f"{entered_by.strip()} ({current_user.get('email')})",
                change_summary=f"Updated entry v{existing_entry.version_number}: {title_val.strip()[:120]}",
                protocol_snapshot=live_html or "",
                notes_snapshot="",
            ))
        else:
            db.add(ELNEntry(
                project_name=selected_project,
                experiment_code=exp_code,
                title=title_val.strip(),
                author_email=current_user["email"],
                linked_sample_id=linked_str or None,
                content_markdown=live_html,
                comments_json={
                    "login_stamp": stamp_str,
                    "operator": entered_by.strip(),
                    "tagged_samples": detected_mentions,
                },
                version_number=1,
            ))
            db.add(ELNVersionLog(
                experiment_code=exp_code,
                version_number=1,
                edited_by=f"{entered_by.strip()} ({current_user.get('email')})",
                change_summary=f"Initial entry v1: {title_val.strip()[:120]}",
                protocol_snapshot=live_html or "",
                notes_snapshot="",
            ))
            st.session_state.pop("eln_new_exp_code", None)

        # Auto-link this notebook entry onto every @Sample's BioEntity lineage record
        for sid in detected_mentions:
            target_entity = db.query(BioEntity).filter_by(registry_id=sid).first()
            if not target_entity:
                target_entity = db.query(BioEntity).filter_by(registry_id=f"{sid}-RAW").first()
            if target_entity:
                meta = dict(target_entity.metadata_json or {})
                prev_runs = str(meta.get("eln_runs", "")).strip()
                run_tag = f"{exp_code} ({title_val.strip()})"
                if run_tag not in prev_runs:
                    meta["eln_runs"] = f"{prev_runs}; {run_tag}".strip("; ")
                    target_entity.metadata_json = meta

        db.commit()
        backup_after_commit()
        log_activity(current_user, "SAVE", "ELN_Word_Doc", f"Saved ELN {exp_code} ({title_val.strip()}) | Tagged: {linked_str}")
        st.success(f"Saved `{exp_code}` ({title_val.strip()}) | Linked Samples: {linked_str or 'None'}")
        st.rerun()

    db.close()
    return exp_code