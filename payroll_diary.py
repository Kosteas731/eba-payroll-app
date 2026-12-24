import datetime
import pandas as pd
import streamlit as st

def init_diary_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS payroll_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_name TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            note_type TEXT NOT NULL,
            note_text TEXT NOT NULL,
            status TEXT DEFAULT 'Pending',
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()

def render_payroll_diary(conn, emp_df, selected_week_ending=None):
    init_diary_table(conn)

    st.markdown("---")
    st.subheader("📒 Payroll & Leave Diary — Pre-Transfer Xero / MYOB Check")

    # 1. Highlight notes affecting the currently selected Wed -> Tue pay week
    if selected_week_ending:
        try:
            wk_end_dt = pd.to_datetime(selected_week_ending).date()
            wk_start_dt = wk_end_dt - datetime.timedelta(days=6)
            wk_notes = pd.read_sql_query("""
                SELECT id, employee_name AS Employee, start_date AS Start, end_date AS End,
                       note_type AS Category, note_text AS Details, status AS Status
                FROM payroll_notes
                WHERE start_date <= ? AND end_date >= ?
                ORDER BY status DESC, start_date ASC
            """, conn, params=(wk_end_dt.strftime("%Y-%m-%d"), wk_start_dt.strftime("%Y-%m-%d")))

            if not wk_notes.empty:
                pending_cnt = int((wk_notes["Status"] == "Pending").sum())
                if pending_cnt > 0:
                    st.warning(
                        f"⚠️ **{pending_cnt} Pending Payroll/Leave Note(s)** for pay week **{wk_start_dt.strftime('%d/%m/%y')} – {wk_end_dt.strftime('%d/%m/%y')}** (verify before Xero/MYOB transfer):"
                    )
                else:
                    st.success(
                        f"✅ All **{len(wk_notes)}** diary note(s) for pay week **{wk_start_dt.strftime('%d/%m/%y')} – {wk_end_dt.strftime('%d/%m/%y')}** have been actioned."
                    )
                st.dataframe(wk_notes.drop(columns=["id"]), use_container_width=True, hide_index=True)
            else:
                st.caption(f"No leave or payroll diary alerts logged for pay week {wk_start_dt.strftime('%d/%m/%y')} – {wk_end_dt.strftime('%d/%m/%y')}.")
        except Exception:
            pass

    # 2. Expandable Diary Manager: Add New Note + Action/Clear Pending Notes
    with st.expander("➕ Log Leave / Payroll Note or Manage All Entries", expanded=True):
        c_left, c_right = st.columns([1.15, 1.85])

        with c_left:
            st.markdown("**Log New Notification**")
            emp_options = ["ALL STAFF (General Note)"] + (emp_df["name"].tolist() if not emp_df.empty else [])
            sel_emp = st.selectbox("Employee", emp_options, key="diary_emp")

            d1, d2 = st.columns(2)
            start_dt = d1.date_input("From Date", value=datetime.date.today(), key="diary_start")
            end_dt = d2.date_input("To Date", value=datetime.date.today(), key="diary_end")

            note_cat = st.selectbox(
                "Category",
                [
                    "Annual Leave Notice",
                    "Sick / Personal Leave",
                    "Scheduled RDO Change",
                    "Unpaid Leave / Absent",
                    "Allowance / Rate Adjustment",
                    "Xero / MYOB Transfer Note",
                ],
                key="diary_cat"
            )
            note_msg = st.text_area(
                "Details (e.g., 'Approved 3 days Annual Leave — check 17.5% loading')",
                height=80,
                key="diary_msg"
            )

            if st.button("Save to Payroll Diary", type="primary", use_container_width=True, key="diary_save"):
                if end_dt < start_dt:
                    st.error("End Date cannot be earlier than From Date.")
                elif not note_msg.strip():
                    st.error("Enter a quick note before saving.")
                else:
                    conn.execute(
                        """INSERT INTO payroll_notes
                           (employee_name, start_date, end_date, note_type, note_text, status, created_at)
                           VALUES (?, ?, ?, ?, ?, 'Pending', ?)""",
                        (
                            sel_emp,
                            start_dt.strftime("%Y-%m-%d"),
                            end_dt.strftime("%Y-%m-%d"),
                            note_cat,
                            note_msg.strip(),
                            datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                        )
                    )
                    conn.commit()
                    st.success("Saved to Payroll Diary!")
                    st.rerun()

        with c_right:
            st.markdown("**Upcoming & Recent Diary Log**")
            f_col1, f_col2 = st.columns([1.5, 1.5])
            show_filter = f_col1.radio(
                "Show",
                ["Pending Only", "All Entries"],
                horizontal=True,
                key="diary_filter"
            )

            where_clause = "WHERE status = 'Pending'" if show_filter == "Pending Only" else ""
            all_notes = pd.read_sql_query(
                f"""SELECT id, employee_name, start_date, end_date, note_type, note_text, status
                    FROM payroll_notes {where_clause}
                    ORDER BY status DESC, start_date ASC""",
                conn
            )

            if all_notes.empty:
                st.info("No diary notes matching this filter.")
            else:
                for _, r in all_notes.iterrows():
                    nid = int(r["id"])
                    badge = "🟡 PENDING" if r["status"] == "Pending" else "🟢 ACTIONED"
                    dt_span = r["start_date"] if r["start_date"] == r["end_date"] else f"{r['start_date']} → {r['end_date']}"

                    row_c1, row_c2, row_c3 = st.columns([3.4, 1.1, 0.7])
                    row_c1.markdown(
                        f"**{badge} | {r['employee_name']}** ({dt_span}) — *{r['note_type']}*  \n{r['note_text']}"
                    )
                    if r["status"] == "Pending":
                        if row_c2.button("✅ Actioned", key=f"act_note_{nid}", use_container_width=True):
                            conn.execute("UPDATE payroll_notes SET status = 'Actioned' WHERE id = ?", (nid,))
                            conn.commit()
                            st.rerun()
                    else:
                        if row_c2.button("↩️ Reopen", key=f"reopen_note_{nid}", use_container_width=True):
                            conn.execute("UPDATE payroll_notes SET status = 'Pending' WHERE id = ?", (nid,))
                            conn.commit()
                            st.rerun()

                    if row_c3.button("🗑️", key=f"del_note_{nid}", help="Delete note"):
                        conn.execute("DELETE FROM payroll_notes WHERE id = ?", (nid,))
                        conn.commit()
                        st.rerun()
