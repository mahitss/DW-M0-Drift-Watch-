"""Read-only interpretation of a single stored DriftWatch incident report."""


def analyze_incident(report):
    """Rank flagged distributions by JS bits, never by mixed KS and chi-square units."""
    run, features = report["run"], report["features"]
    if report["alert"]["run_id"] != run["id"]:
        raise ValueError("Incident report contains mismatched run IDs")
    decision, risk = run["decision"], run["risk"]
    reasons = set(decision["reasons"])
    flagged = [f for f in features if f["drift"] is True]
    ranked = sorted((f for f in flagged if f["js"] is not None),
                    key=lambda f: (-f["js"], f["name"]))
    total = sum(f["js"] for f in ranked)
    contributions = [dict(f, share=f["js"]/total if total else None) for f in ranked]
    effects = []
    if risk["status"] == "AVAILABLE" and risk["probability"] is not None:
        effects = sorted(risk["attributions"].items(), key=lambda item: (-abs(item[1]), item[0]))

    untested = sum(f["drift"] is None for f in features)
    actions = []
    if "quality" in reasons:
        actions.append("Check nulls, parsing and range violations at the source. Correct invalid rows "
                       "and replay the batch before interpreting drift.")
    if untested or decision["level"] == "INSUFFICIENT_EVIDENCE" or run["status"] in {
            "PARTIAL", "INSUFFICIENT_EVIDENCE"}:
        actions.append("Check observed counts on both sides. Collect a complete window and verify "
                       "anomaly scoring coverage before ruling out drift.")
    if "performance" in reasons:
        actions.append("Verify label alignment and compare residuals by time and segment against "
                       "the baseline. Check whether errors concentrate in shifted features.")
    if flagged or "drift" in reasons:
        numeric = next((f for f in ranked if f["test"] == "ks"), None)
        if numeric and numeric.get("reference_std") == 0:
            actions.append("The leading numeric reference was constant. Check for a stuck sensor "
                           "or a default value before treating variation as a production change.")
        elif (numeric and numeric.get("reference_std") and numeric.get("current_mean") is not None
              and numeric.get("reference_mean") is not None):
            delta = (numeric["current_mean"] - numeric["reference_mean"]) / numeric["reference_std"]
            check = ("Verify units and offsets in the ingestion pipeline." if abs(delta) >= 1 else
                     "Inspect tails, spread and segment mix even if the mean changed little.")
            actions.append(f"The leading numeric mean moved {delta:+.2f} reference standard deviations. "
                           + check)
        elif any(f["test"] == "ks" for f in flagged):
            actions.append("Compare units, scaling and quantiles for the flagged numeric features.")
        if any(f["test"] == "chi_square" for f in flagged):
            actions.append("Compare category frequencies and check for new codes or mapping changes.")
        if not flagged:
            actions.append("Retrieve the original batch and reference to reproduce the drift decision.")
    if any(f.get("sparse_expected") for f in flagged):
        actions.append("Sparse expected counts weaken the chi-square approximation. "
                       "Gather more observations before relying on that result.")
    if "anomalies" in reasons:
        actions.append("Inspect outlier rows in the source batch for duplicates, sensor spikes "
                       "and unexpected combinations. Compare scored rows with total rows.")
    if "risk" in reasons:
        actions.append("Check the next labeled window against the failure policy. "
                       "Do not retrain on an experimental risk estimate alone.")
    if decision["level"] == "RECOVERY":
        actions.append("Verify the next window stays clear before closing the investigation.")
    if not actions:
        actions.append("No active signal requires intervention. Continue monitoring the next window.")
    return dict(contributions=contributions, effects=effects, actions=actions,
                flagged=len(flagged), untested=untested)
