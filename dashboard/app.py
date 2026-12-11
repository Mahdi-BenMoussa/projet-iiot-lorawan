"""
Couche 5 : tableau de bord de supervision (Streamlit + Plotly).
Lit la base SQLite remplie par analysis/processor.py.
Usage : python -m streamlit run dashboard\\app.py
"""
import json, os, sqlite3, sys, time
from datetime import datetime
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "analysis"))
from rules import default_rules                     # mêmes seuils que le moteur de règles

DB = os.path.join(ROOT, "iiot.db")
RPM = 1797
FR = RPM / 60
DEFECTS = {"BPFO": 3.5848 * FR, "BPFI": 5.4152 * FR}
THRESH = {r.metric: (r.high, r.low, r.severity) for r in default_rules()}

LABELS = {"rms": "RMS (g)", "crest": "Facteur de crête", "kurtosis": "Kurtosis",
          "env_BPFO": "Enveloppe @ BPFO (g)", "env_BPFI": "Enveloppe @ BPFI (g)", "temp_c": "Température (°C)"}
DIAG = {"env_BPFO": "Défaut bague extérieure (BPFO ≈ 107 Hz)",
        "env_BPFI": "Défaut bague intérieure (BPFI ≈ 162 Hz)",
        "kurtosis": "Chocs impulsifs détectés (kurtosis élevé)",
        "rms": "Niveau vibratoire global élevé (balourd / désalignement possible)",
        "crest": "Chocs isolés (facteur de crête élevé)",
        "temp_c": "Échauffement anormal du palier (> 70 °C)"}
LOCAL_TZ = datetime.now().astimezone().tzinfo
COL = {"NORMAL": "#1f9d55", "ALERTE": "#e8a317", "CRITIQUE": "#d64545"}

st.set_page_config(page_title="Supervision I-IoT", page_icon="📡", layout="wide")
st.markdown("""
<style>
.block-container {padding-top: 1.6rem;}
.status {border-radius: 14px; padding: 18px 22px; color: white; margin-bottom: 6px;}
.status h2 {margin: 0; font-size: 1.9rem; color: white;}
.status p {margin: 4px 0 0 0; font-size: 1rem; opacity: .95;}
.kpi {border-radius: 12px; padding: 12px 14px; background: rgba(128,128,128,.10);
      border-left: 6px solid var(--c); height: 100%;}
.kpi .l {font-size: .82rem; opacity: .75; white-space: nowrap;}
.kpi .v {font-size: 1.7rem; font-weight: 700; line-height: 1.2; white-space: nowrap;}
.kpi .s {font-size: .75rem; opacity: .7; white-space: nowrap;}
</style>""", unsafe_allow_html=True)


def q(sql, params=()):
    if not os.path.exists(DB):
        return pd.DataFrame()
    try:
        with sqlite3.connect(DB, timeout=2) as c:
            return pd.read_sql_query(sql, c, params=params)
    except Exception:
        return pd.DataFrame()


def kpi(label, value, metric=None, raw=None, sub=""):
    color = "#6c7a89"
    if metric in THRESH and raw is not None:
        hi, lo, sev = THRESH[metric]
        color = COL["CRITIQUE"] if raw > hi and sev == "CRITICAL" else COL["ALERTE"] if raw > hi \
            else "#e8a317" if raw > lo else COL["NORMAL"]
        sub = sub or f"seuil {hi:g} / retour {lo:g}"
    return f'<div class="kpi" style="--c:{color}"><div class="l">{label}</div>' \
           f'<div class="v">{value}</div><div class="s">{sub}</div></div>'


# ---------------- en-tête + barre latérale ----------------
st.title("📡 Supervision vibratoire I-IoT")

machines = q("SELECT DISTINCT machine_id FROM measures ORDER BY machine_id")
if machines.empty:
    st.info("⏳ En attente de données… Lancer `analysis/processor.py` puis `node_sim/node.py`.")
    time.sleep(2)
    st.rerun()

with st.sidebar:
    st.header("Paramètres")
    mid = st.selectbox("Machine", machines.machine_id.tolist(), format_func=lambda m: f"Machine {m} — roulement 6205")
    span = st.slider("Historique affiché (min)", 1, 120, 15)
    refresh = st.toggle("Rafraîchissement auto (2 s)", True)
    st.divider()
    st.markdown(f"**Fréquences de défaut** (rotation {RPM} tr/min = {FR:.2f} Hz)")
    st.markdown(f"- BPFO : **{DEFECTS['BPFO']:.1f} Hz**\n- BPFI : **{DEFECTS['BPFI']:.1f} Hz**")
    st.divider()
    st.markdown("**Seuils du moteur de règles**")
    st.dataframe(pd.DataFrame([{"métrique": k, "haut": v[0], "bas": v[1], "niv.": v[2][:4]}
                               for k, v in THRESH.items()]), hide_index=True, width="stretch")

view = st.segmented_control("Vue", ["Vue d'ensemble", "Spectres", "Historique", "Alarmes"],
                            default="Vue d'ensemble", label_visibility="collapsed")


# ---------------- contenu rafraîchi ----------------
@st.fragment(run_every="2s" if refresh else None)
def live():
    since = time.time() - span * 60
    m = q("SELECT * FROM measures WHERE machine_id=? AND ts>=? ORDER BY ts", (mid, since))
    if m.empty:
        st.warning("Aucune mesure sur la période choisie.")
        return
    m["time"] = pd.to_datetime(m.ts, unit="s", utc=True).dt.tz_convert(LOCAL_TZ)
    last = m.iloc[-1]
    active = active_alarms(mid)
    status = "CRITIQUE" if any(s == "CRITICAL" for _, s in active) else "ALERTE" if active else "NORMAL"

    # ---- bandeau d'état + diagnostic
    if status == "NORMAL":
        diag = "Aucune anomalie : fonctionnement normal du roulement."
    else:
        order = ["env_BPFO", "env_BPFI", "kurtosis", "rms", "crest", "temp_c"]
        diag = " · ".join(DIAG[k] for k in order if k in dict(active))
    age = time.time() - float(last["ts"])
    st.markdown(f'<div class="status" style="background:{COL[status]}"><h2>État : {status}</h2>'
                f'<p>{diag}</p><p style="font-size:.8rem">Dernière fenêtre n°{int(last["window_id"])} '
                f'reçue il y a {age:.0f} s</p></div>', unsafe_allow_html=True)

    if view == "Vue d'ensemble":
        c = st.columns(6)
        cards = [kpi("RMS", f"{last['rms']:.3f} g", "rms", last["rms"]),
                 kpi("Facteur de crête", f"{last['crest']:.2f}", "crest", last["crest"]),
                 kpi("Kurtosis", f"{last['kurtosis']:.2f}", "kurtosis", last["kurtosis"], "sain ≈ 3"),
                 kpi("Enveloppe BPFO", f"{last['env_BPFO']:.3f}", "env_BPFO", last["env_BPFO"]),
                 kpi("Enveloppe BPFI", f"{last['env_BPFI']:.3f}", "env_BPFI", last["env_BPFI"]),
                 kpi("Température", f"{last['temp_c']:.1f} °C", "temp_c", last["temp_c"])]
        for col, h in zip(c, cards):
            col.markdown(h, unsafe_allow_html=True)
        st.write("")
        left, right = st.columns([3, 2])
        with left:
            st.subheader("Tendance des indicateurs")
            st.plotly_chart(trend_grid(m, ["rms", "kurtosis", "env_BPFO", "env_BPFI"], rows=2),
                            width="stretch", key="ov_trend")
        with right:
            st.subheader("Spectre d'enveloppe")
            fig = spectrum_fig(mid, "envelope")
            if fig:
                st.plotly_chart(fig, width="stretch", key="ov_env")

    elif view == "Spectres":
        a, b = st.columns(2)
        with a:
            st.subheader("FFT brute (0–3 kHz)")
            fig = spectrum_fig(mid, "fft")
            if fig:
                st.plotly_chart(fig, width="stretch", key="sp_fft")
            st.caption("Résonances structurelles excitées par les chocs (≈ 1–3 kHz).")
        with b:
            st.subheader("Spectre d'enveloppe (0–500 Hz)")
            fig = spectrum_fig(mid, "envelope")
            if fig:
                st.plotly_chart(fig, width="stretch", key="sp_env")
            st.caption("Démodulation (Hilbert) : les pics aux fréquences BPFO/BPFI identifient la bague défaillante.")

    elif view == "Historique":
        st.subheader("Évolution des métriques")
        st.caption("Tirets rouges : seuil CRITIQUE · tirets orange : seuil ALERTE · tirets verts : retour à la normale (hystérésis)")
        st.plotly_chart(trend_grid(m, list(LABELS), rows=3), width="stretch", key="hist")
        st.download_button("Exporter les mesures (CSV)", m.drop(columns=["time"]).to_csv(index=False),
                           "mesures.csv", "text/csv")

    elif view == "Alarmes":
        al = q("SELECT * FROM alarms WHERE machine_id=? ORDER BY ts DESC", (mid,))
        c1, c2, c3 = st.columns(3)
        c1.markdown(kpi("Alarmes actives", str(len(active)), sub=", ".join(a for a, _ in active) or "aucune"),
                    unsafe_allow_html=True)
        c2.markdown(kpi("Déclenchements (RAISE)", str((al.event == "RAISE").sum() if not al.empty else 0)),
                    unsafe_allow_html=True)
        c3.markdown(kpi("Retours à la normale (CLEAR)", str((al.event == "CLEAR").sum() if not al.empty else 0)),
                    unsafe_allow_html=True)
        st.write("")
        if al.empty:
            st.success("Aucune alarme générée depuis le début de la session.")
        else:
            al["time"] = pd.to_datetime(al.ts, unit="s", utc=True).dt.tz_convert(LOCAL_TZ)
            st.subheader("Chronologie des anomalies")
            fig = go.Figure()
            for ev, sym, colr in (("RAISE", "triangle-up", COL["CRITIQUE"]), ("CLEAR", "circle", COL["NORMAL"])):
                d = al[al.event == ev]
                fig.add_trace(go.Scatter(x=d.time, y=d.metric, mode="markers", name=ev,
                                         marker=dict(symbol=sym, size=14, color=colr),
                                         hovertemplate="%{y} — " + ev + "<br>%{x}<br>valeur=%{customdata}<extra></extra>",
                                         customdata=d.value))
            fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10), yaxis_title=None)
            st.plotly_chart(fig, width="stretch", key="al_tl")
            st.subheader("Journal")
            show = al[["time", "metric", "event", "value", "severity"]].rename(
                columns={"time": "horodatage", "metric": "métrique", "event": "événement",
                         "value": "valeur (moy. glissante)", "severity": "sévérité"})
            st.dataframe(show, hide_index=True, width="stretch")



def active_alarms(mid):
    """Alarmes actives = état courant du moteur de règles (table state),
    à défaut le dernier événement RAISE/CLEAR de chaque métrique."""
    stt = q("SELECT metric, severity, active FROM state WHERE machine_id=?", (mid,))
    if not stt.empty:
        stt = stt[stt.active == 1]
        return list(zip(stt.metric, stt.severity))
    al = q("SELECT metric, event, severity FROM alarms WHERE machine_id=? ORDER BY ts", (mid,))
    if al.empty:
        return []
    last = al.groupby("metric").tail(1)
    last = last[last.event == "RAISE"]
    return list(zip(last.metric, last.severity))


def with_gaps(m, gap_s=20):
    """Insère une coupure dans les courbes entre deux sessions (évite les traits de liaison)."""
    m = m.copy()
    br = m.ts.diff() > gap_s
    if br.any():
        rows = m[br].copy()
        rows["ts"] -= 0.001
        for c in LABELS:
            rows[c] = None
        m = pd.concat([m, rows]).sort_values("ts")
        m["time"] = pd.to_datetime(m.ts, unit="s", utc=True).dt.tz_convert(LOCAL_TZ)
    return m


def trend_grid(m, metrics, rows):
    m = with_gaps(m)
    cols = 2
    fig = make_subplots(rows=rows, cols=cols, subplot_titles=[LABELS[k] for k in metrics],
                        vertical_spacing=0.16 if rows > 2 else 0.2, horizontal_spacing=0.08)
    for i, k in enumerate(metrics):
        r, c = i // cols + 1, i % cols + 1
        fig.add_trace(go.Scatter(x=m.time, y=m[k], mode="lines+markers", marker=dict(size=4),
                                 line=dict(width=2), name=LABELS[k], showlegend=False), row=r, col=c)
        if k in THRESH:
            hi, lo, sev = THRESH[k]
            c_hi = COL["CRITIQUE"] if sev == "CRITICAL" else COL["ALERTE"]
            lab = "CRITIQUE" if sev == "CRITICAL" else "ALERTE"
            top = max(float(m[k].max(skipna=True) or hi), hi) * 1.15
            fig.add_hrect(y0=hi, y1=top, fillcolor=c_hi, opacity=0.08, line_width=0, row=r, col=c)
            fig.add_hrect(y0=0, y1=lo, fillcolor=COL["NORMAL"], opacity=0.06, line_width=0, row=r, col=c)
            fig.add_hline(y=hi, line=dict(color=c_hi, dash="dash", width=1.6), row=r, col=c,
                          annotation_text=f"{lab} > {hi:g}", annotation_position="top left",
                          annotation_font=dict(color=c_hi, size=10))
            fig.add_hline(y=lo, line=dict(color=COL["NORMAL"], dash="dash", width=1.6), row=r, col=c,
                          annotation_text=f"NORMAL < {lo:g}", annotation_position="bottom right",
                          annotation_font=dict(color=COL["NORMAL"], size=10))
    fig.update_xaxes(tickformat="%H:%M:%S")
    fig.update_layout(height=270 * rows, margin=dict(l=10, r=10, t=40, b=10))
    return fig


def spectrum_fig(mid, kind):
    sp = q("SELECT * FROM spectra WHERE machine_id=? AND kind=? ORDER BY ts DESC LIMIT 1", (mid, kind))
    if sp.empty:
        st.info("Spectre pas encore disponible.")
        return None
    f, a = json.loads(sp.freqs[0]), json.loads(sp.amps[0])
    fig = go.Figure(go.Scatter(x=f, y=a, mode="lines", line=dict(width=1.5, color="#4ea1ff"),
                               name="amplitude", hovertemplate="%{x:.1f} Hz : %{y:.4f} g<extra></extra>"))
    ymax = max(a) if a else 1
    if kind == "envelope":
        for (name, f0), colr, row in zip(DEFECTS.items(), ("#ff7f50", "#c77dff"), (1.10, 1.02)):
            for k in (1, 2, 3, 4):
                if k * f0 > 500:
                    break
                fig.add_vline(x=k * f0, line=dict(color=colr, dash="dot" if k > 1 else "dash",
                                                  width=1.8 if k == 1 else 1))
                fig.add_annotation(x=k * f0, y=ymax * row, showarrow=False, xanchor="center",
                                   text=f"<b>{name}</b> {f0:.0f} Hz" if k == 1 else f"{k}×{name}",
                                   font=dict(color=colr, size=12 if k == 1 else 10))
        fig.update_xaxes(range=[0, 500])
    fig.update_layout(height=380, margin=dict(l=10, r=10, t=30, b=10),
                      xaxis_title="Fréquence (Hz)", yaxis_title="Amplitude (g)",
                      yaxis_range=[0, ymax * 1.18],
                      title=dict(text=f"Fenêtre n°{int(sp.window_id[0])}", font=dict(size=13)))
    return fig


live()