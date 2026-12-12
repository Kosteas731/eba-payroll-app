
import datetime
import pandas as pd
import streamlit as st
from admin_tabs import render_admin_tabs
from reports_tab import render_reports_tab

from payroll_engine import (
    FLOOR_OPTIONS,
    LEAVE_PROJECTS,
    calculate_timesheet_lines,
    get_tuesday_week_ending,
    init_db,
)

st.set_page_config(page_title="Payroll & Site Manager", layout="wide")
if "authenticated" not in st.session_state:
    st.session_state.authenticated = False
if not st.session_state.authenticated:
    pwd = st.text_input("Enter App Password", type="password")
    if st.button("Login") and pwd == "Docklands2026":
        st.session_state.authenticated = True
        st.rerun()
    st.stop()

st.title("Payroll & Site Manager")
conn = init_db()

emp_df = pd.read_sql_query("SELECT * FROM employees ORDER BY name", conn)
proj_df = pd.read_sql_query("SELECT * FROM projects ORDER BY project_name", conn)
rates_row = pd.read_sql_query("SELECT * FROM allowance_rates WHERE id = 1", conn).iloc[0].to_dict()
cls_df = pd.read_sql_query("SELECT * FROM classifications", conn)
class_ratios = dict(zip(cls_df["classification"], cls_df["ratio"]))

vars_df = pd.read_sql_query("SELECT project_name, var_code FROM project_variations ORDER BY id", conn)
projects_lookup = {}
for _, r in proj_df.iterrows():
    segs = [r[f"seg{i}"] for i in range(1, 9) if r[f"seg{i}"]]
    p_vars = vars_df[vars_df["project_name"] == r["project_name"]]["var_code"].tolist()
    projects_lookup[r["project_name"]] = {
        "site_rate": float(r["site_rate"]),
        "travel_rate": float(r.get("travel_rate") or 35.0),
        "meal_rate": float(r.get("meal_rate") or 25.0),
        "meal_trigger_hrs": float(r["meal_trigger_hrs"]) if r.get("meal_trigger_hrs") is not None else 9.5,
        "segments": segs + p_vars
    }


tab_ts, tab_piv, tab_emp, tab_proj, tab_rates = st.tabs([
    "Daily Timesheet", "Pivot Reports", "Employees", "Projects", "Allowance Rates"
])

with tab_ts:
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
                        site_val = st.checkbox("Site", value=(proj_choice not in ["None"] + LEAVE_PROJECTS), key=f"site_{line_num}", disabled=(proj_choice == "None"))
                    with c_floor:
                        floor_val = st.selectbox("Floor Height", FLOOR_OPTIONS, key=f"floor_{line_num}", disabled=(proj_choice == "None" or not site_val))

                    if proj_choice != "None" and hrs_val > 0:
                        running_total_hrs += hrs_val
                        active_lines.append({"project": proj_choice, "department": dept_val, "hours": hrs_val, "is_site": site_val, "floor": floor_val})

        st.metric("Total Hours Entered", f"{round(running_total_hrs, 2)} hrs")
        emp_record = emp_df[emp_df["name"] == selected_emp].iloc[0].to_dict()
        preview_rows = calculate_timesheet_lines(emp_record, st.session_state.work_date, active_lines, projects_lookup, rates_row, class_ratios) if active_lines else []

        if preview_rows:
            st.subheader("Live CarClass Breakdown Preview")
            st.dataframe(pd.DataFrame(preview_rows), use_container_width=True)

        b1, b2, b3 = st.columns([2, 2, 2])
        with b1:
            if st.button("Submit to Data_Sheet", type="primary", disabled=(not preview_rows)):
                for row_dict in preview_rows:
                    cols = ", ".join(row_dict.keys())
                    placeholders = ", ".join(["?"] * len(row_dict))
                    conn.execute(f"INSERT INTO data_sheet ({cols}) VALUES ({placeholders})", list(row_dict.values()))
                conn.commit()
                st.success(f"Saved {len(preview_rows)} line(s)!")
                st.rerun()
        with b2:
            if st.button("Clear Lines (Keep Name & Date)"):
                for i in range(1, 10):
                    st.session_state[f"hrs_{i}"] = 0.0
                    st.session_state[f"floor_{i}"] = "None"
                for b in range(1, 4):
                    st.session_state[f"proj_block_{b}"] = "None"
                st.rerun()
        with b3:
            if st.button("Delete Day Entries"):
                date_str = st.session_state.work_date.strftime("%Y-%m-%d")
                cur = conn.execute("DELETE FROM data_sheet WHERE employee_name=? AND date_worked=?", (selected_emp, date_str))
                conn.commit()
                st.info(f"Deleted {cur.rowcount} entry(s).")
                st.rerun()

        st.divider()
        st.subheader("Saved Data_Sheet Records (payroll.db)")
        ds_df = pd.read_sql_query("SELECT * FROM data_sheet ORDER BY id DESC", conn)
        st.dataframe(ds_df, use_container_width=True)
        if not ds_df.empty:
            st.download_button("Download Data_Sheet as CSV", data=ds_df.to_csv(index=False).encode("utf-8"), file_name="data_sheet_export.csv", mime="text/csv")

render_admin_tabs(conn, tab_emp, tab_proj, tab_rates, emp_df, proj_df, rates_row)
with tab_piv:
    render_reports_tab(conn)

