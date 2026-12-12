import pandas as pd
import plotly.express as px
import streamlit as st

XERO_COLS = [
    "hours", "ord_rdo_hrs", "overtime_1_5x", "double_time_2x",
    "site_allowance", "rdo_accrual", "rdo_pay_hrs", "sick_pay_hrs",
    "public_holiday_hrs", "holiday_pay_hrs", "cert_allowance",
    "dirt_allowance", "first_aid_allowance", "higher_qual_allowance",
    "travel_allowance", "meal_allowance", "height_allowance"
]

def build_xero_pivot_with_subtotals(fdf: pd.DataFrame) -> pd.DataFrame:
    grouped = (
        fdf.groupby(["employee_name", "genre", "emp_status", "date_worked"], as_index=False)[XERO_COLS]
        .sum()
        .round(2)
    )
    rows = []
    for emp, grp in grouped.groupby("employee_name", sort=True):
        for _, r in grp.iterrows():
            rows.append(r.to_dict())
        sub = {col: round(grp[col].sum(), 2) for col in XERO_COLS}
        rows.append({"employee_name": f"{emp} Total", "genre": "", "emp_status": "", "date_worked": "", **sub})

    grand = {col: round(grouped[col].sum(), 2) for col in XERO_COLS}
    rows.append({"employee_name": "Grand Total", "genre": "", "emp_status": "", "date_worked": "", **grand})
    return pd.DataFrame(rows)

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
                after = conn.execute("SELECT COUNT(*) FROM data_sheet").fetchone()[0]
                st.success(f"Cleaned! Removed {before - after:,} duplicate 8-hr rows ({after:,} clean rows left).")
        with col_clean2:
            if st.button("🗑️ Clear All Data_Sheet Rows"):
                conn.execute("DELETE FROM data_sheet")
                conn.commit()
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
                st.success(f"Imported {len(clean_df):,} rows into payroll.db!")
        return

    df = pd.read_sql_query("SELECT * FROM data_sheet", conn)
    if df.empty:
        st.info("No records in Data_Sheet yet. Submit a timesheet or import your Excel workbook!")
        return

    if view == "📋 Xero Weekly Payroll Pivot":
        weeks = sorted(df["week_ending"].dropna().unique().tolist(), reverse=True)
        sel_week = st.selectbox("Wkend (Tuesday Week Ending)", ["All Weeks"] + weeks)
        fdf = df if sel_week == "All Weeks" else df[df["week_ending"] == sel_week]
        xero_piv = build_xero_pivot_with_subtotals(fdf)
        st.dataframe(xero_piv, use_container_width=True, hide_index=True, height=550)
        st.download_button(
            "⬇️ Download Xero Pivot CSV",
            data=xero_piv.to_csv(index=False).encode("utf-8"),
            file_name=f"xero_payroll_{sel_week}.csv",
            mime="text/csv"
        )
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
        fig = px.bar(piv, x=group_by, y=metric, text_auto=True, title=f"{metric} by {group_by}")
        st.plotly_chart(fig, use_container_width=True)
        st.dataframe(piv, use_container_width=True, hide_index=True)
