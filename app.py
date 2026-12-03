"""GobFlow-AI · Interfaz Streamlit (punto de entrada).

Ejecutar con:  streamlit run app.py
"""

import streamlit as st

from pathlib import Path

from tabs.gobflow import mostrar


st.set_page_config(
    page_title="GobFlow-AI | Servicios ciudadanos",
    page_icon="🏛️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Identidad visual tomada del diseño en Figma (Resumen, Expedientes, Centro de atención).
st.markdown(
    """
    <style>
    :root {
      --gf-verde-900:#173f31; --gf-verde-800:#1e4d3c; --gf-verde-700:#24604a;
      --gf-verde-100:#e4efe8; --gf-crema:#f5f3ec; --gf-borde:#e6e2d6;
      --gf-dorado:#ecdcb4; --gf-dorado-700:#c9a85c; --gf-tinta:#1d2a24; --gf-gris:#6b746e;
    }
    .stApp { background: var(--gf-crema); color: var(--gf-tinta); }
    [data-testid="stHeader"] { background: rgba(245,243,236,.9); }
    .block-container { max-width: 1320px; padding-top: 3.6rem; padding-bottom: 3rem; }
    h1, h2, h3 { color: var(--gf-tinta); letter-spacing: -.01em; }

    /* ---------- Barra lateral ---------- */
    [data-testid="stSidebar"] { background: var(--gf-verde-900); }
    [data-testid="stSidebar"] * { color: #e7efe9; }
    [data-testid="stSidebar"] .gf-seccion {
      font-size:.68rem; letter-spacing:.12em; color:#9fbcae; font-weight:700; margin:1.2rem 0 .4rem .2rem;
    }
    [data-testid="stSidebar"] div.stButton > button {
      width:100%; justify-content:flex-start; text-align:left; border-radius:10px; border:1px solid transparent;
      background:transparent; color:#e7efe9; font-weight:600; padding:.55rem .8rem; min-height:2.6rem;
    }
    [data-testid="stSidebar"] div.stButton > button:hover { background:rgba(255,255,255,.08); color:#fff; border-color:transparent; }
    [data-testid="stSidebar"] div.stButton > button[kind="primary"] {
      background:rgba(255,255,255,.12); border:1px solid rgba(255,255,255,.55); color:#fff;
    }
    [data-testid="stSidebar"] div.stButton > button > div { justify-content:flex-start; width:100%; }
    [data-testid="stSidebar"] div.stButton > button p { font-size:.95rem; text-align:left; }
    [data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap:.3rem; }

    .gf-marca { display:flex; align-items:center; gap:.75rem; margin:.2rem 0 .6rem; }
    .gf-logo {
      display:grid; place-items:center; width:2.6rem; height:2.6rem; border-radius:11px;
      background:var(--gf-dorado); color:var(--gf-verde-900) !important; font-size:1.3rem; font-weight:800;
    }
    .gf-nombre { font-size:1.25rem; font-weight:800; color:#fff !important; line-height:1.1; }
    .gf-lema { font-size:.78rem; color:#b9cfc3 !important; }
    .gf-sistema {
      background:rgba(255,255,255,.06); border:1px solid rgba(255,255,255,.12); border-radius:14px;
      padding:.9rem; margin-top:1.4rem;
    }
    .gf-sistema b { color:#fff !important; }
    .gf-barra { height:6px; background:rgba(255,255,255,.15); border-radius:99px; margin-top:.4rem; }
    .gf-barra > div { height:6px; background:var(--gf-dorado-700); border-radius:99px; }
    .gf-usuario { display:flex; gap:.6rem; align-items:center; margin-top:1rem; padding-top:1rem; border-top:1px solid rgba(255,255,255,.12); }
    .gf-punto { display:inline-block; width:8px; height:8px; border-radius:50%; margin-left:.35rem; vertical-align:middle; }

    /* ---------- Componentes ---------- */
    .gf-tarjeta { background:#fff; border:1px solid var(--gf-borde); border-radius:16px; padding:1.1rem 1.2rem; }
    .gf-eyebrow { font-size:.68rem; letter-spacing:.12em; font-weight:700; color:var(--gf-gris); text-transform:uppercase; }
    .gf-titulo-pag { font-size:1.75rem; font-weight:750; color:var(--gf-tinta); margin:0; line-height:1.2; }
    .gf-sub { color:var(--gf-gris); font-size:.9rem; margin-top:.2rem; }
    .gf-chip {
      display:inline-flex; align-items:center; gap:.4rem; border:1px solid var(--gf-borde); background:#fff;
      border-radius:10px; padding:.45rem .8rem; font-size:.8rem; color:var(--gf-tinta); float:right;
    }
    .gf-kpi-icono { display:grid; place-items:center; width:2.3rem; height:2.3rem; border-radius:10px; font-size:1.1rem; }
    .gf-kpi-valor { font-size:1.8rem; font-weight:800; color:var(--gf-tinta); line-height:1.1; }
    .gf-pill { flex:none; align-self:flex-start; display:inline-block; padding:.18rem .6rem; border-radius:99px; font-size:.72rem; font-weight:600; white-space:nowrap; }
    .gf-avatar {
      display:inline-grid; place-items:center; width:2.4rem; height:2.4rem; border-radius:50%;
      background:var(--gf-verde-100); color:var(--gf-verde-800); font-weight:700; font-size:.8rem; flex:none;
    }
    .gf-fila { display:flex; align-items:center; gap:.8rem; }
    .gf-alerta { border-radius:12px; padding:.75rem .9rem; margin:.45rem 0; font-size:.85rem; }
    .gf-alerta b { display:block; margin-bottom:.15rem; }
    .gf-alerta.alta { background:#fbe4e1; border:1px solid #f0c3bc; color:#7d2a20; }
    .gf-alerta.media { background:#fbf0d5; border:1px solid #efd99c; color:#6e5312; }
    .gf-alerta.info { background:#e8eef3; border:1px solid #cfdbe5; color:#334a5c; }
    .gf-burbuja-ciu {
      background:#fff; border:1px solid var(--gf-borde); border-radius:14px 14px 14px 4px;
      padding:.8rem 1rem; max-width:85%; font-size:.9rem; margin:.4rem 0;
    }
    .gf-burbuja-ia {
      background:var(--gf-verde-800); color:#fff; border-radius:14px 14px 4px 14px; padding:.8rem 1rem;
      max-width:88%; margin:.4rem 0 .4rem auto; font-size:.9rem;
    }
    .gf-burbuja-ia small { color:#bcd3c6; font-weight:600; display:block; margin-bottom:.3rem; }
    .gf-contexto {
      background:var(--gf-verde-100); border-radius:10px; padding:.5rem .8rem; font-size:.78rem; color:var(--gf-verde-800);
    }
    .gf-kv { display:flex; justify-content:space-between; font-size:.8rem; padding:.25rem 0; }
    .gf-kv span:first-child { color:var(--gf-gris); }
    .gf-kv span:last-child { font-weight:650; }
    .gf-tag { display:inline-block; background:var(--gf-verde-100); color:var(--gf-verde-800); border-radius:8px; padding:.2rem .55rem; font-size:.75rem; margin:.15rem .2rem .15rem 0; }
    .gf-reco { background:#f8f0dc; border-radius:12px; padding:.75rem; font-size:.82rem; color:#5e4a17; }
    .gf-log { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size:.78rem; line-height:1.45;
      background:#10261e; color:#d9e7df; border-radius:12px; padding:.8rem 1rem; max-height:420px; overflow-y:auto; }
    .gf-log .h { color:#7f9c8d; } .gf-log .a { font-weight:700; }
    .gf-timeline { border-left:2px solid var(--gf-borde); margin-left:.5rem; padding-left:1rem; }
    .gf-timeline div { position:relative; margin-bottom:.55rem; font-size:.84rem; }
    .gf-timeline div::before { content:""; position:absolute; left:-1.4rem; top:.3rem; width:.7rem; height:.7rem; border-radius:50%; background:var(--gf-verde-700); }
    .gf-timeline div.warn::before { background:#d9a33c; }

    /* Contenedores con clave (st.container(key=...)) */
    .st-key-hero { background:var(--gf-verde-800); border-radius:18px; padding:1.4rem 1.6rem; }
    .st-key-hero * { color:#fff; }
    .st-key-hero div.stButton > button { background:var(--gf-dorado); color:var(--gf-verde-900) !important; border:none; font-weight:700; border-radius:10px; }
    .st-key-hero div.stButton > button p { color:var(--gf-verde-900) !important; }
    [class*="st-key-card"] { background:#fff; border:1px solid var(--gf-borde); border-radius:16px; padding:1rem 1.1rem; }
    [class*="st-key-sel"], [class*="st-key-item"], [class*="st-key-conv"] { border-radius:12px; padding:.5rem .6rem; overflow:visible; }
    [class*="st-key-sel"] { background:#f0f5f1; box-shadow: inset 3px 0 0 var(--gf-verde-700); }
    .gf-elipsis { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }

    div.stButton > button[kind="primary"], div.stFormSubmitButton > button[kind="primaryFormSubmit"] {
      background:var(--gf-verde-700); border-color:var(--gf-verde-700); color:#fff; border-radius:10px;
    }
    div.stButton > button[kind="primary"]:hover, div.stFormSubmitButton > button[kind="primaryFormSubmit"]:hover {
      background:var(--gf-verde-900); border-color:var(--gf-verde-900); color:#fff;
    }
    div.stButton > button, div.stDownloadButton > button { border-radius:10px; }
    div[data-testid="stAlert"] { border-radius:12px; }
    </style>
    """,
    unsafe_allow_html=True,
)

if not (Path(__file__).resolve().parent / "data" / "tramites_gobflow.csv").is_file():
    st.error("No se encontró el catálogo local de trámites: `data/tramites_gobflow.csv`.")
    st.stop()

mostrar()
