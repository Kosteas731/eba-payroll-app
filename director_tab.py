import datetime
import altair as alt
import pandas as pd
import streamlit as st

def render_director_tab(conn, proj_df):
    st.subheader("Director Executive Dashboard — Portfolio & Project Margin Radar")
    if proj_df.empty:
        st.warning("Create a Project in the Projects tab first.")
        return

    c_mode, c_proj, c_date, c_rate = st.columns([2.2, 2.0, 1.4, 1.2])
    view_scope = c_mode.radio(
        "Dashboard View",
        ["All Projects Win/Loss", "Single Project Radar"],
        horizontal=True,
        key="dir_scope"
    )
    sel_proj = c_proj.selectbox(
        "Project (Single Radar)",
        proj_df["project_name"].tolist(),
        disabled=(view_scope == "All Projects Win/Loss"),
        key="dir_proj"
    )
    claim_date = c_date.date_input("Claim Cutoff Date", value=datetime.date.today(), key="dir_claim_dt")
    hr_cost = c_rate.number_input("Labour Rate ($/hr)", min_value=10.0, value=100.0, step=5.0, key="dir_hr_cost")

    claim_str = claim_date.strftime("%Y-%m-%d")

    def norm_pct(p):
        val = float(p) if pd.notna(p) else 0.0
        return val * 100.0 if 0 < val <= 1.0 else val

    def build_project_forecast(pname):
        q_raw = pd.read_sql_query("""
            SELECT mapped_seg AS Segment, COALESCE(work_type, 'Site') AS Work_Type,
                   SUM(quoted_hrs) AS Quoted_Hrs, MAX(curr_pct) AS Pct_Claimed
            FROM claim_items WHERE project_name=?
            GROUP BY mapped_seg, COALESCE(work_type, 'Site')
        """, conn, params=(pname,))

        a_raw = pd.read_sql_query("""
            SELECT d.department AS Segment, d.genre AS Work_Type, d.date_worked, SUM(d.hours) AS Actual_Hrs
            FROM data_sheet d
            LEFT JOIN employees e ON d.employee_name = e.name
            WHERE d.project = ? AND d.date_worked <= ?
              AND COALESCE(e.position, 'Qualified') NOT IN ('Draft', 'Admin')
            GROUP BY d.department, d.genre, d.date_worked
        """, conn, params=(pname, claim_str))

        def calc_side(wtype):
            q_sub = q_raw[q_raw["Work_Type"] == wtype][["Segment", "Quoted_Hrs", "Pct_Claimed"]]
            a_sub = a_raw[a_raw["Work_Type"] == wtype].groupby("Segment", as_index=False)["Actual_Hrs"].sum()
            df_m = pd.merge(q_sub, a_sub, on="Segment", how="outer").fillna(0.0).sort_values("Segment")

            df_m["Stage_Pct"] = df_m["Pct_Claimed"].apply(norm_pct)
            df_m["Earned_Hrs"] = (df_m["Quoted_Hrs"] * (df_m["Stage_Pct"] / 100.0)).round(1)
            df_m["Projected_Finish"] = df_m.apply(
                lambda r: round(r["Actual_Hrs"] / (r["Stage_Pct"] / 100.0), 1) if r["Stage_Pct"] > 0 else r["Actual_Hrs"],
                axis=1
            )
            df_m["Base_Projected"] = df_m.apply(
                lambda r: min(r["Projected_Finish"], r["Quoted_Hrs"]) if r["Quoted_Hrs"] > 0 else r["Projected_Finish"],
                axis=1
            )
            df_m["LOSS_Overrun"] = df_m.apply(
                lambda r: round(max(0.0, r["Projected_Finish"] - r["Quoted_Hrs"]), 1) if r["Quoted_Hrs"] > 0 else 0.0,
                axis=1
            )
            df_m["WIN_Savings"] = df_m.apply(
                lambda r: round(max(0.0, r["Quoted_Hrs"] - r["Projected_Finish"]), 1)
                if (r["Quoted_Hrs"] > 0 and r["Stage_Pct"] > 0 and r["Actual_Hrs"] > 0)
                else 0.0,
                axis=1
            )
            df_m["Peak_Hrs"] = df_m[["Actual_Hrs", "Projected_Finish", "Quoted_Hrs"]].max(axis=1)
            df_m["Bullet_Max"] = df_m[["Actual_Hrs", "Quoted_Hrs", "Earned_Hrs"]].max(axis=1)
            df_m["Stage_Label"] = df_m["Stage_Pct"].apply(lambda p: f"{p:.0f}%" if p > 0 else "0%")
            return df_m

        return calc_side("Site"), calc_side("Factory"), q_raw, a_raw

    # =========================================================================
    # VIEW 1: ALL PROJECTS PORTFOLIO WIN/LOSS SCORECARD
    # =========================================================================
    if view_scope == "All Projects Win/Loss":
        port_rows = []
        for pname in proj_df["project_name"].tolist():
            s_df, f_df, _, _ = build_project_forecast(pname)
            comb = pd.concat([s_df, f_df], ignore_index=True)
            if comb.empty:
                continue

            q_hrs = float(comb["Quoted_Hrs"].sum())
            a_hrs = float(comb["Actual_Hrs"].sum())
            p_hrs = float(comb["Projected_Finish"].sum())
            win_hrs = float(comb["WIN_Savings"].sum())
            loss_hrs = float(comb["LOSS_Overrun"].sum())
            net_hrs = round(win_hrs - loss_hrs, 1)
            net_aud = round(net_hrs * hr_cost)

            bleeders = comb[comb["LOSS_Overrun"] > 0]["Segment"].tolist()
            bleed_str = ", ".join(bleeders) if bleeders else "None"

            port_rows.append({
                "Project": pname,
                "Quoted_Hrs": round(q_hrs, 1),
                "Actual_Hrs": round(a_hrs, 1),
                "Projected_Hrs": round(p_hrs, 1),
                "Net_Hrs": net_hrs,
                "Net_AUD": net_aud,
                "Outcome": "Net Gain" if net_aud >= 0 else "Net Loss",
                "Weighing_Segments": bleed_str,
                "Label": f"+${net_aud:,.0f}" if net_aud >= 0 else f"-${abs(net_aud):,.0f}"
            })

        if not port_rows:
            st.info("No project quote or actual hours found up to the selected Claim Date.")
            return

        p_summary = pd.DataFrame(port_rows).sort_values("Net_AUD", ascending=False)
        tot_net_aud = float(p_summary["Net_AUD"].sum())
        tot_net_hrs = float(p_summary["Net_Hrs"].sum())
        win_cnt = int((p_summary["Net_AUD"] >= 0).sum())
        loss_cnt = int((p_summary["Net_AUD"] < 0).sum())

        k1, k2, k3 = st.columns(3)
        k1.metric(
            "Company-Wide Net Labour Gain / Loss",
            f"+${tot_net_aud:,.0f}" if tot_net_aud >= 0 else f"-${abs(tot_net_aud):,.0f}",
            f"{tot_net_hrs:+.1f} net hrs vs quote"
        )
        k2.metric("Projects Beating Quote", f"{win_cnt} of {len(p_summary)}", "Positive net labour margin")
        k3.metric("Projects Losing Margin", f"{loss_cnt} of {len(p_summary)}", "Requires stage intervention", delta_color="inverse")

        st.markdown("**📊 Net Projected Labour Gain / Loss by Project ($ AUD)**")
        p_base = alt.Chart(p_summary).encode(
            y=alt.Y("Project:N", title=None, sort=p_summary["Project"].tolist(), axis=alt.Axis(labelLimit=240)),
            tooltip=[
                alt.Tooltip("Project:N", title="Project"),
                alt.Tooltip("Quoted_Hrs:Q", title="Quoted Hrs"),
                alt.Tooltip("Actual_Hrs:Q", title="Actual Hrs"),
                alt.Tooltip("Projected_Hrs:Q", title="Projected Finish Hrs"),
                alt.Tooltip("Net_Hrs:Q", title="Net Hrs Saved/Lost"),
                alt.Tooltip("Net_AUD:Q", title="Net Gain/Loss ($)", format="$,.0f"),
                alt.Tooltip("Weighing_Segments:N", title="Segments Weighing Down")
            ]
        )
        p_bars = p_base.mark_bar(height=28, cornerRadius=4).encode(
            x=alt.X("Net_AUD:Q", title="Net Projected Labour Variance ($ AUD)"),
            color=alt.Color(
                "Outcome:N",
                scale=alt.Scale(domain=["Net Gain", "Net Loss"], range=["#2CA02C", "#FF2B2B"]),
                legend=alt.Legend(orient="bottom", title=None)
            )
        )
        p_labels = p_base.mark_text(align="left", dx=6, fontWeight="bold", fontSize=12, color="#111111").encode(
            x=alt.X("Net_AUD:Q"),
            text="Label:N"
        )
        zero_rule = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color="#111111", strokeWidth=1.5).encode(x="x:Q")
        st.altair_chart((p_bars + p_labels + zero_rule).properties(height=max(240, len(p_summary) * 52)), use_container_width=True)

        st.markdown("**📋 Executive Portfolio Win/Loss Table**")
        st.dataframe(
            p_summary[["Project", "Quoted_Hrs", "Actual_Hrs", "Projected_Hrs", "Net_Hrs", "Net_AUD", "Weighing_Segments"]],
            use_container_width=True,
            hide_index=True,
            column_config={
                "Quoted_Hrs": st.column_config.NumberColumn("Quoted Hrs", format="%.1f"),
                "Actual_Hrs": st.column_config.NumberColumn("Actual Hrs", format="%.1f"),
                "Projected_Hrs": st.column_config.NumberColumn("Projected Finish", format="%.1f"),
                "Net_Hrs": st.column_config.NumberColumn("Net Hrs (+/-)", format="%+.1f"),
                "Net_AUD": st.column_config.NumberColumn("Net Gain/Loss ($)", format="$%,.0f"),
                "Weighing_Segments": st.column_config.TextColumn("Segments Weighing Down"),
            }
        )
        return
    # =========================================================================
    # VIEW 2: SINGLE PROJECT RADAR (CHART A, CHART B, BULLET CHART & S-CURVE)
    # =========================================================================
    c_s, c_f, c_sc, c_bul = st.columns([1, 1, 1, 1.3])
    show_site = c_s.checkbox("Site", value=True, key="dir_show_s")
    show_fac = c_f.checkbox("Factory", value=False, key="dir_show_f")
    show_curve = c_sc.checkbox("S-Curve", value=False, key="dir_show_sc")
    show_bullet = c_bul.checkbox("Bullet Chart", value=True, key="dir_show_bul")

    site_df, fac_df, q_raw, a_raw = build_project_forecast(sel_proj)
    if site_df.empty and fac_df.empty:
        st.info("No quote or trade hours recorded for this project up to the selected Claim Date.")
        return

    alerts = []
    total_est_loss = 0.0
    total_est_win = 0.0
    for label, df_chk in [("Site", site_df), ("Factory", fac_df)]:
        for _, r in df_chk.iterrows():
            if r["WIN_Savings"] > 0:
                total_est_win += round(r["WIN_Savings"] * hr_cost)
            if r["LOSS_Overrun"] > 0:
                loss_aud = round(r["LOSS_Overrun"] * hr_cost)
                total_est_loss += loss_aud
                alerts.append(
                    f"**{r['Segment']} ({label} @ {r['Stage_Label']})**: Projected **{r['Projected_Finish']} hrs** vs **{r['Quoted_Hrs']} quoted** (+{r['LOSS_Overrun']} hrs) → **Est. Loss ~${loss_aud:,.0f}**"
                )

    net_project_aud = total_est_win - total_est_loss
    if total_est_win > 0 or total_est_loss > 0:
        weighing_txt = (
            f"  \n⚠️ **Segments Weighing This Project Down (-${total_est_loss:,.0f}):**  " + "  |  ".join(alerts)
            if alerts else "  \n✅ **All active stages are currently beating quoted hours!**"
        )
        if net_project_aud >= 0:
            st.success(
                f"📈 **PROJECT FORECAST: NET LABOUR GAIN +${net_project_aud:,.0f}** "
                f"(Stage Savings +${total_est_win:,.0f} vs. Stage Overruns -${total_est_loss:,.0f} @ ${hr_cost:,.0f}/hr)"
                f"{weighing_txt}"
            )
        else:
            st.error(
                f"🚨 **PROJECT FORECAST: NET LABOUR LOSS -${abs(net_project_aud):,.0f}** "
                f"(Stage Overruns -${total_est_loss:,.0f} vs. Stage Savings +${total_est_win:,.0f} @ ${hr_cost:,.0f}/hr)"
                f"{weighing_txt}"
            )

    active_bars = [x for x in [("Site", site_df) if show_site else None, ("Factory", fac_df) if show_fac else None] if x]
    for label, df_b in active_bars:
        icon = "🏗️ Site" if label == "Site" else "🏭 Factory"
        if df_b.empty or (df_b["Quoted_Hrs"].sum() == 0 and df_b["Actual_Hrs"].sum() == 0):
            st.info(f"No {label} hours recorded yet.")
            continue

        g_left, g_right = st.columns(2)
        with g_left:
            st.markdown(f"**{icon} Chart A: Actual vs. Projected (Lime) vs. Quoted (Red) — % = Stage Complete**")
            long_a = df_b.melt(
                id_vars=["Segment", "Stage_Label", "Peak_Hrs"],
                value_vars=["Actual_Hrs", "Projected_Finish", "Quoted_Hrs"],
                var_name="Metric", value_name="Hours"
            )
            bars_a = alt.Chart(long_a).mark_bar().encode(
                x=alt.X("Segment:N", title=None, axis=alt.Axis(labelAngle=0)),
                xOffset=alt.XOffset("Metric:N", sort=["Actual_Hrs", "Projected_Finish", "Quoted_Hrs"]),
                y=alt.Y("Hours:Q", title="Hours"),
                color=alt.Color(
                    "Metric:N",
                    scale=alt.Scale(
                        domain=["Actual_Hrs", "Projected_Finish", "Quoted_Hrs"],
                        range=["#1f77b4", "#32CD32", "#FF2B2B"]
                    ),
                    legend=alt.Legend(orient="bottom", title=None)
                ),
                tooltip=["Segment", "Stage_Label", "Metric", "Hours"]
            )
            labels_a = alt.Chart(df_b).mark_text(dy=-8, fontWeight="bold", fontSize=12, color="#111111").encode(
                x=alt.X("Segment:N"),
                y=alt.Y("Peak_Hrs:Q"),
                text="Stage_Label:N"
            )
            st.altair_chart((bars_a + labels_a).properties(height=320), use_container_width=True)

        with g_right:
            st.markdown(f"**{icon} Chart B: Projected Base (Lime) + LOSS Cap (Red) / WIN Cap (Black)**")
            long_b = df_b.melt(
                id_vars=["Segment", "Stage_Label"],
                value_vars=["Base_Projected", "LOSS_Overrun", "WIN_Savings"],
                var_name="Category", value_name="Hours"
            )
            order_map = {"Base_Projected": 1, "LOSS_Overrun": 2, "WIN_Savings": 3}
            long_b["StackOrder"] = long_b["Category"].map(order_map)
            bars_b = alt.Chart(long_b).mark_bar().encode(
                x=alt.X("Segment:N", title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y("Hours:Q", title="Hours"),
                order=alt.Order("StackOrder:Q"),
                color=alt.Color(
                    "Category:N",
                    scale=alt.Scale(
                        domain=["Base_Projected", "LOSS_Overrun", "WIN_Savings"],
                        range=["#32CD32", "#FF2B2B", "#111111"]
                    ),
                    legend=alt.Legend(orient="bottom", title=None)
                ),
                tooltip=["Segment", "Stage_Label", "Category", "Hours"]
            )
            st.altair_chart(bars_b.properties(height=320), use_container_width=True)
            st.caption("⬜ **Grey Bar:** Quoted Budget Hrs &nbsp;&nbsp;|&nbsp;&nbsp; 🟦 **Dark Blue Bar:** Actual Hours Spent &nbsp;&nbsp;|&nbsp;&nbsp; 🟥 **Red Line:** Earned Target Hrs (Quoted × % Complete) &nbsp;&nbsp;|&nbsp;&nbsp; **%** = Stage Complete")

        if show_bullet:
            st.markdown(f"**{icon} Horizontal Bullet Radar: Quoted Budget (Grey) vs. Actual Spent (Dark Blue) vs. Earned Target (Red Marker)**")
            bullet_base = alt.Chart(df_b).encode(
                y=alt.Y("Segment:N", title=None, sort=df_b["Segment"].tolist()),
                tooltip=[
                    alt.Tooltip("Segment:N", title="Segment"),
                    alt.Tooltip("Stage_Label:N", title="% Complete"),
                    alt.Tooltip("Quoted_Hrs:Q", title="Quoted Budget (Grey)"),
                    alt.Tooltip("Actual_Hrs:Q", title="Actual Spent (Blue)"),
                    alt.Tooltip("Earned_Hrs:Q", title="Earned Target (Red Line)")
                ]
            )
            quoted_bar = bullet_base.mark_bar(size=26, color="#D9D9D9").encode(
                x=alt.X("Quoted_Hrs:Q", title="Hours")
            )
            actual_bar = bullet_base.mark_bar(size=12, color="#0B3D91").encode(
                x=alt.X("Actual_Hrs:Q")
            )
            earned_tick = bullet_base.mark_tick(size=30, thickness=3.5, color="#FF2B2B").encode(
                x=alt.X("Earned_Hrs:Q")
            )
            pct_text = bullet_base.mark_text(align="left", dx=8, fontSize=11, fontWeight="bold", color="#333333").encode(
                x=alt.X("Bullet_Max:Q"),
                text="Stage_Label:N"
            )
            chart_height = max(220, len(df_b) * 38)
            st.altair_chart(
                (quoted_bar + actual_bar + earned_tick + pct_text).properties(height=chart_height),
                use_container_width=True
            )

    if show_curve and not a_raw.empty:
        st.markdown(f"**📈 Cumulative Trade Hours Burn Curve (Up to {claim_date.strftime('%d/%m/%y')}) vs. Total Quoted Ceiling**")
        daily = a_raw.groupby("date_worked", as_index=False)["Actual_Hrs"].sum().sort_values("date_worked")
        daily["Cumulative_Actual_Hrs"] = daily["Actual_Hrs"].cumsum().round(2)
        daily["Total_Quoted_Ceiling"] = round(q_raw["Quoted_Hrs"].sum(), 2)
        st.line_chart(daily.set_index("date_worked")[["Cumulative_Actual_Hrs", "Total_Quoted_Ceiling"]])

