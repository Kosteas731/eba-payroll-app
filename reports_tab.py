from xero_sync import render_xero_api_panel
from payroll_diary import render_payroll_diary
import datetime
import sqlite3
import pandas as pd
import streamlit as st
from payroll_engine import get_tuesday_week_ending

XERO_COLS = [
    "hours", "ord_rdo_hrs", "overtime_1_5x", "double_time_2x",
    "site_allowance", "rdo_accrual", "rdo_pay_hrs", "sick_pay_hrs",
    "public_holiday_hrs", "holiday_pay_hrs", "cert_allowance",
    "dirt_allowance", "first_aid_allowance", "higher_qual_allowance",
    "travel_allowance", "meal_allowance", "height_allowance"
]

SHORT_LABELS = {
    "employee_name": "Employee Name", "genre": "Type", "emp_status": "Status", "date_worked": "Date",
    "hours": "Hours.", "ord_rdo_hrs": "ORD Hrs.", "overtime_1_5x": "Over 1.5.", "double_time_2x": "Dblex2",
    "site_allowance": "Site Allow.", "rdo_accrual": "RDO Acc.", "rdo_pay_hrs": "RDO.",
    "sick_pay_hrs": "Sick.", "public_holiday_hrs": "Pub Hol", "holiday_pay_hrs": "Hol Pay",
    "cert_allowance": "Cert all", "dirt_allowance": "Dirty wrk", "first_aid_allowance": "1st Aid Off",
    "higher_qual_allowance": "High qual", "travel_allowance": "Trav All",
    "meal_allowance": "Meal All", "height_allowance": "Hght All"
}

XERO_PAY_ITEM_MAP = [
    ("ord_rdo_hrs", "Ordinary Hours"),
    ("overtime_1_5x", "Overtime Hours x1.5"),
    ("double_time_2x", "Double Time"),
    ("public_holiday_hrs", "Public Holiday"),
    ("rdo_pay_hrs", "RDO"),
    ("holiday_pay_hrs", "Annual Leave"),
    ("sick_pay_hrs", "Personal/Carer's Leave"),
    ("cert_allowance", "Cert Allow"),
    ("dirt_allowance", "Dirt Allowance"),
    ("first_aid_allowance", "First Aid"),
    ("height_allowance", "Height Allowance"),
    ("higher_qual_allowance", "Higher Qualification"),
    ("meal_allowance", "Meal Allowance"),
    ("site_allowance", "Site Allowance"),
    ("travel_allowance", "Travel Allowance"),
    ("rdo_accrual", "RDO Accrual"),
]

@st.cache_data(ttl=15)
def load_all_datasheet():
    with sqlite3.connect("payroll.db") as c:
        return pd.read_sql_query("SELECT * FROM data_sheet", c)

def build_xero_payrun_export(fdf: pd.DataFrame, week_ending: str) -> pd.DataFrame:
    """Produces a clean, job-free Pre-Payroll Audit Trail & Xero/MYOB CSV."""
    pay_cols = [col for col, _ in XERO_PAY_ITEM_MAP]
    emp_totals = fdf.groupby("employee_name", as_index=False)[pay_cols].sum().round(2)

    wk_end_dt = pd.to_datetime(week_ending)
    wk_start_dt = wk_end_dt - datetime.timedelta(days=6)
    period_str = f"{wk_start_dt.strftime('%d/%m/%Y')} - {wk_end_dt.strftime('%d/%m/%Y')}"

    rows = []
    for _, r in emp_totals.sort_values("employee_name").iterrows():
        full_name = str(r["employee_name"]).strip()
        parts = full_name.split(" ", 1)
        first_name = parts[0]
        last_name = parts[1] if len(parts) > 1 else ""

        for src_col, xero_item in XERO_PAY_ITEM_MAP:
            units = round(float(r[src_col]), 2)
            if units > 0:
                rows.append({
                    "Employee Name": full_name,
                    "First Name": first_name,
                    "Last Name": last_name,
                    "Pay Period": period_str,
                    "Week Ending": wk_end_dt.strftime("%Y-%m-%d"),
                    "Pay Item": xero_item,
                    "Units": units,
                })
    return pd.DataFrame(rows)

def build_xero_pivot_with_subtotals(fdf: pd.DataFrame, hide_zero_cols: bool = True) -> pd.DataFrame:
    grouped = (
        fdf.groupby(["employee_name", "genre", "emp_status", "date_worked"], as_index=False)[XERO_COLS]
        .sum()
        .round(2)
    )
    grouped["date_worked"] = pd.to_datetime(grouped["date_worked"], errors="coerce").dt.strftime("%d/%m/%y").fillna(grouped["date_worked"])
    active_num_cols = [c for c in XERO_COLS if not hide_zero_cols or grouped[c].abs().sum() > 0]

    rows = []
    for emp, emp_grp in grouped.groupby("employee_name", sort=True):
        emp_first = True
        for g_type, type_grp in emp_grp.groupby("genre", sort=True):
            for i, (_, r) in enumerate(type_grp.iterrows()):
                row_dict = {
                    "employee_name": emp if emp_first else "",
                    "genre": g_type if i == 0 else "",
                    "emp_status": r["emp_status"] if i == 0 else "",
                    "date_worked": r["date_worked"],
                }
                emp_first = False
                for col in active_num_cols:
                    row_dict[col] = r[col]
                rows.append(row_dict)
            t_sub = {col: round(type_grp[col].sum(), 2) for col in active_num_cols}
            rows.append({"employee_name": "", "genre": f"{g_type} Total", "emp_status": "", "date_worked": "", **t_sub})

        sub = {col: round(emp_grp[col].sum(), 2) for col in active_num_cols}
        rows.append({"employee_name": f"{emp} Total", "genre": "", "emp_status": "", "date_worked": "", **sub})

    grand = {col: round(grouped[col].sum(), 2) for col in active_num_cols}
    rows.append({"employee_name": "Grand Total", "genre": "", "emp_status": "", "date_worked": "", **grand})
    return pd.DataFrame(rows).rename(columns=SHORT_LABELS)
def render_compact_xero_html(piv_df: pd.DataFrame) -> str:
    html = """
    <style>
      .xero-wrap { overflow-x: auto; max-height: 620px; border: 1px solid #548235; font-family: Calibri, Arial, sans-serif; font-size: 12px; }
      .xero-tbl { border-collapse: collapse; width: 100%; white-space: nowrap; }
      .xero-tbl th { background-color: #70AD47; color: white; font-weight: bold; padding: 4px 6px; border: 1px solid #548235; text-align: right; position: sticky; top: 0; }
      .xero-tbl th:nth-child(-n+4) { text-align: left; }
      .xero-tbl td { padding: 3px 6px; border: 1px solid #D9E1F2; text-align: right; color: #000; }
      .xero-tbl td:nth-child(-n+4) { text-align: left; }
      .xero-tbl tr.type-sub td { background-color: #E2EFDA; font-weight: bold; border-top: 1px solid #A9D08E; }
      .xero-tbl tr.emp-sub td { background-color: #C6E0B4; font-weight: bold; border-top: 1px solid #548235; }
      .xero-tbl tr.grand-tot td { background-color: #A9D08E; font-weight: bold; border-top: 2px solid #375623; border-bottom: 2px solid #375623; }
    </style>
    <div class="xero-wrap"><table class="xero-tbl"><thead><tr>
    """
    for col in piv_df.columns:
        html += f"<th>{col}</th>"
    html += "</tr></thead><tbody>"

    for _, row in piv_df.iterrows():
        emp_lbl = str(row["Employee Name"])
        type_lbl = str(row["Type"])
        if emp_lbl == "Grand Total":
            row_cls = "grand-tot"
        elif emp_lbl.endswith(" Total"):
            row_cls = "emp-sub"
        elif type_lbl.endswith(" Total"):
            row_cls = "type-sub"
        else:
            row_cls = ""
        html += f'<tr class="{row_cls}">'
        for idx, val in enumerate(row):
            disp = f"{val:g}" if (idx >= 4 and isinstance(val, (int, float))) else ("" if pd.isna(val) else str(val))
            html += f"<td>{disp}</td>"
        html += "</tr>"
    html += "</tbody></table></div>"
    return html

def render_reports_tab(conn):
    view = st.radio(
        "Select Report / Tool",
        ["📋 Xero Weekly Payroll Pivot", "📊 Director Interactive Pivot & Charts", "📥 Import & Clean Data"],
        horizontal=True
    )

    if view == "📥 Import & Clean Data":
        st.subheader("1. Database Cleanup Tools")
        col_clean1, col_clean2 = st.columns(2)
        with col_clean1:
            if st.button("🧹 Delete Extra 8-Hr Duplicate Lines per Day", type="primary"):
                before = conn.execute("SELECT COUNT(*) FROM data_sheet").fetchone()[0]
                conn.execute("""
                    DELETE FROM data_sheet
                    WHERE hours = 8
                      AND id NOT IN (
                          SELECT MIN(id) FROM data_sheet WHERE hours = 8 GROUP BY employee_name, date_worked
                      )
                """)
                conn.commit()
                st.cache_data.clear()
                after = conn.execute("SELECT COUNT(*) FROM data_sheet").fetchone()[0]
                st.success(f"Cleaned! Removed {before - after:,} duplicate 8-hr rows ({after:,} clean rows left).")
        with col_clean2:
            if st.button("🗑️ Clear All Data_Sheet Rows"):
                conn.execute("DELETE FROM data_sheet")
                conn.commit()
                st.cache_data.clear()
                st.warning("Cleared all rows from data_sheet.")

        st.divider()
        st.subheader("2. Bulk Import Historical Workbook into SQLite (`payroll.db`)")
        up_file = st.file_uploader("Upload your Excel Workbook (.xlsm or .xlsx)", type=["xlsm", "xlsx"])
        if up_file:
            xl = pd.ExcelFile(up_file)
            sheet = st.selectbox("Select Sheet to Import into Data_Sheet", xl.sheet_names)
            raw_df = xl.parse(sheet)
            st.write(f"Preview ({len(raw_df):,} rows found):")
            st.dataframe(raw_df.head(10), use_container_width=True)
            if st.button("Import Rows into Data_Sheet"):
                col_map = {
                    "Order": "line_no", "Employee Name": "employee_name", "Date": "date_worked",
                    "Wkend": "week_ending", "Project": "project", "Seg": "department",
                    "Type": "genre", "Hours": "hours", "RDO Hrs": "ord_rdo_hrs",
                    "Sum": "cum_speed", "Over 1.5": "overtime_1_5x", "Double x 2": "double_time_2x",
                    "Site Allow": "site_allowance", "RDO Acc": "rdo_accrual",
                    "RDO": "rdo_pay_hrs", "Sick": "sick_pay_hrs",
                    "Publ Hol": "public_holiday_hrs", "Holi Pay": "holiday_pay_hrs",
                    "Cert allow": "cert_allowance", "Dirty work": "dirt_allowance",
                    "First Aid Officer": "first_aid_allowance", "Higher qual": "higher_qual_allowance",
                    "Trav Allow": "travel_allowance", "Meal allow": "meal_allowance",
                    "Hght Allow": "height_allowance", "Floor": "floor_tier", "Status": "emp_status"
                }
                mapped = raw_df.rename(columns={k: v for k, v in col_map.items() if k in raw_df.columns})
                for target_col in col_map.values():
                    if target_col not in mapped.columns:
                        mapped[target_col] = 0.0
                clean_df = mapped[list(col_map.values())].dropna(subset=["employee_name", "hours"]).copy()
                for num_col in XERO_COLS + ["cum_speed"]:
                    clean_df[num_col] = pd.to_numeric(clean_df[num_col], errors="coerce").fillna(0.0)
                for txt_col in ["floor_tier", "emp_status"]:
                    clean_df[txt_col] = clean_df[txt_col].fillna("").replace("None", "").astype(str)
                for dc in ["date_worked", "week_ending"]:
                    clean_df[dc] = pd.to_datetime(clean_df[dc], dayfirst=True, errors="coerce").dt.strftime("%Y-%m-%d")
                clean_df.to_sql("data_sheet", conn, if_exists="append", index=False)
                st.cache_data.clear()
                st.success(f"Imported {len(clean_df):,} rows into payroll.db!")
        return

    df = load_all_datasheet()
    if df.empty:
        st.info("No records in Data_Sheet yet. Submit a timesheet or import your Excel workbook!")
        return

    current_tue = get_tuesday_week_ending(datetime.date.today())
    sel_week = current_tue.strftime("%Y-%m-%d")

    if view == "📋 Xero Weekly Payroll Pivot":
        recent_11_weeks = [(current_tue - datetime.timedelta(days=7 * i)).strftime("%Y-%m-%d") for i in range(11)]

        c_wk, c_z = st.columns([2, 2])
        with c_wk:
            sel_week = st.selectbox("Wkend (Tuesday Week Ending)", recent_11_weeks, index=0)
        with c_z:
            st.write("")
            st.write("")
            hide_zeros = st.checkbox("Compact view (hide all-zero columns)", value=True)

        fdf = df[df["week_ending"] == sel_week]
        if fdf.empty:
            st.info(f"No timesheet entries recorded yet for week ending {sel_week}.")
        else:
            xero_piv = build_xero_pivot_with_subtotals(fdf, hide_zero_cols=hide_zeros)
            st.markdown(render_compact_xero_html(xero_piv), unsafe_allow_html=True)
            st.write("")

            payrun_df = build_xero_payrun_export(fdf, sel_week)
            dl1, dl2, _ = st.columns([1.8, 1.8, 2.4])
            with dl1:
                st.download_button(
                    "⬇️ Download Pre-Payroll Audit Trail CSV",
                    data=payrun_df.to_csv(index=False).encode("utf-8"),
                    file_name=f"pre_payroll_audit_trail_{sel_week}.csv",
                    mime="text/csv",
                    type="primary",
                    use_container_width=True
                )
            with dl2:
                st.download_button(
                    "⬇️ Download Detailed Daily Breakdown CSV",
                    data=xero_piv.to_csv(index=False).encode("utf-8"),
                    file_name=f"daily_breakdown_{sel_week}.csv",
                    mime="text/csv",
                    use_container_width=True
                )

            render_xero_api_panel(conn, payrun_df, sel_week)

            st.divider()
            st.markdown("**Quick Fix: Delete a Specific Day for an Employee**")
            d_col1, d_col2, d_col3 = st.columns([3, 2, 2])
            del_emp = d_col1.selectbox("Employee", sorted(fdf["employee_name"].unique().tolist()), key="xero_del_emp")
            emp_dates = sorted(fdf[fdf["employee_name"] == del_emp]["date_worked"].unique().tolist())
            del_date = d_col2.selectbox("Date Worked", emp_dates, key="xero_del_date")
            with d_col3:
                st.write("")
                st.write("")
                if st.button("Delete Day Entry", type="primary", key="xero_del_btn"):
                    cur = conn.execute(
                        "DELETE FROM data_sheet WHERE employee_name=? AND date_worked=?",
                        (del_emp, del_date)
                    )
                    conn.commit()
                    st.cache_data.clear()
                    st.rerun()
    else:
        st.subheader("Director Interactive Pivot & Chart Builder")
        c1, c2, c3, c4 = st.columns(4)
        proj_filter = c1.multiselect("Filter Project", sorted(df["project"].dropna().unique().tolist()))
        seg_filter = c2.multiselect("Filter Segment", sorted(df["department"].dropna().unique().tolist()))
        group_by = c3.selectbox("Group By (X-Axis / Rows)", ["employee_name", "project", "department", "week_ending", "genre"])
        metric = c4.selectbox("Metric (Y-Axis / Values)", XERO_COLS, index=3)

        cdf = df.copy()
        if proj_filter:
            cdf = cdf[cdf["project"].isin(proj_filter)]
        if seg_filter:
            cdf = cdf[cdf["department"].isin(seg_filter)]

        piv = cdf.groupby(group_by, as_index=False)[XERO_COLS].sum().round(2).sort_values(metric, ascending=False)
        st.bar_chart(piv.set_index(group_by)[metric])
        st.dataframe(piv, use_container_width=True, hide_index=True)

    emp_df = pd.read_sql_query("SELECT * FROM employees ORDER BY name", conn)
    render_payroll_diary(conn, emp_df, selected_week_ending=sel_week)
