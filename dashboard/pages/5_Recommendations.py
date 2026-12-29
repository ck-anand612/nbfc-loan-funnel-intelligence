"""Page 5: Evidence-Gated Product Recommendations (Phase 5 MVP)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard.data_access import load_recommendations


def _clean_terms(text: str) -> str:
    """Use consistent dashboard terms ('decided applications', 'time to disbursal')."""
    out = text.replace("mature applications", "decided applications")
    out = out.replace("mature apps", "decided applications")
    out = out.replace("mature ", "decided ")
    out = out.replace("disbursed-loan median TAT", "median time to disbursal")
    out = out.replace("disbursed median TAT", "median time to disbursal")
    out = out.replace("turnaround time", "time to disbursal")
    out = out.replace("TAT", "time to disbursal")
    return out


st.header("Recommendations")
st.caption(
    "Candidate product fixes triggered only when observed data crosses configured thresholds. "
    "This page always reflects the full dataset, so sidebar filters are hidden here."
)

payload = load_recommendations(st.session_state["dash_cache_key"])

st.warning(f"**{payload['overlap_warning']}**", icon="⚠️")
st.info(f"**Note:** {payload['addressable_disclaimer']}", icon="ℹ️")

recs = payload.get("recommendations", [])
if not recs:
    st.success(payload.get("empty_state_message", "No configured thresholds were breached."))
    st.stop()

# 1. Compact summary table (fits cleanly without cutting off columns)
st.subheader("Summary table (ranked by addressable applications)")
summary_rows = []
for r in recs:
    pct_val = r.get("addressable_pct_of_channel_mature")
    ch_pct_str = f"{pct_val * 100:.1f}%" if pct_val is not None and not pd.isna(pct_val) else "—"
    summary_rows.append(
        {
            "Rank": r["rank"],
            "Problem": _clean_terms(r["problem"]),
            "Addressable": f"{int(r['addressable_applications']):,}",
            "Total lost": f"{int(r['total_applications_lost']):,}",
            "% of channel decided": ch_pct_str,
        }
    )

st.dataframe(
    pd.DataFrame(summary_rows),
    hide_index=True,
    use_container_width=True,
)

st.divider()

# 2. One full-text card per recommendation so nothing is truncated
st.subheader("Detailed recommendation cards")
for r in recs:
    pct_val = r.get("addressable_pct_of_channel_mature")
    pct_badge = (
        f"  |  **% of channel decided apps:** {pct_val * 100:.1f}%"
        if pct_val is not None and not pd.isna(pct_val)
        else ""
    )
    with st.container(border=True):
        st.markdown(f"### #{r['rank']} — {_clean_terms(r['problem'])}")
        st.markdown(
            f"**Addressable applications:** {int(r['addressable_applications']):,}  |  "
            f"**Total applications lost:** {int(r['total_applications_lost']):,}{pct_badge}"
        )
        st.markdown(f"**Evidence:** {_clean_terms(r['evidence'])}")
        st.markdown(
            f"**Targeted reasons:** {', '.join(r.get('addressable_reason_labels', []))}"
        )
        st.markdown(f"**Why only these:** {_clean_terms(r['addressable_explanation'])}")
        st.markdown(f"**Overlap note:** {_clean_terms(r['overlap_note'])}")
        st.markdown(f"**Product fix:** {_clean_terms(r['product_fix'])}")
        st.markdown(f"**Target metric:** {_clean_terms(r['target_metric'])}")
        st.markdown(f"**Guardrail:** {_clean_terms(r['guardrail'])}")
        st.markdown(f"**Pilot plan:** {_clean_terms(r['pilot_plan'])}")
        st.caption(f"Status: {r['status']}")
