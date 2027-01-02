"""Streamlit client. Live decisions come from the API, study aggregates ship locally."""

import json
import os
from datetime import datetime, timezone
from html import escape
from pathlib import Path

import httpx
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

API = os.getenv("DRIFTWATCH_API_URL", "http://127.0.0.1:8000").rstrip("/")
api_key = os.getenv("DRIFTWATCH_API_KEY")
tour = st.query_params.get("demo") == "1"
st.set_page_config(page_title="DriftWatch · Guided demo" if tour else "DriftWatch · Monitoring",
                   page_icon="📡", layout="wide", initial_sidebar_state="collapsed" if tour else "auto")
st.markdown("""
<style>
.block-container {max-width:1460px;padding:3.8rem 3.2vw 4rem}
[data-testid="stMetric"] {border:1px solid #8390a449;padding:14px 17px;border-radius:14px;
 background:linear-gradient(135deg,#459c9d0d,transparent)}
[data-testid="stMetricValue"] {font-size:clamp(1.15rem,1.75vw,1.85rem);font-variant-numeric:tabular-nums}
[data-testid="stSidebar"] {border-right:1px solid #8390a432}
[data-testid="stSidebar"] button[kind="primaryFormSubmit"],
button[kind="primary"] {background:#08746d;border-color:#08746d;color:white}
[role="tablist"] {gap:1rem}
[role="tab"] {min-height:3rem}
[role="tab"] p {font-size:.87rem}
[role="tab"][aria-selected="true"] p {font-weight:700;color:#13988f}
[data-baseweb="tab-highlight"] {background:#13988f}
h1,h2,h3 {letter-spacing:-.035em}
.dw-head {background:radial-gradient(ellipse at 70% 140%,#186865,transparent 62%),
 linear-gradient(110deg,#0c2038,#113949);color:#fff;
 padding:19px 24px;display:flex;align-items:center;gap:16px;border-radius:16px}
.dw-head .state {white-space:nowrap}
button[kind="primary"]:hover, button[kind="primary"]:active {
 background:#075951;border-color:#075951;color:white}
.dw-kicker {font:700 11px/1.5 sans-serif;letter-spacing:.13em;color:#148e85}
.dw-title {font:700 clamp(23px,2.3vw,33px)/1.18 sans-serif;letter-spacing:-.04em;margin:.28rem 0}
.dw-copy {font-size:.96rem;line-height:1.5;opacity:.86;max-width:84ch}
.st-key-toursteps button {min-height:44px;font-variant-numeric:tabular-nums}
.st-key-toursteps [data-testid="stHorizontalBlock"] {display:grid;grid-template-columns:repeat(4,minmax(0,1fr))}
.st-key-toursteps [data-testid="stColumn"] {width:100%;min-width:0}
.st-key-tourpanel {border-top:4px solid #12978c}
.dw-head strong {font:700 30px/1.2 sans-serif;letter-spacing:-1.2px}
.dw-head small {display:block;color:#b9d4df;font-size:13px;margin-top:4px}
.dw-head .state {margin-left:auto;color:#83eed9;border:1px solid #83eed94d;
 background:#53ccb111;padding:6px 12px;border-radius:30px;font-size:13px}
.dw-head .degraded {color:#ffda87;border-color:#ffda8766}
.dw-mark {display:flex;gap:4px;align-items:center;background:#174b56;
 width:50px;height:50px;justify-content:center;border-radius:13px}
.dw-mark i {width:4px;height:12px;border-radius:5px;background:#77ebcf}
.dw-mark i:nth-child(2){height:26px}.dw-mark i:nth-child(3){height:18px}
.dw-mark i:nth-child(4){height:32px}
.st-key-summary [data-testid="stHorizontalBlock"] {
 display:grid;grid-template-columns:repeat(4,minmax(0,1fr))}
.st-key-summary [data-testid="stColumn"] {width:100%;min-width:0}
.dw-run {padding:15px 19px;background:#8497b00d;border:1px solid #8390a440;
 border-left:5px solid var(--signal);border-radius:12px;overflow-wrap:anywhere}
.dw-run small {display:block;letter-spacing:.09em;font-weight:600;opacity:.75}
.dw-run b {display:block;font-size:1.25rem;margin:4px 0}
@media(max-width:760px){
 .dw-head{padding:16px;gap:10px;flex-wrap:wrap}.dw-head strong{font-size:24px}
 .dw-mark{display:none}.dw-head .state{margin-left:0}
 .st-key-toursteps [data-testid="stHorizontalBlock"] {grid-template-columns:repeat(2,minmax(0,1fr));gap:.4rem}
 .st-key-summary [data-testid="stHorizontalBlock"] {grid-template-columns:repeat(2,minmax(0,1fr))}
 .block-container{padding-inline:1rem}
}
</style>""", unsafe_allow_html=True)


@st.cache_resource
def connection(url):
    return httpx.Client(base_url=url, timeout=90)


def api(path, body=None, *, files=None, download=False):
    try:
        client = connection(API)
        headers = {"X-API-Key": api_key} if api_key and path != "/health" else {}
        if files:
            r = client.post(path, files=files, headers=headers)
        elif body is None:
            r = client.get(path, headers=headers)
        else:
            r = client.post(path, json=body, headers=headers)
        r.raise_for_status()
        return r.content if download else r.json()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            st.error("API key missing or rejected. Check your key.")
        elif exc.response.status_code == 429:
            st.warning(f"Monitoring limit reached. Retry in {exc.response.headers['Retry-After']} seconds.")
        elif files and exc.response.status_code in (409, 413, 422):
            st.error(exc.response.json()["detail"])
        else:
            st.error(f"API returned {exc.response.status_code} for {path}. Check local artifacts and input.")
    except httpx.HTTPError:
        st.error("Cannot reach DriftWatch. Start the FastAPI service and check DRIFTWATCH_API_URL.")
    st.stop()


def exports(ids, location):
    report = None
    left, md, js, pdf = st.columns([2, 1, 1, 1], vertical_alignment="bottom")
    selected = left.selectbox("Report for run", ids, key=f"{location}_run",
                              format_func=lambda i: f"Run #{i}")
    for col, fmt, label, mime in [(md, "md", "Markdown", "text/markdown"),
                                  (js, "json", "JSON", "application/json")]:
        content = api(f"/monitor/runs/{selected}/report?format={fmt}", download=True)
        if fmt == "json" and location == "alerts":
            report = json.loads(content)
        col.download_button(f"Export {label}", content, f"driftwatch-{selected}.{fmt}",
                            mime=mime, key=f"{location}-{fmt}", on_click="ignore", width="stretch")
    # Streamlit invokes this on a download thread. Capture this session's
    # credentials and selection without calling any Streamlit APIs there.
    client = connection(API)
    headers = {"X-API-Key": api_key} if api_key else {}

    def download_pdf():
        response = client.get(f"/monitor/runs/{selected}/report?format=pdf", headers=headers)
        return response.raise_for_status().content

    pdf.download_button("Export PDF", download_pdf, f"driftwatch-{selected}.pdf",
                        mime="application/pdf", key=f"{location}-pdf-{selected}",
                        on_click="ignore", width="stretch")
    return report


def incident_view(report):
    from src.explainability.incident import analyze_incident

    run = report["run"]
    decision, risk, metrics = run["decision"], run["risk"], run["metrics"]
    analysis = analyze_incident(report)
    ranked = analysis["contributions"]
    st.subheader(f"Incident analysis · Run #{run['id']}")
    st.caption(f"{run['source']} · Window {run['window']} · {run['rows']:,} rows · "
               + ("Resolved" if report["alert"]["resolved_at"] else "Recorded"))
    left, right = st.columns([1, 2])
    with left.container(border=True):
        badge(decision["level"])
        st.markdown("**Recorded signals**")
        st.write(", ".join(decision["reasons"]) or "None")
        if decision["confirmed"]:
            st.caption("Persistent signals · " + ", ".join(decision["confirmed"]))
        for label, key, fmt in [
            ("Missing", "missing_rate", ".2%"), ("Range errors", "range_error_count", ".0f"),
            ("Anomaly rate", "anomaly_rate", ".2%"), ("Rows scored", "scored_count", ".0f"),
            ("Window MAE", "rolling_mae", ".2f"),
        ]:
            value = metrics.get(key)
            if value is not None:
                st.write(f"{label} · **{value:{fmt}}**")
    with right.container(border=True):
        st.markdown("**Recommended checks**")
        if ranked:
            st.caption("Start with the largest flagged distribution shift")
            st.text(ranked[0]["name"])
        for i, action in enumerate(analysis["actions"], 1):
            st.write(f"{i}. {action}")
        st.caption("These checks investigate possible causes. A shifted distribution alone "
                   "does not establish why an incident occurred.")

    st.markdown("**Ranked drift evidence**")
    st.caption(f"{analysis['flagged']} flagged · {analysis['untested']} untested · "
               f"{len(report['features'])} features in this report")
    if ranked:
        rows = []
        for f in ranked:
            rows.append({
                "Feature": f["name"], "Shift share": None if f["share"] is None else 100*f["share"],
                "JS (bits)": f["js"], "Severity": f["severity"], "BH q": f["q_value"],
                "PSI": f["psi"], "Test": "KS" if f["test"] == "ks" else "χ²",
                "Statistic": f["statistic"], "Reference mean": f["reference_mean"],
                "Current mean": f["current_mean"], "Reference n": f["reference_n"],
                "Current n": f["current_n"], "Sparse counts": f.get("sparse_expected"),
            })
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
            "Shift share": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.1f%%"),
            "BH q": st.column_config.NumberColumn(format="%.3g"),
            "JS (bits)": st.column_config.NumberColumn(format="%.4g"),
        })
        st.caption("Share = feature Jensen–Shannon divergence divided by the total across "
                   "flagged features with JS scores. Correlated features may overlap. "
                   "BH q is the adjusted p-value. A large share can reflect a small absolute shift.")
    elif not report["features"] or analysis["untested"] == len(report["features"]):
        st.info("No tested features are available for this run.")
    elif not analysis["flagged"]:
        st.info("No tested feature was flagged. Other signals can still trigger an alert.")
    if analysis["flagged"] > len(ranked):
        st.warning("Some flagged features lack JS scores and cannot be ranked.")
    if analysis["untested"]:
        with st.expander("Untested features and sample counts"):
            st.dataframe([{"Feature": f["name"], "Reference n": f["reference_n"],
                           "Current n": f["current_n"]} for f in report["features"]
                          if f["drift"] is None], hide_index=True, width="stretch")

    st.markdown("**Model B risk contributions**  :orange-badge[EXPERIMENTAL]")
    if analysis["effects"]:
        st.caption(f"Stored risk {risk['probability']:.2%} · Ranked by absolute effect. "
                   "Each bar shows the original probability minus the probability after replacing "
                   "one input with its training median. Effects do not add up to total risk.")
        names, effects = zip(*reversed(analysis["effects"]))
        fig = go.Figure(go.Bar(y=names, x=[100*v for v in effects], orientation="h",
                               marker_color=["#cc6645" if v > 0 else "#16816b" for v in effects],
                               hovertemplate="%{y} · %{x:+.3f} pp<extra></extra>"))
        fig.update_layout(height=120 + 26*len(names), margin=dict(t=8, b=12, r=16, l=8),
                          xaxis_title="Change in failure probability (percentage points)")
        st.plotly_chart(fig, width="stretch")
    else:
        st.caption(f"No stored input effects for this run · {risk['status']}")
    st.divider()


def history(path, label):
    first = api(path)
    pages = max(1, (first["total"] + first["limit"] - 1) // first["limit"])
    page = st.number_input(f"{label} page", 1, pages, step=1, key=label) if pages > 1 else 1
    if page == 1:
        return first, first
    return first, api(f"{path}?offset={(page - 1) * first['limit']}")


COLORS = {"NORMAL": "#16816b", "INFO": "#3478c7", "WARNING": "#cc8500",
          "CRITICAL": "#c53a49", "RECOVERY": "#7951b6", "INSUFFICIENT_EVIDENCE": "#818995"}


def timeline(page, key):
    """Keep point order and missing measurements intact on the selected page."""
    records = list(reversed(page["items"]))
    if not records:
        return
    st.subheader("Monitoring timeline")
    st.caption(f"Runs #{records[0]['id']}–#{records[-1]['id']} · oldest to newest on this page. "
               "Each scenario replays its own history. Gaps indicate unavailable measurements.")
    ids = [r["id"] for r in records]
    levels = [r["decision"]["level"] for r in records]
    context = [f"{r['source']} · window {r['window']} · {level}" for r, level in zip(records, levels)]
    signals = [
        ("Max PSI", [r["metrics"].get("max_psi") for r in records], False),
        ("Drift share", [r["metrics"].get("drifting_feature_share") for r in records], True),
        ("MAE", [r["metrics"].get("rolling_mae") for r in records], False),
        ("Risk", [r["risk"]["probability"] for r in records], True),
    ]
    visible = [entry for entry in signals if any(v is not None for v in entry[1])]
    fig = make_subplots(rows=len(visible) + 1, cols=1, shared_xaxes=True,
                        row_heights=[1] * len(visible) + [.5], vertical_spacing=.045)
    palette = {"Max PSI": "#13988f", "Drift share": "#5980cd", "MAE": "#c67b30", "Risk": "#9170cb"}
    for row, (title, values, percent) in enumerate(visible, 1):
        fmt = ".1%" if percent else ".3f"
        fig.add_trace(go.Scatter(
            x=ids, y=values, name=title, mode="lines+markers", showlegend=False,
            line=dict(color=palette[title], width=2.5), connectgaps=False, customdata=context,
            marker=dict(size=7, color=palette[title]),
            hovertemplate="Run #%{x} · %{customdata}<br>" + title + " %{y:" + fmt + "}<extra></extra>"
        ), row=row, col=1)
        fig.update_yaxes(title_text=title, rangemode="tozero", tickformat=".0%" if percent else ".3g",
                         range=[0, 1.05] if percent else None, nticks=4, row=row, col=1)
    for level, color in COLORS.items():
        indices = [i for i, state in enumerate(levels) if state == level]
        if indices:
            fig.add_trace(go.Scatter(
                name=level, x=[ids[i] for i in indices], y=[0] * len(indices), mode="markers",
                marker=dict(symbol="square", color=color, size=13),
                customdata=[context[i] for i in indices],
                hovertemplate="Run #%{x} · %{customdata}<extra></extra>"
            ), row=len(visible)+1, col=1)
    fig.update_yaxes(title_text="Alert", visible=True, showticklabels=False, showgrid=False,
                     zeroline=False, row=len(visible)+1, col=1)
    fig.update_xaxes(tickmode="array", tickvals=ids[::max(1, (len(ids)+9)//10)],
                     tickprefix="#", showgrid=False)
    fig.update_yaxes(gridcolor="rgba(137,151,172,.18)", zeroline=False)
    fig.update_layout(height=180+110*len(visible), margin=dict(l=5, r=18, t=15, b=12),
                      legend=dict(orientation="h", y=-.14), hovermode="x")
    st.plotly_chart(fig, width="stretch", key=key)
    st.caption("Risk is the EXPERIMENTAL Model B estimate. MAE uses observed rental counts.")


def benchmark(latest):
    st.subheader("Cross-dataset generalization")
    st.caption("The same drift tests and anomaly scorer run on both datasets. "
               "The digits experiment evaluates detector portability only.")
    result = api("/benchmarks/second-dataset")
    bike, digits = st.columns(2)
    with bike:
        st.markdown("#### Latest custom comparison" if latest and latest["source"] == "custom_pair"
                    else "#### UCI Bike Sharing · reference")
        if latest:
            badge(latest["status"])
            st.write(f"Run #{latest['id']} · {latest['source']} · {latest['rows']} observations")
            rate = latest["metrics"].get("anomaly_rate")
            st.metric("Latest anomaly rate", "Unavailable" if rate is None else f"{rate:.2%}")
        else:
            st.info("Run monitoring in the sidebar to add a bike comparison.")
    with digits:
        st.markdown("#### Handwritten digits")
        control = result["random_half"]
        badge(control["status"])
        st.write(f"Random split · {control['reference']} reference / {control['rows']} comparison")
        st.metric("Control anomaly rate", f"{control['anomaly_rate']:.2%}")
    st.markdown("#### Digits · controlled changes")
    labels = {"random_half": "Random split", "single": "One quadrant", "multi": "Three quadrants",
              "missing": "Missing readings", "small": "Small batch"}
    frame = pd.DataFrame([{
        "Scenario": labels[k], "Status": v["status"], "Rows": v["rows"], "Tested": v["tested"],
        "Flagged quadrants": ", ".join(v["flags"]) or "—", "Scored": v["scored"],
        "Anomalies": v["anomalies"], "Anomaly rate": v["anomaly_rate"],
        "Upper-left missing": v["missing_upper_left"]} for k, v in result.items()])
    fig = px.bar(frame, x="Anomaly rate", y="Scenario", orientation="h", color="Status",
                 text="Anomaly rate", hover_data=["Scored", "Anomalies"],
                 color_discrete_map={"DRIFT": "#cc6245", "NO_DRIFT": "#16816b",
                                     "INSUFFICIENT_EVIDENCE": "#818995"})
    fig.update_traces(texttemplate="%{x:.2%}", textposition="outside", cliponaxis=False)
    fig.update_xaxes(tickformat=".0%", range=[0, 1.14])
    fig.update_yaxes(categoryorder="array", categoryarray=list(labels.values())[::-1], title=None)
    fig.update_layout(height=330, legend=dict(orientation="h", title=None, y=1.18),
                      margin=dict(l=8, r=30, t=40, b=8))
    st.plotly_chart(fig, width="stretch", key="digit-controls")
    st.dataframe(frame, hide_index=True, width="stretch")
    st.caption("Each digit becomes four mean ink densities. Missing rows are excluded only "
               "from anomaly scoring. Small batches can receive anomaly scores even when "
               "there is insufficient evidence for drift. Rates across datasets are not directly comparable.")


def shadow_benchmark():
    st.divider()
    st.subheader("Colab GPU Shadow Comparison")
    st.caption("Shadow only · Model A v1.3.1 remains the serving model until manual promotion. "
               "This view reads offline results and never executes a downloaded model.")
    result = api("/models/colab-comparison")
    if result["status"] == "UNAVAILABLE":
        st.info("Extract the trusted Colab ZIP into `artifacts/` so that "
                "`artifacts/colab_gpu/checksums.json` sits alongside the reports and winner files. "
                "Alternatively place `driftwatch_colab_gpu.zip` directly in `artifacts/`.")
    elif result["status"] == "INVALID":
        st.error("Bundle verification failed. Check the notebook version, manifest and file integrity. "
                 "Replace the entire bundle with a fresh export.")
    if st.button("Recheck Colab bundle"):
        st.rerun()
    if result["status"] != "VERIFIED":
        return
    device = "CUDA runtime" if result["device"] == "cuda" else "CPU diagnostic"
    st.caption(f"Verified checksums and report format · {device} · "
               "Checksums alone cannot authenticate the publisher.")
    names = {"HistGradientBoosting": "Colab HGB", "MLP": "PyTorch MLP"}
    winner = result["winner"]
    baseline = result["baseline"]
    selected = next(c for c in result["candidates"] if c["name"] == winner)
    left, right = st.columns(2)
    if baseline:
        left.metric("Frozen HGB · Test MAE", f"{baseline['test']['MAE']:.4f}")
    else:
        left.info("Frozen v1.3.1 metrics unavailable.")
    right.metric(f"{names.get(winner, winner)} · Winner Test MAE", f"{selected['test']['MAE']:.4f}")
    rows = []
    for model in ([baseline] if baseline else []) + result["candidates"]:
        label = "Frozen HGB" if model is baseline else names.get(model["name"], model["name"])
        for split in ("validation", "test"):
            if model[split] is not None:
                rows.append(dict(Model=label, Split=split.title(), **model[split]))
    frame = pd.DataFrame(rows)
    st.caption("Lower MAE and higher R² are better. Only the validation winner received a "
               "Colab Test score. Missing bars represent unevaluated candidates.")
    for col, metric, title in zip(st.columns(2), ("MAE", "R2"), ("MAE · rentals/hour", "R²")):
        fig = px.bar(frame, y="Model", x=metric, color="Split", barmode="group", orientation="h",
                     color_discrete_map={"Validation": "#38868c", "Test": "#d98336"},
                     text_auto=".4f", title=title)
        fig.update_layout(legend=dict(orientation="h", title=None, y=-.2), yaxis_title=None,
                          xaxis_title=None, height=390, margin=dict(l=0, r=12, t=48, b=8))
        fig.update_yaxes(autorange="reversed")
        col.plotly_chart(fig, width="stretch", key=f"shadow-{metric}")
    st.dataframe(frame, hide_index=True, width="stretch")
    detail = result["shap_comparison"]
    with st.expander("Winner explanation · SHAP vs. median replacement"):
        st.caption(f"{detail['method']} · validation row {detail['validation_index']} · rentals/hour. "
                   "Median replacement effects need not sum to the prediction.")
        effects = pd.DataFrame.from_dict(detail["effects"], orient="index")
        st.dataframe(effects.sort_values("absolute_difference", ascending=False), width="stretch")


def shadow_risk():
    st.divider()
    st.markdown("### Model B comparison  :blue-badge[OFFLINE SHADOW]")
    try:
        data = json.loads(Path(__file__).with_name("model_b_shadow.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st.info("Replay results unavailable. Frozen Model B still controls live risk estimates.")
        return
    st.caption(f"DW-M038 · {data['pairs']} held-out window pairs · {data['failures']} failures. "
               "Replays reuse calendar rows. Only frozen Model B informs live alerts.")
    st.markdown("**Locked shadow candidate** · Changes measured against frozen Model B")
    frozen, candidate = data["frozen"]["scores"], data["candidate"]["scores"]
    for col, (label, key, fmt) in zip(st.columns(4), [
        ("Recall", "recall", ".2%"), ("False-alarm rate", "false_alarm_rate", ".2%"),
        ("Brier score", "brier", ".4f"), ("Calibration error · ECE5", "ece5", ".4f"),
    ]):
        change = candidate[key] - frozen[key]
        col.metric(label, format(candidate[key], fmt),
                   f"{change:+.4f}" if fmt == ".4f" else f"{100*change:+.2f} pp",
                   delta_color="normal" if key == "recall" else "inverse")

    st.markdown(f"**{candidate['tp'] - frozen['tp']} more failures caught** with "
                f"**{frozen['fp'] - candidate['fp']} fewer false alarms** in the locked replay.")
    recall, calibration = go.Figure(), go.Figure()
    calibration.add_scatter(x=[0, 1], y=[0, 1], mode="lines", name="Ideal",
                            line=dict(color="#929daa", dash="dot"), hoverinfo="skip")
    for key, label, color, symbol in [("frozen", "Frozen", "#5683cd", "circle"),
                                      ("candidate", "Shadow", "#11998b", "diamond")]:
        series = data[key]
        groups = series["families"]
        recall.add_bar(name=label, marker_color=color, x=[k.title() for k in groups],
                       y=[g["tp"]/g["failures"] if g["failures"] else None for g in groups.values()],
                       customdata=[[g["tp"], g["failures"]] for g in groups.values()],
                       hovertemplate="%{x} · %{y:.1%}<br>%{customdata[0]} of %{customdata[1]} caught")
        points = series["bins"]
        calibration.add_scatter(name=label, mode="lines+markers", line_color=color,
                                marker=dict(symbol=symbol, size=10),
                                x=[b["predicted"] for b in points], y=[b["observed"] for b in points],
                                customdata=[b["count"] for b in points],
                                hovertemplate="Predicted %{x:.1%}<br>Observed %{y:.1%}<br>%{customdata} pairs")
    calibration.update_xaxes(title="Mean predicted risk", range=[-.025, 1.025], tickformat=".0%")
    calibration.update_yaxes(title="Observed failure rate")
    for col, fig, title, note in zip(st.columns(2), (recall, calibration),
            ("Recall by scenario", "Probability reliability"),
            ("Concept and volatility drive most gains. Both missed all eight gradual failures.",
             "Five equal-width bins. Below the diagonal means predicted risk was too high.")):
        with col.container(border=True):
            st.markdown(f"**{title}**")
            fig.update_yaxes(range=[-.025, 1.025], tickformat=".0%")
            fig.update_layout(height=340, margin=dict(t=40, l=8, r=12, b=8),
                              legend=dict(orientation="h", y=1.16), hovermode="closest")
            st.plotly_chart(fig, width="stretch")
            st.caption(note)

    st.markdown("**Operating points**")
    table = {}
    for key, name in [("frozen", "Frozen"), ("raw", "Shadow"), ("candidate", "Shadow · locked")]:
        s = data[key]["scores"]
        table[f"{name} @ {data[key]['cutoff']:.4f}"] = {
            "Caught": s["tp"], "False positives": s["fp"], "Recall": f"{s['recall']:.2%}",
            "Precision": f"{s['precision']:.2%}", "False-alarm rate": f"{s['false_alarm_rate']:.2%}",
            "Brier": f"{s['brier']:.6f}", "ECE5": f"{s['ece5']:.6f}"}
    st.dataframe(pd.DataFrame.from_dict(table, orient="index"), width="stretch")
    st.caption("The raw logistic model uses recent labeled errors. Lowering its cutoff changes "
               "detections, leaving probabilities unchanged. Lower Brier and ECE5 are better.")


def reset_simulation():
    st.session_state.update(sim_mode="Gradual", sim_intensity=0.0, sim_onset=25,
                            sim_spikes=0, sim_seed=41)


def live_view(recent):
    """Only the read-only snapshot fragment is scheduled while this tab is open."""
    from urllib.parse import urlencode

    st.subheader("Live monitoring")
    catalog = api("/monitor/streams?limit=200")
    options = sorted({s["latest"]["source"] for s in catalog["items"]}
                     | {r["source"] for r in recent}
                     | set(st.session_state.get("live_sources", [])))
    left, middle, right = st.columns([4, 1.3, 1.3], vertical_alignment="bottom")
    pinned = left.multiselect("Pin sources", options, max_selections=5, key="live_sources",
                              placeholder="Follow the five most recently active sources",
                              accept_new_options=True, help="Enter an exact source ID for older streams.")
    interval = middle.selectbox("Refresh", [5, 10, 30, 60], index=1,
                                format_func=lambda n: f"{n} seconds", key="live_interval")
    enabled = right.toggle("Auto-refresh", value=True, key="live_enabled")
    if any(not s.strip() or len(s) > 104 for s in pinned):
        st.warning("Use source IDs of up to 104 characters.")
        return
    metric = st.radio("Signal", ["Maximum PSI", "Prediction PSI", "Flagged share", "Anomaly rate"],
                      horizontal=True, key="live_metric")
    field = {"Maximum PSI": "max_psi", "Prediction PSI": "prediction_psi",
             "Flagged share": "drifting_feature_share", "Anomaly rate": "anomaly_rate"}[metric]
    query = urlencode({"source": pinned}, doseq=True)

    @st.fragment(run_every=interval if enabled else None)
    def refresh():
        stamp, button = st.columns([4, 1], vertical_alignment="center")
        button.button("Refresh now", key="live_now", width="stretch")
        headers = {"X-API-Key": api_key} if api_key else {}
        try:
            response = connection(API).get("/monitor/live" + ("?" + query if query else ""),
                                           headers=headers, timeout=4)
            response.raise_for_status()
            points = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (401, 403):
                st.error("Live access denied. Check your API key.")
            else:
                st.warning("Live data unavailable. " + ("Retrying automatically." if enabled
                                                       else "Select Refresh now to retry."))
            return
        now = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
        mode = f"Live · every {interval}s" if enabled else "Auto-refresh paused"
        stamp.caption(f"{mode} · Checked {now} · Up to 20 runs per source")
        if not points:
            st.info("No matching runs. Record a batch in Streams or change the pinned sources.")
            return
        groups = {}
        for p in points:
            groups.setdefault(p["source"], []).append(p)
        if set(pinned) - groups.keys():
            st.caption("Some pinned sources have no recorded runs.")
        latest_points = [group[0] for group in groups.values()]
        events = [p for p in points if p["level"] in ("INFO", "WARNING", "CRITICAL", "RECOVERY")]
        unresolved = [p for p in events if p["level"] != "RECOVERY" and not p["resolved_at"]]
        cards = st.columns(4)
        cards[0].metric("Sources", len(groups))
        cards[1].metric("Latest in drift", sum(p["status"] == "DRIFT" for p in latest_points))
        cards[2].metric("Unresolved in view", len(unresolved))
        cards[3].metric("Newest run", f"#{points[0]['run_id']}")
        st.dataframe([{"Source": p["source"], "Run": p["run_id"], "Batch": p["window"],
                       "Drift": p["status"], metric: p[field], "Decision": p["level"],
                       "Resolved": p["resolved_at"], "Recorded": p["created_at"]}
                      for p in latest_points], hide_index=True, width="stretch")
        fig = go.Figure()
        for name, group in groups.items():
            ordered = group[::-1]
            if any(p[field] is not None for p in ordered):
                fig.add_scatter(name=name, x=[p["created_at"] for p in ordered],
                                y=[p[field] for p in ordered], mode="lines+markers", connectgaps=False,
                                customdata=[[p["run_id"], p["status"], p["level"]] for p in ordered],
                                hovertemplate="Run #%{customdata[0]} · %{y:.4g}<br>"
                                              "%{customdata[1]} · %{customdata[2]}")
        if fig.data:
            fig.update_layout(height=300, xaxis_title="Recorded time (UTC)", yaxis_title=metric,
                              legend=dict(orientation="h"), margin=dict(t=15, b=8))
            st.plotly_chart(fig, width="stretch", key="live_trend")
        else:
            st.info("No scored values for this signal. Missing measurements are not zero.")
        st.markdown("**Recent alerts and recoveries**")
        st.caption("Newest first · Counts cover the displayed history only. Resolve records in Alerts.")
        if events:
            st.dataframe([{"Run": p["run_id"], "Source": p["source"], "Level": p["level"],
                           "State": "Recovery" if p["level"] == "RECOVERY" else
                           ("Resolved" if p["resolved_at"] else "Open"),
                           "Reasons": ", ".join(p["reasons"]), "Recorded": p["created_at"]}
                          for p in events], hide_index=True, width="stretch")
        else:
            st.caption("No alerts or recoveries in view.")

    refresh()


def stream_dashboard():
    import re
    from urllib.parse import urlencode

    st.subheader("Dataset & model monitoring")
    st.caption("External regression predictions · One reference and alert history per dataset / model version")
    message = st.session_state.pop("stream_saved", None)
    if message:
        st.success(message)
    with st.expander("Record a prediction batch"):
        st.write("Use numeric CSVs with matching input columns and a complete **prediction** column. "
                 "Add **actual** to the current CSV for MAE and RMSE. Use the same target units.")
        st.caption("Supply the identical reference file each time. At least 200 observed values per "
                   "reference column. Only aggregates and fingerprints are stored. "
                   "Submissions create real monitoring decisions and may trigger webhooks.")
        left, right = st.columns(2)
        dataset = left.text_input("Dataset ID", placeholder="rentals", max_chars=48)
        model = right.text_input("Model version", placeholder="forest-v2", max_chars=48)
        valid = all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,47}", v) for v in (dataset, model))
        if dataset and model and not valid:
            st.warning("Start IDs with a letter or digit. Only letters, digits, dots, hyphens and underscores.")
        stream_key = f"{dataset}:{model}" if valid else "unset"
        reference = left.file_uploader("Model reference CSV", type=["csv"], max_upload_size=5,
                                       key=f"reference:{stream_key}", disabled=not valid)
        batch = right.file_uploader("Prediction batch CSV", type=["csv"], max_upload_size=5,
                                    key=f"batch:{stream_key}:{st.session_state.get('batch_revision', 0)}",
                                    disabled=not valid)
        if st.button("Record model batch", disabled=not (valid and reference and batch), type="primary"):
            query = urlencode(dict(dataset=dataset, model=model))
            run = api(f"/monitor/streams?{query}", files={
                "reference_file": ("reference.csv", reference.getvalue(), "text/csv"),
                "current_file": ("batch.csv", batch.getvalue(), "text/csv")})
            st.session_state["stream_saved"] = f"Saved run #{run['id']} · Batch {run['window']}"
            st.session_state["batch_revision"] = st.session_state.get("batch_revision", 0) + 1
            st.rerun()

    _, page = history("/monitor/streams", "Streams")
    entries = {f"{s['dataset']} / {s['model']}": s for s in page["items"]}
    if not entries:
        st.info("Record a prediction batch above to start tracking a model.")
        return
    st.markdown("**Latest batch per stream**")
    rows = []
    for label, item in entries.items():
        run = item["latest"]
        m = run["metrics"]
        rows.append({"Stream": label, "Run": run["id"], "Batch": run["window"],
                     "Alert": run["decision"]["level"], "Drift": run["status"],
                     "Prediction PSI": m["prediction_psi"], "Flagged": int(m["drifting_feature_count"]),
                     "MAE": m["rolling_mae"], "RMSE": m["rmse"], "Labels": int(m["label_count"]),
                     "Rows": run["rows"], "Reference SHA-256": item["reference_sha256"]})
    st.dataframe(rows, hide_index=True, width="stretch")
    labels = st.multiselect("Compare streams on this page", list(entries), default=list(entries)[:2],
                            max_selections=5)
    if not labels:
        return
    cohorts = {(entries[k]["dataset"], entries[k]["evaluation_sha256"]) for k in labels}
    if len(cohorts) > 1:
        st.warning("Latest batches differ in dataset, ordered inputs or labels. "
                   "Do not rank their errors against one another.")
    elif len(labels) > 1 and all(entries[k]["latest"]["metrics"]["label_count"] for k in labels):
        st.caption("Latest batches match on dataset, ordered inputs and labels. Verify target units.")
    field = st.radio("Trend", ["Prediction PSI", "Maximum PSI", "Flagged share", "MAE", "RMSE"],
                     horizontal=True)
    metric = {"Prediction PSI": "prediction_psi", "Maximum PSI": "max_psi",
              "Flagged share": "drifting_feature_share", "MAE": "rolling_mae", "RMSE": "rmse"}[field]
    fig = go.Figure()
    for label in labels:
        item = entries[label]
        params = urlencode(dict(dataset=item["dataset"], model=item["model"], limit=50))
        points = list(reversed(api(f"/monitor/runs?{params}")["items"]))
        if any(p["metrics"][metric] is not None for p in points):
            fig.add_scatter(name=label, x=[p["window"] for p in points],
                            y=[p["metrics"][metric] for p in points], mode="lines+markers",
                            customdata=[p["id"] for p in points], connectgaps=False,
                            hovertemplate="Batch %{x} · Run #%{customdata}<br>%{y:.4g}")
        else:
            st.caption(f"{label} · {field} unavailable")
    if fig.data:
        fig.update_layout(height=340, xaxis_title="Batch within stream", yaxis_title=field,
                          legend=dict(orientation="h"), margin=dict(t=15, b=10))
        st.plotly_chart(fig, width="stretch")
    st.caption("Latest 50 batches per stream, ordered by submission. Batch numbers do not imply "
               "matching time periods. Missing values are unscored. See Alerts for per-run evidence.")


def playground():
    import numpy as np
    import yaml
    from fastapi import HTTPException

    from backend.upload import LIMIT, parse_csv
    from src.drift.playground import demo, simulate

    policy = yaml.safe_load((Path(__file__).resolve().parents[1] / "configs/config.yaml")
                            .read_text(encoding="utf-8"))["drift_policy"]
    minimum = policy["min_sample_size"]
    st.markdown("### Drift playground  :blue-badge[SIMULATION]")
    st.caption("Adjust a copy of one feature. No saved runs, model predictions, alerts or webhooks.")
    controls, output = st.columns([1, 2.4], gap="medium")
    with controls.container(border=True):
        upload = st.file_uploader("Use your own CSV", type=["csv"], max_upload_size=5,
                                  help="UTF-8 with unique headers. Text columns are ignored. "
                                       "Exclude cnt, instant, casual and registered.")
        if upload is None:
            frame = demo()
            st.caption("Built-in demo · 600 synthetic rows")
        else:
            if upload.size > LIMIT:
                st.error("CSV exceeds 5 MiB.")
                return
            try:
                frame = parse_csv(upload.getvalue(), general=True)
            except HTTPException as exc:
                st.error(exc.detail)
                return
            if len(frame) > 100_000:
                st.error("Use up to 100,000 rows for interactive simulation.")
                return
            st.caption(f"{len(frame):,} rows · Numeric columns only · Original order")
        feature = st.selectbox("Feature", frame.columns.tolist(), key="sim_feature")
        mode = st.radio("Shift pattern", ["Gradual", "Sudden"], horizontal=True, key="sim_mode")
        intensity = st.slider("Shift intensity (σ)", -4.0, 4.0, 1.5, .1, key="sim_intensity",
                              help="Gradual shifts reach this level at the end. Sudden shifts apply it immediately.")
        onset = st.slider("Shift starts at", 0, 90, 25, 5, format="%d%%", key="sim_onset")
        rate = st.slider("Inject anomalies", 0, 20, 2, format="%d%%", key="sim_spikes")
        st.caption("Spikes add or subtract 6 standard deviations anywhere in the series.")
        seed = st.number_input("Random seed", 0, 999999, 41, key="sim_seed")
        st.button("Reset to reference", on_click=reset_simulation, width="stretch")
    with output:
        ref = frame[feature]
        try:
            result = simulate(ref, policy, mode=mode, intensity=intensity, onset=onset,
                              anomaly_pct=rate, seed=seed)
        except ValueError as exc:
            st.warning(str(exc))
            return
        stats = result.diagnostics
        st.caption(f"{ref.count():,} observed · {ref.isna().sum():,} missing · "
                   f"{len(result.spikes):,} injected spikes · Shift starts at row {result.start + 1:,}")
        cards = st.columns(4)
        cards[0].metric("KS decision", {"DRIFT": "Drift", "NO_DRIFT": "No drift",
                                      "INSUFFICIENT_EVIDENCE": "Too few"}[stats["status"]])
        for card, (label, field) in zip(cards[1:], [("KS distance", "statistic"), ("PSI", "psi"),
                                                    ("Mean change", "delta")]):
            value = result.values.mean() - ref.mean() if field == "delta" else stats[field]
            card.metric(label, "—" if value is None else f"{value:.3g}")
        if stats["q_value"] is None:
            st.info(f"Insufficient evidence · The detector needs {minimum} observed values.")
        else:
            st.caption(f"Adjusted p = {stats['q_value']:.3g} · α = {policy['fdr_alpha']} · "
                       "Paired copies share rows. Treat the test as a simulation diagnostic.")
        trace, distribution = go.Figure(), go.Figure()
        indices = np.linspace(0, len(ref)-1, min(len(ref), 3000), dtype=int)
        spikes = result.spikes[:1000]
        edges = np.histogram_bin_edges([min(ref.min(), result.values.min()),
                                        max(ref.max(), result.values.max())], bins=40)
        for name, values, color in [("Reference", ref, "#5683cd"),
                                     ("Simulated", result.values, "#11998b")]:
            trace.add_scatter(x=indices+1, y=values.iloc[indices], name=name, mode="lines",
                              line=dict(color=color, width=1.8))
            counts, _ = np.histogram(values.dropna(), bins=edges)
            distribution.add_bar(x=(edges[1:]+edges[:-1])/2, y=counts, name=name,
                                 marker_color=color, opacity=.7)
        trace.add_vline(x=result.start+1, line_dash="dot", line_color="#929daa")
        if len(spikes):
            trace.add_scatter(x=spikes+1, y=result.values.iloc[spikes], name="Injected",
                              mode="markers", marker=dict(color="#e58a35", symbol="diamond", size=8))
        trace.update_xaxes(title="Row number")
        distribution.update_layout(barmode="overlay")
        distribution.update_yaxes(title="Observations")
        for fig, title in [(trace, "Signal over rows"), (distribution, "Value distribution")]:
            with st.container(border=True):
                st.markdown(f"**{title}**")
                fig.update_layout(height=265, margin=dict(t=35, l=5, r=12, b=5),
                                  legend=dict(orientation="h", y=1.25))
                st.plotly_chart(fig, width="stretch")
        if len(ref) > len(indices) or len(result.spikes) > len(spikes):
            st.caption("Signal preview limited to 3,000 rows and 1,000 spikes. "
                       "The histogram and statistics use every observed value.")


def badge(level):
    color = {"WARNING": "orange", "CRITICAL": "red", "INFO": "blue",
             "RECOVERY": "green", "NORMAL": "green"}.get(level, "gray")
    st.markdown(f":{color}-badge[{level}]")


def chart(frame, x, y, color):
    fig = px.bar(frame, x=x, y=y, color=color, orientation="h",
                 color_discrete_map={"Flagged": "#d45c42", "Clear": "#17837d",
                                     "Raises risk": "#d45c42", "Lowers risk": "#17837d",
                                     "Unchanged": "#8791a2"})
    fig.update_layout(height=max(280, 32*len(frame)+100), showlegend=True,
                      legend=dict(orientation="h", title=None, y=1.16),
                      margin=dict(t=24, l=0, r=20, b=12), yaxis_title=None)
    st.plotly_chart(fig, width="stretch")


def move_demo(step):
    st.session_state.tour_step = step


def exit_demo():
    st.query_params.pop("demo", None)


@st.cache_data(max_entries=14, show_spinner=False)
def demo_windows(intensity):
    from src.monitoring.walkthrough import replay
    return replay(intensity)


def walkthrough():
    from backend.pdf_report import render

    step = st.session_state.get("tour_step", 0)
    stages = ["Baseline", "Shift", "Investigate", "Recovery"]
    for i, col in enumerate(st.container(key="toursteps").columns(4)):
        col.button(f"0{i+1}   {stages[i]}", key=f"step_{i}", width="stretch",
                   type="primary" if i == step else "secondary", on_click=move_demo, args=(i,))

    reference, windows = demo_windows(st.session_state.get("tour_strength", 1.5))
    selected = windows[step]
    report, analysis = selected["report"], selected["analysis"]
    run, alert = report["run"], report["alert"]
    level = alert["level"]
    title, copy = [
        ("What does normal look like?", "Compare 240 hourly observations with the reference. "
         "Daily peaks are expected. Watch what happens when demand starts climbing."),
        ("Introduce a gradual shift", "Demand rises through this window. Temperature moves by 30% of "
         "the same standardized shift. Set the intensity to zero to test a control."),
        ("Which signals explain the decision?", "The shift now lasts a full window. DriftWatch checks "
         "for repeated signals before escalating. Inspect the feature ranking below."),
        ("Did the signal clear?", "Return to the original data distribution. Compare the last "
         "decision with the previous window and download the investigation for review."),
    ][step]
    st.html(f'<div class="dw-kicker">WINDOW 0{step+1} / 04</div>'
            f'<div class="dw-title">{title}</div><div class="dw-copy">{copy}</div>')
    plot, panel = st.columns([2.1, 1], gap="medium")
    with panel.container(border=True, key="tourpanel"):
        badge(level)
        message = {"NORMAL": "No active signals", "INFO": "First signal",
                   "WARNING": "Repeated signal", "RECOVERY": "Signals cleared"}
        st.markdown("**" + message.get(level, level) + "**")
        st.caption("Signals · " + (", ".join(alert["reasons"]) or "none") +
                   "  \nConfirmed · " + (", ".join(alert["confirmed"]) or "none"))
        st.slider("Shift intensity (σ)", 0., 3., 1.5, .25, key="tour_strength",
                  help="Changes windows 2 and 3. Every step is recalculated in chronological order.")
        if step < 3:
            st.button(["Introduce shift", "Investigate signals", "Check recovery"][step],
                      type="primary", width="stretch", on_click=move_demo, args=(step+1,))
        else:
            st.download_button("Download incident PDF", render(windows[2]["report"],
                               [w["report"]["alert"] for w in windows[2::-1]]),
                               "driftwatch-synthetic-window-3.pdf", "application/pdf",
                               type="primary", width="stretch", on_click="ignore")
            st.caption("Synthetic window 3 · Illustrative timestamps")
        left, right = st.columns(2)
        left.button("Back", disabled=step == 0, on_click=move_demo, args=(step-1,), width="stretch")
        right.button("Restart", on_click=start_demo, width="stretch")
    with plot.container(border=True):
        feature = st.segmented_control("Compare feature", list(reference), default="Demand",
                                       key="tour_feature", label_visibility="collapsed") or "Demand"
        fig = go.Figure()
        for label, values, color in [("Reference", reference[feature], "#6289c5"),
                                     ("Window " + str(step+1), selected["frame"][feature], "#089487")]:
            hourly = values.groupby(values.index % 24).mean()
            fig.add_scatter(x=hourly.index, y=hourly, name=label, mode="lines+markers",
                            line=dict(color=color, width=3), marker_size=5,
                            hovertemplate="%{y:.2f}")
        fig.update_layout(height=265, hovermode="x unified", margin=dict(l=8, r=12, t=34, b=5),
                          legend=dict(orientation="h", y=1.18), yaxis_title=feature,
                          xaxis=dict(title="Hour of day", tickvals=[0, 4, 8, 12, 16, 20, 23]))
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        st.caption("Hourly means · Tests use all 1,200 reference rows and 240 current rows.")
    cards = st.container(key="summary").columns(4)
    cards[0].metric("Flagged features", f"{analysis['flagged']} / 3")
    cards[1].metric("Maximum PSI", f"{run['metrics']['max_psi']:.3f}")
    cards[2].metric("Anomaly rate", f"{run['metrics']['anomaly_rate']:.1%}")
    cards[3].metric("Alert decision", level.title())
    if step == 2:
        st.subheader("Investigation")
        for f in analysis["contributions"]:
            st.progress(float(f["share"]), text=f"{f['name']} · {f['share']:.1%} of flagged JS divergence")
        for action in analysis["actions"]:
            st.write("• " + action)
        st.caption("Distribution shifts are evidence for investigation. They cannot prove forecast failure.")
    if step == 3:
        st.subheader("Decision history")
        st.dataframe([{"Window": i+1, "Stage": stages[i], "Drift": w["report"]["run"]["status"],
                       "Alert": w["report"]["alert"]["level"],
                       "Signals": ", ".join(w["report"]["alert"]["reasons"]) or "None"}
                      for i, w in enumerate(windows)], width="stretch", hide_index=True)
    with st.expander("How the detector reached this decision"):
        st.caption("KS compares distributions. The Benjamini–Hochberg correction accounts for "
                   "multiple tests. Isolation Forest scores unusual combinations separately.")
        st.dataframe(pd.DataFrame(report["features"])[["name", "status", "statistic", "q_value", "psi", "js"]],
                     hide_index=True, width="stretch")
    st.caption("Isolated simulation · No saved runs, webhooks or serving model predictions.")
    st.button("Exit demo", on_click=exit_demo)


def start_demo():
    st.session_state.update(tour_step=0, tour_strength=1.5, tour_feature="Demand")
    st.query_params["demo"] = "1"


if not tour:
    st.sidebar.button("Guided demo", icon=":material/play_circle:", on_click=start_demo, width="stretch")
    health = api("/health")
    ok = health["status"] == "ok"
subtitle = "Guided demo &nbsp; / &nbsp; Bike rental demand" if tour else "Model monitoring &nbsp; / &nbsp; Operations"
state = "Synthetic data" if tour else ("API online" if ok else "API degraded")
st.html(f"""
<div class="dw-head">
  <div class="dw-mark" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
  <div><strong>DriftWatch</strong><small>{subtitle}</small></div>
  <span class="state {'' if tour or ok else 'degraded'}">● &nbsp; {state}</span>
</div>
""")
if tour:
    walkthrough()
    st.stop()

if health["auth_enabled"] and not api_key:
    api_key = st.sidebar.text_input("API key", type="password")
    if not api_key:
        st.info("Enter your API key in the sidebar to view monitoring results.")
        st.stop()
    if not api_key.isascii() or not api_key.isprintable() or api_key != api_key.strip():
        st.error("Invalid key format.")
        st.stop()
elif not health["auth_enabled"]:
    st.sidebar.warning("Authentication disabled · local use only")
with st.sidebar:
    st.subheader("Scenario replay")
    st.caption("UCI Bike Sharing · 2011–2012  \nReplay a held-out episode. Only the selected window is saved.")
    with st.form("replay"):
        scenario = st.selectbox("Scenario", ["normal", "gradual", "sudden", "concept", "recovery"])
        window = st.slider("Window · 200 observations", 1, 12, 1)
        labeled = st.checkbox("Include observed counts", value=True)
        if st.form_submit_button("Run monitoring", type="primary", width="stretch",
                                 disabled=not health["dataset"] or not health["model_a"]):
            with st.spinner("Evaluating against Train…"):
                result = api("/monitor/run", dict(scenario=scenario, window=window, labeled_mode=labeled))
            st.session_state["drift_run"] = result["id"]
            st.session_state["Runs"] = 1
            st.success(f"Recorded run #{result['id']}")
    st.button("Refresh history", width="stretch")
    st.divider()
    st.caption("Alert webhook · " + ("Enabled" if health["webhook_enabled"] else "Disabled"))
    if not health["dataset"] or not health["model_a"]:
        st.caption("Replay requires hour.csv and Model A. The guided demo and CSV comparisons are available.")

uploaded = st.session_state.pop("uploaded_run", None)
if uploaded:
    st.session_state.update(drift_run=uploaded, Runs=1, Alerts=1,
                            overview_run=uploaded, alerts_run=uploaded)
with st.sidebar:
    first, run_page = history("/monitor/runs", "Runs")
runs = run_page["items"]
latest = first["items"][0] if first["items"] else None
overview, live, drift, streams, lab, perf, risk, alerts, generalization = st.tabs(
    ["Overview", "Live", "Data Drift", "Streams", "Playground", "Performance & Model A", "Failure Risk (Experimental)", "Alerts",
     "Generalization Benchmark"], key="workspace", on_change="rerun")
if overview.open or perf.open:
    models = {m["name"]: m for m in api("/models")}
if overview.open:
    with overview:
        if latest:
            decision = latest["decision"]
            level = decision["level"]
            reasons = ", ".join(decision["reasons"]) or "no active signals"
            guidance = {
                "drift": "Open Data Drift to inspect the flagged features.",
                "risk": "Review the experimental estimate in Failure Risk.",
                "anomalies": "Inspect the anomaly rate and sample size in Data Drift.",
                "quality": "Check missing and out-of-range values in the incident report.",
                "performance": "Compare observed MAE with the baseline in Performance & Model A.",
            }
            action = next((guidance[k] for k in ("quality", "performance", "drift", "anomalies", "risk")
                           if k in decision["reasons"]), "No active signals in this window.")
            if level == "INSUFFICIENT_EVIDENCE":
                action = "Check sample counts and missing values before interpreting this run."
            st.html(f"""
            <div class="dw-run" style="--signal:{COLORS[level]}">
              <small>LATEST RUN &nbsp; #{latest['id']} &nbsp; / &nbsp; {escape(latest['source'].upper())}
              &nbsp; / &nbsp; {latest['rows']:,} ROWS &nbsp; / &nbsp; {'LABELED' if latest['labeled_mode'] else 'UNLABELED'}</small>
              <b>{level.replace('_',' ').title()}{' · ' + escape(reasons) if decision['reasons'] else ''}</b>
              {action}
            </div>""")
        else:
            st.subheader("Start monitoring")
            with st.container(border=True):
                st.markdown("**See how a shift becomes an alert**")
                st.caption("Explore four synthetic windows, adjust the signal and download a sample PDF. "
                           "The demo leaves monitoring history untouched.")
                st.button("Start guided demo", type="primary", on_click=start_demo)
            st.caption("For a recorded run, use the sidebar replay or compare CSVs in Data Drift.")
        cards = st.container(key="summary").columns(4)
        cards[0].metric("Recorded runs", first["total"])
        measures = latest["metrics"] if latest else {}
        for card, (label, field, fmt) in zip(cards[1:], [
            ("Drift flags", "drifting_feature_count", ".0f"),
            ("Max PSI", "max_psi", ".3f"),
            ("Anomaly rate", "anomaly_rate", ".1%"),
        ]):
            value = measures.get(field)
            card.metric(label, format(value, fmt) if value is not None else "—")
        if runs:
            timeline(run_page, "overview-history")
            st.subheader("Run history")
            exports([r["id"] for r in runs], "overview")
            st.dataframe([dict(run=r["id"], source=r["source"], window=r["window"], end=r["end"],
                               labeled=r["labeled_mode"], drift=r["status"], alert=r["decision"]["level"],
                               MAE=r["metrics"].get("rolling_mae"), anomaly_rate=r["metrics"].get("anomaly_rate"))
                          for r in runs], hide_index=True, width="stretch")
        for col, m in zip(st.columns(2), models.values()):
            with col.container(border=True):
                st.caption(m["name"].replace("_", " ").upper() + " · " + m["status"].upper()
                           + (" · EXPERIMENTAL" if m["experimental"] else " · FROZEN"))
                st.write(m["metadata"].get("winner") or m["metadata"].get("selected") or "Metadata unavailable")

if drift.open:
    with drift:
        pair_run = bool(uploaded and latest and latest["source"] == "custom_pair")
        with st.expander("Upload Custom CSV Batch", expanded=bool(uploaded and not pair_run)):
            st.caption("UTF-8 CSV · 5 MiB maximum · Use any subset of temp, atemp, hum, windspeed "
                       "on the UCI 0–1 scale. Leave missing cells blank. Each test needs 200 values. "
                       "Only aggregates are saved. Model B is unavailable for custom batches.")
            file = st.file_uploader("Weather observations", type=["csv"], max_upload_size=5)
            if st.button("Monitor CSV", disabled=file is None, type="primary"):
                result = api("/monitor/upload", files={"file": (file.name, file.getvalue(), "text/csv")})
                st.session_state["uploaded_run"] = result["id"]
                st.rerun()
            if uploaded and not pair_run:
                st.success(f"Recorded CSV run #{uploaded}")
        with st.expander("Compare Custom Reference vs. Current CSV", expanded=pair_run):
            st.caption("Two UTF-8 CSVs · 5 MiB per file. Shared numeric headers are matched by name. "
                       "Leave missing cells blank. Each feature needs 200 observations in both files. "
                       "Remove cnt, casual, registered and instant. Reports retain feature names.")
            left, right = st.columns(2)
            reference = left.file_uploader("Reference CSV", type=["csv"], max_upload_size=5)
            current_file = right.file_uploader("Current CSV", type=["csv"], max_upload_size=5)
            if st.button("Compare CSVs", type="primary", disabled=reference is None or current_file is None):
                result = api("/monitor/compare", files={
                    "reference_file": (reference.name, reference.getvalue(), "text/csv"),
                    "current_file": (current_file.name, current_file.getvalue(), "text/csv")})
                st.session_state["uploaded_run"] = result["id"]
                st.rerun()
            if pair_run:
                st.success(f"Recorded comparison #{uploaded}")
        st.subheader("Feature distributions")
        if runs:
            by_id = {r["id"]: r for r in runs}
            if st.session_state.get("drift_run") not in by_id:
                st.session_state.pop("drift_run", None)
            key = st.selectbox("Monitoring run", list(by_id), key="drift_run",
                               format_func=lambda i: f"#{i} · {by_id[i]['source']} · window {by_id[i]['window']}")
            current = by_id[key]
            badge(current["status"])
            if current["source"] in {"custom_csv", "custom_pair"} or current.get("source_type") == "model_stream":
                metrics = current["metrics"]
                if current["source"] == "custom_pair":
                    st.caption("Model B · UNAVAILABLE_CUSTOM_PAIR · Unlabeled comparison")
                    cols = st.columns(4)
                    cols[0].metric("Reference rows", int(metrics["reference_rows"]))
                    cols[1].metric("Current rows", current["rows"])
                    cols[2].metric("Shared features", int(metrics["shared_features"]))
                    count = metrics["anomaly_count"]
                    cols[3].metric("Anomalies", int(count) if count is not None else "N/A")
                rate = metrics.get("anomaly_rate")
                st.write(f"{current['rows']} rows · {int(metrics['scored_count'])} scored · "
                         + ("Anomaly rate unavailable" if rate is None else f"Anomaly rate {rate:.2%}"))
            data = pd.DataFrame(api(f"/drift/features/{key}"))
            if current["status"] == "INSUFFICIENT_EVIDENCE":
                st.warning("Insufficient evidence. Each test needs 200 observed values in both samples.")
            if not data.empty:
                data["KS"] = data.statistic.where(data.test == "ks")
                data["signal"] = data.drift.map({True: "Flagged", False: "Clear"})
                labels = {"KS": "KS", "psi": "PSI", "js": "JS", "wasserstein": "Wasserstein",
                          "q_value": "BH q-value"}
                metric = st.radio("Compare", list(labels), horizontal=True, format_func=labels.get)
                valid = data.dropna(subset=[metric])
                if not valid.empty:
                    chart(valid.nlargest(30, metric).sort_values(metric), metric, "name", "signal")
                    if len(valid) > 30:
                        st.caption("Showing the 30 largest values. The table includes all features.")
                st.dataframe(data.drop(columns="signal"), hide_index=True, width="stretch")
        else:
            st.info("No recorded windows yet.")

if perf.open:
    with perf:
        st.subheader("Model A · Frozen evaluation")
        meta = models["model_a"]["metadata"]
        if meta.get("validation") and meta.get("test"):
            st.write(meta["winner"])
            for col, (name, value) in zip(st.columns(4), meta["test"].items()):
                col.metric("Test " + name, f"{value:.2%}" if name == "WAPE" else f"{value:.4f}")
            st.caption("Validation leaderboard · WAPE is a fraction. Only the validation winner was tested.")
            st.dataframe(pd.DataFrame(meta["validation"]).T.sort_values("MAE"), width="stretch")
            with st.expander("Exact evaluation values"):
                st.json({"validation": meta["validation"], "test": meta["test"]})
        else:
            st.info("Model A evaluation metadata is unavailable.")
        shadow_benchmark()

if risk.open:
    with risk:
        st.markdown("### Next-window failure risk  :orange-badge[EXPERIMENTAL]")
        st.warning("Controlled replays only. Independent production failure logs are still required. "
                   "Persistent alerts occurred even on unmodified data.")
        if runs:
            estimate = api("/risk/latest")
            st.caption(f"Run #{estimate['run_id']} · {estimate['status']}")
            if estimate["probability"] is not None:
                st.metric("Estimated failure probability", f"{estimate['probability']:.2%}")
                st.caption("Signed probability change relative to replacing one input with its training median. "
                           "Effects are non-additive and do not establish causality.")
                effects = pd.Series(estimate["attributions"]).rename_axis("Feature").reset_index(name="Effect")
                effects["Direction"] = effects.Effect.map(
                    lambda v: "Raises risk" if v > 0 else "Lowers risk" if v < 0 else "Unchanged")
                chart(effects.sort_values("Effect"), "Effect", "Feature", "Direction")
            else:
                st.info("Risk requires a complete labeled window, sufficient evidence and Model B.")
        else:
            st.info("Run a labeled scenario to estimate risk.")
        shadow_risk()

if alerts.open:
    with alerts:
        st.subheader("Decision history")
        st.caption("Newest first · Resolution acknowledges a record. It does not reset the monitoring policy.")
        _, alert_page = history("/alerts", "Alerts")
        events = alert_page["items"]
        if events:
            offset = alert_page["offset"]
            selected = run_page if offset == run_page["offset"] else api(f"/monitor/runs?offset={offset}")
            timeline(selected, "alert-history")
            report = exports([event["run_id"] for event in events], "alerts")
            incident_view(report)
            st.markdown("**All decisions on this page**")
        if not events:
            st.info("No decisions recorded.")
        for event in events:
            with st.container(border=True):
                left, middle, right = st.columns([2, 5, 2])
                with left:
                    badge(event["level"])
                middle.write(f"Run #{event['run_id']} · {event['source']}")
                middle.caption(event["created_at"] + " · " + (", ".join(event["reasons"]) or "No active signals"))
                if event["resolved_at"]:
                    right.caption("Resolved · " + event["resolved_at"])
                elif event["level"] in ("INFO", "WARNING", "CRITICAL"):
                    if right.button("Resolve", key=f"resolve_{event['id']}"):
                        api(f"/alerts/{event['id']}/resolve", {})
                        st.rerun()

if live.open:
    with live:
        live_view(first["items"])

if streams.open:
    with streams:
        stream_dashboard()

if lab.open:
    with lab:
        playground()

if generalization.open:
    with generalization:
        benchmark(latest)
