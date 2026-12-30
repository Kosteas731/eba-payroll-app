from calendar_engine import get_scheduled_day_override, render_calendar_manager
from site_checkin import check_role_access, get_pending_checkin_count, render_approvals_tab, render_mobile_checkin_tab
import datetime
import pandas as pd
import streamlit as st
from admin_tabs import render_admin_tabs
from payroll_engine import (
    FLOOR_OPTIONS,
    LEAVE_PROJECTS,
    calculate_timesheet_lines,
    get_tuesday_week_ending,
    init_db,
)
from reports_tab import render_reports_tab
from claims_tab import render_claims_tab
from director_tab import render_director_tab
from gantt_tab import render_gantt_tab

st.set_page_config(page_title="Payroll & Site Manager", layout="wide")
st.title("Payroll & Site Manager")
conn = init_db()

emp_df = pd.read_sql_query("SELECT * FROM employees ORDER BY name", conn)
proj_df = pd.read_sql_query("SELECT * FROM projects ORDER BY project_name", conn)
rates_row = pd.read_sql_query("SELECT * FROM allowance_rates WHERE id = 1", conn).iloc[0].to_dict()
cls_df = pd.read_sql_query("SELECT * FROM classifications", conn)
class_ratios = dict(zip(cls_df["classification"], cls_df["ratio"]))

vars_df = pd.read_sql_query("SELECT project_name, var_code FROM project_variations ORDER BY id", conn)
claim_segs_df = pd.read_sql_query("SELECT DISTINCT project_name, mapped_seg FROM claim_items WHERE mapped_seg IS NOT NULL AND mapped_seg != '' ORDER BY mapped_seg", conn)

def safe_float(val, default):
    try:
        return float(val) if val is not None and str(val).strip() != "" else default
    except (ValueError, TypeError):
        return default

projects_lookup = {}
for _, r in proj_df.iterrows():
    pname = r["project_name"]
    segs = [r[f"seg{i}"] for i in range(1, 9) if f"seg{i}" in r and r[f"seg{i}"]]
    p_vars = vars_df[vars_df["project_name"] == pname]["var_code"].tolist()
    c_segs = claim_segs_df[claim_segs_df["project_name"] == pname]["mapped_seg"].tolist()
    # Combine manual segments, registered variations, and uploaded quote/claim segments without duplicates
    merged_segs = list(dict.fromkeys(segs + p_vars + c_segs))
    projects_lookup[pname] = {
        "site_rate": safe_float(r.get("site_rate"), 0.0),
        "travel_rate": safe_float(r.get("travel_rate"), 35.0),
        "meal_rate": safe_float(r.get("meal_rate"), 25.0),
        "meal_trigger_hrs": safe_float(r.get("meal_trigger_hrs"), 9.5),
        "segments": merged_segs
    }

role, locked_user = check_role_access(conn, emp_df)
if role == "crew":
    render_mobile_checkin_tab(conn, emp_df, projects_lookup, locked_emp=locked_user)
    st.stop()

tab_chk, tab_app, tab_ts, tab_piv, tab_dir, tab_gnt, tab_clm, tab_emp, tab_proj, tab_rates = st.tabs([
    "📱 Site Check-In", "✅ Approvals", "Daily Timesheet", "Pivot Reports", "Director Dashboard", "Project Gantt", "Quotes & Claims", "Employees", "Projects", "Allowance Rates"
])

with tab_gnt:
    render_gantt_tab(conn, proj_df)

with tab_chk:
    render_mobile_checkin_tab(conn, emp_df, projects_lookup)

with tab_app:
    render_approvals_tab(conn, emp_df, projects_lookup, rates_row, class_ratios)

with tab_ts:
    if st.session_state.pop("clear_ts", False):
        for i in range(1, 10):
            st.session_state[f"hrs_{i}"] = 0.0
            st.session_state[f"floor_{i}"] = "None"
        for b in range(1, 4):
            st.session_state[f"proj_block_{b}"] = "None"

    if "ts_saved_msg" in st.session_state:
        st.success(st.session_state.pop("ts_saved_msg"))

    if emp_df.empty or proj_df.empty:
        st.warning("Add at least one Employee and one Project first!")
    else:
        if "work_date" not in st.session_state:
            st.session_state.work_date = datetime.date.today() - datetime.timedelta(days=1)

        h1, h2, h3, h4, h5 = st.columns([3, 2, 1, 1, 2])
        with h1:
            selected_emp = st.selectbox("Employee", emp_df["name"].tolist())
        with h2:
            st.session_state.work_date = st.date_input("Date Worked", value=st.session_state.work_date)
        with h3:
            st.write("")
            st.write("")
            if st.button("Prev Day"):
                st.session_state.work_date -= datetime.timedelta(days=1)
                st.rerun()
        with h4:
            st.write("")
            st.write("")
            if st.button("Next Day"):
                st.session_state.work_date += datetime.timedelta(days=1)
                st.rerun()
        with h5:
            wk_end = get_tuesday_week_ending(st.session_state.work_date)
            st.info(f"**{st.session_state.work_date.strftime('%A')}**\n\nWeek Ending (Tue): **{wk_end.strftime('%d/%m/%Y')}**")

        st.divider()
        all_project_choices = ["None"] + list(projects_lookup.keys()) + LEAVE_PROJECTS
        active_lines = []
        running_total_hrs = 0.0

        for block in range(1, 4):
            with st.container(border=True):
                proj_choice = st.selectbox(f"Project {block}", all_project_choices, key=f"proj_block_{block}")
                if proj_choice in projects_lookup:
                    dept_choices = projects_lookup[proj_choice]["segments"] or ["General"]
                elif proj_choice in LEAVE_PROJECTS:
                    dept_choices = [proj_choice]
                else:
                    dept_choices = [""]

                for sub in range(1, 4):
                    line_num = (block - 1) * 3 + sub
                    c_dept, c_hrs, c_site, c_floor = st.columns([2, 2, 1, 2])
                    with c_dept:
                        dept_val = st.selectbox(f"Line {line_num} Dept/Seg", dept_choices, key=f"dept_{line_num}", disabled=(proj_choice == "None"))
                    with c_hrs:
                        hrs_val = st.number_input(f"Hours (Amount{line_num})", min_value=0.0, max_value=24.0, step=0.25, key=f"hrs_{line_num}", disabled=(proj_choice == "None"))
                    with c_site:
                        st.write("")
                        st.write("")
                        is_factory = st.checkbox("Factory", value=False, key=f"fac_{line_num}", disabled=(proj_choice == "None"))
                        site_val = not is_factory
                    with c_floor:
                        floor_val = st.selectbox("Floor Height", FLOOR_OPTIONS, key=f"floor_{line_num}", disabled=(proj_choice == "None" or is_factory))

                    if proj_choice != "None" and hrs_val > 0:
                        running_total_hrs += hrs_val
                        active_lines.append({"project": proj_choice, "department": dept_val, "hours": hrs_val, "is_site": site_val, "floor": floor_val})
        st.metric("Total Hours Entered", f"{round(running_total_hrs, 2)} hrs")
        emp_record = emp_df[emp_df["name"] == selected_emp].iloc[0].to_dict()
        preview_rows = calculate_timesheet_lines(emp_record, st.session_state.work_date, active_lines, projects_lookup, rates_row, class_ratios) if active_lines else []

        edited_preview_df = pd.DataFrame()
        if preview_rows:
            st.subheader("Live CarClass Breakdown Preview (Editable for One-Off EBA Overrides)")
            st.caption("Tip: Click any cell below (e.g., set Ord Hours & RDO Accrual to 0 and Double Time to 8 for RDO work) before submitting.")
            edited_preview_df = st.data_editor(
                pd.DataFrame(preview_rows),
                use_container_width=True,
                hide_index=True,
                disabled=["line_no", "employee_name", "date_worked", "week_ending"],
                key="ts_preview_editor"
            )

        b_rep, b1, b2, b3 = st.columns([2.2, 1.8, 1.8, 1.8])
        with b_rep:
            rep_choice = st.selectbox(
                "Repeat Shift Across Weekdays",
                [
                    "1 Day (Selected Date Only)",
                    "3 Business Days (+2 Weekdays)",
                    "4 Business Days (+3 Weekdays)",
                    "5 Business Days (Full Wed–Tue Week)",
                ],
                key="ts_rep_choice"
            )
        with b1:
            st.write("")
            st.write("")
            if st.button("Submit to Data_Sheet", type="primary", disabled=edited_preview_df.empty):
                target_days = int(rep_choice.split()[0])
                dates_to_run = []
                cur_dt = st.session_state.work_date
                while len(dates_to_run) < target_days and cur_dt <= wk_end:
                    if cur_dt.weekday() < 5:  # Mon-Fri only
                        dates_to_run.append(cur_dt)
                    cur_dt += datetime.timedelta(days=1)

                orig_df = pd.DataFrame(preview_rows)
                is_manual_override = not edited_preview_df.equals(orig_df)

                saved_summary = []
                skipped_dates = []
                for run_dt in dates_to_run:
                    d_str = run_dt.strftime("%Y-%m-%d")
                    existing = pd.read_sql_query(
                        "SELECT COUNT(*) AS cnt FROM data_sheet WHERE employee_name=? AND date_worked=?",
                        conn, params=(selected_emp, d_str)
                    ).iloc[0]["cnt"]
                    if existing > 0:
                        skipped_dates.append(run_dt.strftime("%a %d/%m"))
                        continue

                    if is_manual_override:
                        day_rows = edited_preview_df.to_dict(orient="records")
                        new_wk_end = get_tuesday_week_ending(run_dt).strftime("%Y-%m-%d")
                        for r in day_rows:
                            r["date_worked"] = d_str
                            r["week_ending"] = new_wk_end
                        day_tag = f"{run_dt.strftime('%a %d/%m')} [Manual Override]"
                    else:
                        override = get_scheduled_day_override(conn, selected_emp, run_dt)
                        if override:
                            ov_type, ov_note = override
                            std_hrs = sum(x["hours"] for x in active_lines)
                            ov_hrs = 7.2 if "rdo" in ov_type.lower() else min(std_hrs, 8.0)
                            lines_for_day = [{
                                "project": ov_type,
                                "department": ov_type,
                                "hours": ov_hrs,
                                "is_site": active_lines[0]["is_site"],
                                "floor": "None",
                            }]
                            day_tag = f"{run_dt.strftime('%a %d/%m')} [{ov_type}]"
                        else:
                            lines_for_day = active_lines
                            day_tag = f"{run_dt.strftime('%a %d/%m')} [Work]"

                        day_rows = calculate_timesheet_lines(
                            emp_record, run_dt, lines_for_day, projects_lookup, rates_row, class_ratios
                        )

                    for row_dict in day_rows:
                        cols = ", ".join(row_dict.keys())
                        placeholders = ", ".join(["?"] * len(row_dict))
                        conn.execute(f"INSERT INTO data_sheet ({cols}) VALUES ({placeholders})", list(row_dict.values()))
                    saved_summary.append(day_tag)

                conn.commit()
                st.cache_data.clear()
                st.session_state["clear_ts"] = True
                msg = f"Saved {selected_emp}: {', '.join(saved_summary)}."
                if skipped_dates:
                    msg += f" (Skipped existing entries on: {', '.join(skipped_dates)})"
                st.session_state["ts_saved_msg"] = msg
                st.rerun()

        with b2:
            st.write("")
            st.write("")
            if st.button("Clear Lines (Keep Name & Date)"):
                st.session_state["clear_ts"] = True
                st.rerun()
        with b3:
            st.write("")
            st.write("")
            if st.button("Delete Day Entries"):
                date_str = st.session_state.work_date.strftime("%Y-%m-%d")
                cur = conn.execute("DELETE FROM data_sheet WHERE employee_name=? AND date_worked=?", (selected_emp, date_str))
                conn.commit()
                st.info(f"Deleted {cur.rowcount} entry(s).")
                st.rerun()

        st.divider()
        st.subheader("Recent Data_Sheet Records (Last 20)")
        ds_df = pd.read_sql_query("SELECT * FROM data_sheet ORDER BY id DESC LIMIT 20", conn)
        st.dataframe(ds_df, use_container_width=True)

with tab_piv:
    render_reports_tab(conn)
with tab_dir:
    render_director_tab(conn, proj_df)
with tab_clm:
    render_claims_tab(conn, proj_df)
with tab_rates:
    render_calendar_manager(conn, emp_df)
with tab_emp:
    st.subheader("🔐 Crew Site Check-In PINs (Mobile Access)")
    st.caption("Assign a unique 4-digit PIN to each employee so they can sign in to their Site Check-In screen on site.")

    pin_df = pd.read_sql_query(
        "SELECT name AS Employee, position AS Role, COALESCE(pin_code, '1234') AS Site_PIN FROM employees ORDER BY name",
        conn
    )
    edited_pins = st.data_editor(
        pin_df,
        use_container_width=True,
        hide_index=True,
        disabled=["Employee", "Role"],
        key="emp_pin_editor"
    )
    if st.button("💾 Save Employee PINs", key="save_emp_pins"):
        for _, r in edited_pins.iterrows():
            clean_pin = str(r["Site_PIN"]).strip() or "1234"
            conn.execute("UPDATE employees SET pin_code = ? WHERE name = ?", (clean_pin, r["Employee"]))
        conn.commit()
        st.success("Updated employee Site Check-In PINs!")
        st.rerun()

render_admin_tabs(conn, tab_emp, tab_proj, tab_rates, emp_df, proj_df, rates_row)

