import datetime
import altair as alt
import pandas as pd
import streamlit as st

def render_gantt_tab(conn, proj_df):
    st.subheader("📅 Project & Crew Gantt Timeline — Portfolio Schedule & Resource Overlap")
    # Re-read projects fresh from SQLite so newly saved start_date / end_date appear immediately
    proj_df = pd.read_sql_query("SELECT * FROM projects ORDER BY project_name", conn)
    if proj_df.empty:
        st.warning("Create a Project in the Projects tab first.")
        return

    today = datetime.date.today()

    act_df = pd.read_sql_query("""
        SELECT d.project AS Project, d.department AS Segment,
               MIN(d.date_worked) AS First_Date, MAX(d.date_worked) AS Last_Date,
               SUM(d.hours) AS Actual_Hrs, COUNT(DISTINCT d.employee_name) AS Crew_Count
        FROM data_sheet d
        LEFT JOIN employees e ON d.employee_name = e.name
        WHERE COALESCE(e.position, 'Qualified') NOT IN ('Draft', 'Admin')
        GROUP BY d.project, d.department
    """, conn)
    latest_crew_df = pd.read_sql_query("""
        SELECT d.employee_name AS Employee, d.project AS Project, d.department AS Segment, d.date_worked AS Last_Worked
        FROM data_sheet d
        JOIN (
            SELECT employee_name, MAX(date_worked) AS max_dt
            FROM data_sheet
            GROUP BY employee_name
        ) latest ON d.employee_name = latest.employee_name AND d.date_worked = latest.max_dt
        LEFT JOIN employees e ON d.employee_name = e.name
        WHERE COALESCE(e.position, 'Qualified') NOT IN ('Draft', 'Admin')
        GROUP BY d.employee_name
        ORDER BY d.project, d.employee_name
    """, conn)

    q_df = pd.read_sql_query("""
        SELECT project_name AS Project, mapped_seg AS Segment,
               SUM(quoted_hrs) AS Quoted_Hrs, MAX(curr_pct) AS Pct_Claimed
        FROM claim_items
        GROUP BY project_name, mapped_seg
    """, conn)

    c_view, c_proj, c_crew, c_sim = st.columns([1.8, 2.0, 1.4, 1.5])
    view_mode = c_view.radio("Timeline View", ["All Active Projects", "Single Project Stages"], horizontal=True, key="gantt_view")
    sel_proj = c_proj.selectbox(
        "Project (for Stage Drill-Down)",
        proj_df["project_name"].tolist(),
        disabled=(view_mode == "All Active Projects"),
        key="gantt_proj"
    )
    weekly_cap = c_crew.number_input("Weekly Crew Hrs / Job", min_value=40, max_value=1000, value=220, step=20, key="gantt_cap")
    with c_sim:
        st.write("")
        st.write("")
        add_sim = st.checkbox("Simulate New Tender", value=True, key="gantt_sim")

    sim_name, sim_start, sim_weeks, sim_crew = "BOX HILL APARTMENTS (TENDER)", today + datetime.timedelta(days=14), 10, 6
    if add_sim:
        with st.expander("🧪 Prospective Tender Simulator (Test Start Date & Overlap)", expanded=True):
            s1, s2, s3, s4 = st.columns([2.2, 1.8, 1.3, 1.3])
            sim_name = s1.text_input("Tender Name", value="BOX HILL APARTMENTS (TENDER)", key="sim_t_name")
            sim_start = s2.date_input("Proposed Start Date", value=today + datetime.timedelta(days=14), key="sim_t_start")
            sim_weeks = s3.slider("Duration (Weeks)", min_value=2, max_value=26, value=10, key="sim_t_wks")
            sim_crew = s4.slider("Est. Crew Size", min_value=2, max_value=20, value=6, key="sim_t_crew")

    def norm_pct(p):
        val = float(p) if pd.notna(p) else 0.0
        return val * 100.0 if 0 < val <= 1.0 else val

    if view_mode == "All Active Projects":
        rows = []
        for pname in proj_df["project_name"].tolist():
            p_act = act_df[act_df["Project"] == pname]
            p_q = q_df[q_df["Project"] == pname]
            cur_names = latest_crew_df[latest_crew_df["Project"] == pname]["Employee"].tolist()
            crew_list_str = ", ".join(cur_names) if cur_names else "None currently assigned"

            q_tot = float(p_q["Quoted_Hrs"].sum()) if not p_q.empty else 0.0
            a_tot = float(p_act["Actual_Hrs"].sum()) if not p_act.empty else 0.0
            crew_max = int(p_act["Crew_Count"].max()) if not p_act.empty else 4

            if q_tot > 0:
                p_q = p_q.copy()
                p_q["Pct_Norm"] = p_q["Pct_Claimed"].apply(norm_pct)
                earned = (p_q["Quoted_Hrs"] * (p_q["Pct_Norm"] / 100.0)).sum()
                pct_done = round((earned / q_tot) * 100.0, 1)
            else:
                pct_done = 0.0

            p_meta = proj_df[proj_df["project_name"] == pname].iloc[0]
            saved_start = p_meta.get("start_date") if "start_date" in p_meta.index else ""
            saved_end = p_meta.get("end_date") if "end_date" in p_meta.index else ""

            if saved_start and str(saved_start).strip():
                start_dt = pd.to_datetime(saved_start).date()
            else:
                start_dt = pd.to_datetime(p_act["First_Date"].min()).date() if not p_act.empty else today

            last_dt = pd.to_datetime(p_act["Last_Date"].max()).date() if not p_act.empty else start_dt
            proj_finish_hrs = (a_tot / (pct_done / 100.0)) if pct_done > 0 else q_tot
            rem_hrs = max(0.0, proj_finish_hrs - a_tot)
            rem_days = int(round((rem_hrs / max(weekly_cap, 40)) * 7))
            burn_end = max(last_dt, today + datetime.timedelta(days=rem_days)) if pct_done < 100 else last_dt

            if saved_end and str(saved_end).strip():
                planned_end = pd.to_datetime(saved_end).date()
                end_dt = planned_end if a_tot == 0 else max(planned_end, burn_end)
            else:
                end_dt = burn_end

            if end_dt <= start_dt:
                end_dt = start_dt + datetime.timedelta(days=7)

            if pct_done >= 95:
                status = "Finishing / Handover"
            elif q_tot > 0 and proj_finish_hrs > q_tot * 1.05:
                status = "Overrun Risk"
            else:
                status = "On Track"

            rows.append({
                "Task": pname,
                "Start": pd.to_datetime(start_dt),
                "End": pd.to_datetime(end_dt),
                "Status": status,
                "Pct_Complete": f"{pct_done:.0f}%",
                "Quoted_Hrs": round(q_tot, 1),
                "Actual_Hrs": round(a_tot, 1),
                "Crew": crew_max,
                "Crew_Names": crew_list_str,
                "Label": f"{pct_done:.0f}% ({crew_max} crew)"
            })
        if add_sim and sim_name.strip():
            sim_end = sim_start + datetime.timedelta(weeks=sim_weeks)
            rows.append({
                "Task": sim_name.strip(),
                "Start": pd.to_datetime(sim_start),
                "End": pd.to_datetime(sim_end),
                "Status": "Simulated Tender",
                "Pct_Complete": "0% (Planned)",
                "Quoted_Hrs": float(sim_weeks * sim_crew * 38),
                "Actual_Hrs": 0.0,
                "Crew": sim_crew,
                "Label": f"Planned ({sim_crew} crew)",
                "Crew_Names": f"TBD ({sim_crew} tradies needed)"
            })

        g_df = pd.DataFrame(rows).sort_values("Start")
        status_scale = alt.Scale(
            domain=["On Track", "Overrun Risk", "Finishing / Handover", "Simulated Tender"],
            range=["#1f77b4", "#FF2B2B", "#2CA02C", "#FF9800"]
        )

        base = alt.Chart(g_df).encode(
            y=alt.Y("Task:N", title=None, sort=g_df["Task"].tolist(), axis=alt.Axis(labelLimit=240)),
            tooltip=[
                alt.Tooltip("Task:N", title="Project"),
                alt.Tooltip("Status:N", title="Status"),
                alt.Tooltip("Start:T", title="Start Date", format="%d %b %Y"),
                alt.Tooltip("End:T", title="Forecast End", format="%d %b %Y"),
                alt.Tooltip("Pct_Complete:N", title="Progress"),
                alt.Tooltip("Quoted_Hrs:Q", title="Quoted Hrs"),
                alt.Tooltip("Actual_Hrs:Q", title="Actual Hrs"),
                alt.Tooltip("Crew:Q", title="Peak Crew"),
                alt.Tooltip("Crew_Names:N", title="Current Crew On Site")
            ]
        )

        bars = base.mark_bar(height=26, cornerRadius=4).encode(
            x=alt.X("Start:T", title="Timeline", axis=alt.Axis(format="%d %b")),
            x2="End:T",
            color=alt.Color("Status:N", scale=status_scale, legend=alt.Legend(orient="bottom", title=None))
        )

        labels = base.mark_text(align="left", dx=6, fontSize=11, fontWeight="bold", color="#222222").encode(
            x="End:T",
            text="Label:N"
        )

        today_rule = alt.Chart(pd.DataFrame({"Today": [pd.to_datetime(today)]})).mark_rule(
            color="#111111", strokeDash=[5, 4], strokeWidth=2
        ).encode(x="Today:T")

        chart_h = max(280, len(g_df) * 48)
        st.altair_chart((bars + labels + today_rule).properties(height=chart_h), use_container_width=True)
        st.markdown("**👷 Weekly Site Crew Demand Across Portfolio (Spots Labour Bottlenecks)**")
        min_d = g_df["Start"].min().date()
        max_d = g_df["End"].max().date()
        wk_rows = []
        cur = min_d - datetime.timedelta(days=min_d.weekday())
        while cur <= max_d:
            wk_end = cur + datetime.timedelta(days=6)
            active_jobs = g_df[(g_df["Start"].dt.date <= wk_end) & (g_df["End"].dt.date >= cur)]
            wk_rows.append({
                "Week": pd.to_datetime(cur),
                "Active_Crew": int(active_jobs["Crew"].sum()),
                "Active_Projects": len(active_jobs)
            })
            cur += datetime.timedelta(days=7)

        wk_df = pd.DataFrame(wk_rows)
        crew_chart = alt.Chart(wk_df).mark_bar(color="#0B3D91", cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
            x=alt.X("Week:T", title="Week Starting", axis=alt.Axis(format="%d %b")),
            y=alt.Y("Active_Crew:Q", title="Total Crew Required"),
            tooltip=[
                alt.Tooltip("Week:T", title="Week Of", format="%d %b %Y"),
                alt.Tooltip("Active_Crew:Q", title="Total Tradies Needed"),
                alt.Tooltip("Active_Projects:Q", title="Concurrent Sites")
            ]
        ) + today_rule
        st.altair_chart(crew_chart.properties(height=200), use_container_width=True)
        st.markdown("**👷‍♂️ Current Crew Deployment (Latest Site Worked per Employee)**")
        if not latest_crew_df.empty:
            st.dataframe(latest_crew_df, use_container_width=True, hide_index=True)
        else:
            st.info("No active site crew deployments recorded yet.")

    else:
        p_act = act_df[act_df["Project"] == sel_proj]
        p_q = q_df[q_df["Project"] == sel_proj]
        m_df = pd.merge(p_q, p_act, on=["Project", "Segment"], how="outer").fillna(0.0).sort_values("Segment")

        if m_df.empty:
            st.info("No segments or hours found for this project yet.")
            return

        p_meta = proj_df[proj_df["project_name"] == sel_proj].iloc[0]
        saved_start = p_meta.get("start_date") if "start_date" in p_meta.index else ""
        if saved_start and str(saved_start).strip():
            proj_start = pd.to_datetime(saved_start).date()
        else:
            valid_starts = p_act["First_Date"][p_act["First_Date"].notna()]
            proj_start = pd.to_datetime(valid_starts.min()).date() if not valid_starts.empty else today

        seg_rows = []
        cursor_dt = proj_start

        for _, r in m_df.iterrows():
            seg = r["Segment"]
            q_hrs = float(r["Quoted_Hrs"])
            a_hrs = float(r["Actual_Hrs"])
            pct = norm_pct(r["Pct_Claimed"])

            has_start = r["First_Date"] not in [0, 0.0, None, ""]
            s_start = pd.to_datetime(r["First_Date"]).date() if has_start else cursor_dt
            est_total = (a_hrs / (pct / 100.0)) if pct > 0 else max(q_hrs, a_hrs, 80.0)
            dur_days = max(7, int(round((est_total / max(weekly_cap * 0.5, 40)) * 7)))

            has_last = r["Last_Date"] not in [0, 0.0, None, ""]
            if has_last:
                last_worked = pd.to_datetime(r["Last_Date"]).date()
                rem_ratio = max(0.0, (100.0 - pct) / 100.0)
                s_end = last_worked + datetime.timedelta(days=int(round(dur_days * rem_ratio))) if pct < 100 else last_worked
            else:
                s_end = s_start + datetime.timedelta(days=dur_days)

            if s_end <= s_start:
                s_end = s_start + datetime.timedelta(days=5)

            if pct >= 100:
                st_label = "Completed"
            elif q_hrs > 0 and est_total > q_hrs * 1.05:
                st_label = "Blowout Risk"
            elif a_hrs > 0:
                st_label = "In Progress"
            else:
                st_label = "Upcoming"

            seg_rows.append({
                "Segment": seg,
                "Start": pd.to_datetime(s_start),
                "End": pd.to_datetime(s_end),
                "Status": st_label,
                "Quoted_Hrs": round(q_hrs, 1),
                "Actual_Hrs": round(a_hrs, 1),
                "Label": f"{pct:.0f}% ({a_hrs:.0f}/{q_hrs:.0f}h)"
            })
            cursor_dt = s_start + datetime.timedelta(days=7)

        s_df = pd.DataFrame(seg_rows)
        seg_scale = alt.Scale(
            domain=["Completed", "In Progress", "Blowout Risk", "Upcoming"],
            range=["#2CA02C", "#1f77b4", "#FF2B2B", "#B0BEC5"]
        )

        s_base = alt.Chart(s_df).encode(
            y=alt.Y("Segment:N", title="Segment", sort=s_df["Segment"].tolist()),
            tooltip=[
                alt.Tooltip("Segment:N", title="Segment"),
                alt.Tooltip("Status:N", title="Status"),
                alt.Tooltip("Start:T", title="Start", format="%d %b %Y"),
                alt.Tooltip("End:T", title="Forecast End", format="%d %b %Y"),
                alt.Tooltip("Quoted_Hrs:Q", title="Quoted Hrs"),
                alt.Tooltip("Actual_Hrs:Q", title="Actual Hrs")
            ]
        )
        s_bars = s_base.mark_bar(height=24, cornerRadius=4).encode(
            x=alt.X("Start:T", title="Stage Timeline", axis=alt.Axis(format="%d %b")),
            x2="End:T",
            color=alt.Color("Status:N", scale=seg_scale, legend=alt.Legend(orient="bottom", title=None))
        )
        s_txt = s_base.mark_text(align="left", dx=6, fontSize=11, fontWeight="bold", color="#222222").encode(
            x="End:T",
            text="Label:N"
        )
        today_rule = alt.Chart(pd.DataFrame({"Today": [pd.to_datetime(today)]})).mark_rule(
            color="#111111", strokeDash=[5, 4], strokeWidth=2
        ).encode(x="Today:T")

        st.altair_chart((s_bars + s_txt + today_rule).properties(height=max(260, len(s_df) * 42)), use_container_width=True)
