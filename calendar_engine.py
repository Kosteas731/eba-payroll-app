import datetime
import pandas as pd
import streamlit as st
from payroll_engine import LEAVE_PROJECTS

def init_calendar_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS company_calendar (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cal_date TEXT NOT NULL,
            employee_name TEXT NOT NULL DEFAULT 'ALL',
            leave_type TEXT NOT NULL,
            notes TEXT DEFAULT ''
        )
    """)
    conn.commit()

def get_scheduled_day_override(conn, emp_name, target_date):
    """Returns (leave_type, notes) if target_date is a scheduled Holiday, RDO, or Employee Leave."""
    init_calendar_table(conn)
    d_str = target_date.strftime("%Y-%m-%d")
    row = conn.execute(
        """SELECT leave_type, notes FROM company_calendar
           WHERE cal_date = ? AND (employee_name = ? OR employee_name = 'ALL')
           ORDER BY CASE WHEN employee_name = ? THEN 0 ELSE 1 END
           LIMIT 1""",
        (d_str, emp_name, emp_name)
    ).fetchone()
    return (row[0], row[1]) if row else None

def render_calendar_manager(conn, emp_df):
    init_calendar_table(conn)
    st.markdown("---")
    st.subheader("📆 Annual CFMEU RDO, Public Holiday & Pre-Approved Leave Calendar")
    st.caption("Upload the official CFMEU .ics calendar file each year (or add custom employee leave). Any date listed here automatically overrides work shifts during Weekly Shift Replication.")

    c1, c2 = st.columns([1.25, 1.95])
    with c1:
        st.markdown("**📥 Import Official CFMEU Calendar (`.ics` File)**")
        ics_file = st.file_uploader("Upload CFMEU .ics file (2026, 2027, 2028+)", type=["ics"], key="cal_ics_up")
        if ics_file is not None and st.button("Import .ics Events", type="primary", use_container_width=True, key="cal_ics_btn"):
            raw_txt = ics_file.getvalue().decode("utf-8", errors="ignore")
            ph_label = next((x for x in LEAVE_PROJECTS if "public" in x.lower() or "holiday" in x.lower()), "Public Holiday")
            rdo_label = next((x for x in LEAVE_PROJECTS if "rdo" in x.lower()), "RDO")
            al_label = next((x for x in LEAVE_PROJECTS if "holiday pay" in x.lower() or "annual" in x.lower()), "HOLIDAY PAY")


            imported = []
            start_dt, end_dt, cur_sum = None, None, ""
            for line in raw_txt.splitlines():
                line = line.strip()
                if line == "BEGIN:VEVENT":
                    start_dt, end_dt, cur_sum = None, None, ""
                elif line.startswith("DTSTART"):
                    val = line.split(":", 1)[-1][:8]
                    if len(val) == 8 and val.isdigit():
                        start_dt = datetime.date(int(val[:4]), int(val[4:6]), int(val[6:8]))
                elif line.startswith("DTEND"):
                    val = line.split(":", 1)[-1][:8]
                    if len(val) == 8 and val.isdigit():
                        end_dt = datetime.date(int(val[:4]), int(val[4:6]), int(val[6:8]))
                elif line.startswith("SUMMARY:"):
                    cur_sum = line.split(":", 1)[-1].strip()
                elif line == "END:VEVENT" and start_dt and cur_sum:
                    low = cur_sum.lower()
                    if "rostered day off" in low or low == "rdo":
                        ltype = rdo_label
                    elif "annual leave" in low:
                        ltype = al_label
                    elif any(k in low for k in ["public holiday", "australia day", "anzac day", "picnic day"]):
                        ltype = ph_label
                    else:
                        continue

                    stop_dt = end_dt if (end_dt and end_dt > start_dt) else (start_dt + datetime.timedelta(days=1))
                    cur = start_dt
                    while cur < stop_dt:
                        if cur.weekday() < 5:
                            imported.append((cur.strftime("%Y-%m-%d"), "ALL", ltype, cur_sum))
                        cur += datetime.timedelta(days=1)

            if imported:
                for ev_dt, scope, ltype, desc in imported:
                    conn.execute("DELETE FROM company_calendar WHERE cal_date = ? AND employee_name = 'ALL'", (ev_dt,))
                    conn.execute(
                        "INSERT INTO company_calendar (cal_date, employee_name, leave_type, notes) VALUES (?, ?, ?, ?)",
                        (ev_dt, scope, ltype, desc)
                    )
                conn.commit()
                st.success(f"Imported {len(imported)} weekday RDO/Holiday/Leave dates from {ics_file.name}!")
                st.rerun()
            else:
                st.warning("No RDO, Public Holiday, or Annual Leave events found in that .ics file.")

        st.markdown("---")
        st.markdown("**➕ Add Custom Holiday / RDO / Employee Leave**")
        cal_dt = st.date_input("Date", value=datetime.date(2027, 1, 15), key="cal_add_dt")
        who_opts = ["ALL (Company-Wide)"] + (emp_df["name"].tolist() if not emp_df.empty else [])
        cal_who = st.selectbox("Applies To", who_opts, key="cal_add_who")
        cal_type = st.selectbox("Auto-Fill Leave Type", LEAVE_PROJECTS, key="cal_add_type")
        cal_note = st.text_input("Description (e.g., 'Approved Annual Leave')", key="cal_add_note")

        if st.button("Add Single Date", use_container_width=True, key="cal_add_btn"):
            emp_val = "ALL" if cal_who.startswith("ALL") else cal_who
            conn.execute(
                "INSERT INTO company_calendar (cal_date, employee_name, leave_type, notes) VALUES (?, ?, ?, ?)",
                (cal_dt.strftime("%Y-%m-%d"), emp_val, cal_type, cal_note.strip())
            )
            conn.commit()
            st.success(f"Added {cal_type} on {cal_dt.strftime('%d/%m/%Y')}!")
            st.rerun()

    with c2:
        st.markdown("**Scheduled Dates (Auto-Applied on Weekly Replication)**")
        cal_df = pd.read_sql_query(
            "SELECT id, cal_date AS Date, employee_name AS Scope, leave_type AS Type, notes AS Notes FROM company_calendar ORDER BY cal_date ASC",
            conn
        )
        if not cal_df.empty:
            st.dataframe(cal_df, use_container_width=True, hide_index=True, height=340)
            d1, d2 = st.columns([1.2, 1.8])
            del_id = d1.number_input("Row ID to remove", min_value=0, step=1, value=0, key="cal_del_id")
            if del_id > 0 and d1.button("Delete Row", key="cal_del_btn"):
                conn.execute("DELETE FROM company_calendar WHERE id = ?", (int(del_id),))
                conn.commit()
                st.rerun()
            if d2.button("🗑️ Clear All Company-Wide Dates", key="cal_clear_all"):
                conn.execute("DELETE FROM company_calendar WHERE employee_name = 'ALL'")
                conn.commit()
                st.rerun()
        else:
            st.info("Calendar is empty. Upload your CFMEU .ics file on the left to populate the year.")
