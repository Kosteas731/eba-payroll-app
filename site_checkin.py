import datetime
import json
import pandas as pd
import streamlit as st
import sqlite3
from calendar_engine import get_scheduled_day_override
from payroll_engine import FLOOR_OPTIONS, calculate_timesheet_lines

def init_checkin_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS site_checkins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_name TEXT NOT NULL,
            work_date TEXT NOT NULL,
            project_name TEXT NOT NULL,
            segment TEXT NOT NULL,
            hours REAL DEFAULT 8.0,
            is_factory INTEGER DEFAULT 0,
            floor_tier TEXT DEFAULT 'None',
            notes TEXT DEFAULT '',
            status TEXT DEFAULT 'Pending',
            submitted_at TEXT NOT NULL
        )
    """)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(site_checkins)").fetchall()]
    if "lines_json" not in cols:
        conn.execute("ALTER TABLE site_checkins ADD COLUMN lines_json TEXT DEFAULT ''")
    conn.commit()

def get_pending_checkin_count(conn):

    init_checkin_table(conn)
    return int(conn.execute("SELECT COUNT(*) FROM site_checkins WHERE status = 'Pending'").fetchone()[0])
def check_role_access(conn, emp_df):
    """Returns ('director', None) or ('crew', locked_employee_name) after login."""
    # Ensure pin column exists on employees table (default '1234')
    cols = [r[1] for r in conn.execute("PRAGMA table_info(employees)").fetchall()]
    if "pin_code" not in cols:
        conn.execute("ALTER TABLE employees ADD COLUMN pin_code TEXT DEFAULT '1234'")
        conn.commit()

    if "auth_role" not in st.session_state:
        st.session_state["auth_role"] = None
        st.session_state["auth_user"] = None

    # Top bar Switch User / Logout button once logged in
    if st.session_state["auth_role"] is not None:
        role_lbl = (
            f"👷 Logged in as **{st.session_state['auth_user']}** (Site Check-In Only)"
            if st.session_state["auth_role"] == "crew"
            else "👔 Logged in as **Director / Payroll Admin** (Full Access)"
        )
        c_status, c_out = st.columns([4.2, 1.0])
        c_status.caption(role_lbl)
        if c_out.button("🔒 Lock / Switch Role", use_container_width=True, key="btn_logout_role"):
            st.session_state["auth_role"] = None
            st.session_state["auth_user"] = None
            st.rerun()
        return st.session_state["auth_role"], st.session_state["auth_user"]

    # Login Screen
    st.markdown("### 🔐 Wage Buddy EBA — Role Sign-In")
    st.caption("Field Crew sign in with their 4-digit Site PIN. Directors & Payroll Clerks sign in with the Admin Password.")

    t_crew, t_admin = st.tabs(["👷 Field Crew (Site Check-In)", "👔 Director / Payroll Admin"])

    with t_crew:
        field_crew = emp_df[~emp_df["position"].isin(["Draft", "Admin"])]["name"].tolist() if not emp_df.empty else []
        if not field_crew:
            st.warning("No field crew added yet.")
        else:
            sel_tradie = st.selectbox("Select Your Name", field_crew, key="login_crew_name")
            pin_in = st.text_input("Enter 4-Digit Site PIN (Demo PIN: 1234)", type="password", max_chars=6, key="login_crew_pin")
            if st.button("🚀 Open My Site Check-In", type="primary", use_container_width=True, key="btn_login_crew"):
                row = conn.execute("SELECT COALESCE(pin_code, '1234') FROM employees WHERE name = ?", (sel_tradie,)).fetchone()
                valid_pin = str(row[0]) if row and row[0] else "1234"
                if pin_in.strip() == valid_pin:
                    st.session_state["auth_role"] = "crew"
                    st.session_state["auth_user"] = sel_tradie
                    st.rerun()
                else:
                    st.error("Incorrect Site PIN (try 1234 for demo).")

    with t_admin:
        admin_pw = st.text_input("Admin Password (Demo: Docklands2026)", type="password", key="login_admin_pw")
        if st.button("🔓 Unlock Full Management Suite", type="primary", use_container_width=True, key="btn_login_admin"):
            if admin_pw.strip() == "Docklands2026":
                st.session_state["auth_role"] = "director"
                st.session_state["auth_user"] = "Director"
                st.rerun()
            else:
                st.error("Incorrect Admin Password.")

    st.stop()

def render_mobile_checkin_tab(conn, emp_df, projects_lookup, locked_emp=None):

    init_checkin_table(conn)

    st.subheader("📱 Field Crew Daily Check-In (Multi-Stage Express)")
    st.caption("Log all stages worked today (e.g., S12 4h + S11 2h + V1 3h = 9h total) and submit your full day together so overtime & allowances calculate accurately.")

    if emp_df.empty or not projects_lookup:
        st.warning("Employees and Projects must be set up first.")
        return

    field_crew = emp_df[~emp_df["position"].isin(["Draft", "Admin"])]["name"].tolist()
    if not field_crew:
        field_crew = emp_df["name"].tolist()

    proj_list = list(projects_lookup.keys())
    if st.session_state.pop("clear_mob_checkin", False):
        st.session_state["mob_note"] = ""
        for idx in range(1, 4):
            st.session_state[f"mob_p_{idx}"] = proj_list[0] if idx == 1 else "None"
            st.session_state[f"mob_h_{idx}"] = 8.0 if idx == 1 else 0.0
            st.session_state[f"mob_fl_{idx}"] = "None"
            st.session_state[f"mob_fc_{idx}"] = False

    if "mob_saved_msg" in st.session_state:
        st.success(st.session_state.pop("mob_saved_msg"))


    with st.container(border=True):
        c1, c2 = st.columns(2)
        
        with c1:
            if locked_emp:
                emp_name = locked_emp
                st.text_input("👷 Logged-In Crew Member", value=locked_emp, disabled=True, key="mob_emp_locked")
            else:
                emp_name = st.selectbox("👷 Who are you?", field_crew, key="mob_emp")

        with c2:
            chk_date = st.date_input("📅 Shift Date", value=datetime.date.today(), key="mob_date")

        st.markdown("**📍 Stages / Variations Worked Today (Up to 3 Splits)**")
        day_lines = []
        for idx in range(1, 4):
            default_hrs = 8.0 if idx == 1 else 0.0
            p_opts = proj_list if idx == 1 else ["None"] + proj_list

            r1, r2, r3, r4, r5 = st.columns([2.0, 1.4, 1.0, 1.4, 0.8])
            p_sel = r1.selectbox(f"Project {idx}", p_opts, key=f"mob_p_{idx}", label_visibility="collapsed" if idx > 1 else "visible")
            if p_sel != "None":
                segs = projects_lookup[p_sel]["segments"] or ["General"]
                s_sel = r2.selectbox(f"Stage {idx}", segs, key=f"mob_s_{idx}", label_visibility="collapsed" if idx > 1 else "visible")
                h_sel = r3.number_input(f"Hours {idx}", min_value=0.0, max_value=16.0, value=default_hrs, step=0.5, key=f"mob_h_{idx}", label_visibility="collapsed" if idx > 1 else "visible")
                f_sel = r4.selectbox(f"Height {idx}", FLOOR_OPTIONS, key=f"mob_fl_{idx}", label_visibility="collapsed" if idx > 1 else "visible")
                r5.write("")
                fac_sel = r5.checkbox("Fac", value=False, key=f"mob_fc_{idx}")
                if h_sel > 0:
                    day_lines.append({
                        "project": p_sel,
                        "department": s_sel,
                        "hours": float(h_sel),
                        "is_site": not fac_sel,
                        "floor": "None" if fac_sel else f_sel,
                    })
            else:
                r2.selectbox(f"Stage {idx}", ["-"], disabled=True, key=f"mob_s_dis_{idx}", label_visibility="collapsed")
                r3.number_input(f"Hours {idx}", value=0.0, disabled=True, key=f"mob_h_dis_{idx}", label_visibility="collapsed")
                r4.selectbox(f"Height {idx}", ["None"], disabled=True, key=f"mob_fl_dis_{idx}", label_visibility="collapsed")

        tot_day_hrs = sum(x["hours"] for x in day_lines)
        ot_est = max(0.0, tot_day_hrs - 8.0)
        summary_str = " + ".join([f"{x['project']} ({x['department']}: {x['hours']}h)" for x in day_lines]) if day_lines else "No hours entered"

        st.info(f"**Full Day Summary:** {summary_str}  →  **Total: {tot_day_hrs:.1f} hrs** (Est. Overtime: **{ot_est:.1f} hrs**)")
        note_txt = st.text_input("📝 Quick Site Note (Optional — e.g. '1h OT on V1 approved by site foreman')", key="mob_note")

        if st.button("🚀 Submit Full Day for Approval", type="primary", use_container_width=True, disabled=(tot_day_hrs <= 0), key="mob_submit"):
            d_str = chk_date.strftime("%Y-%m-%d")
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            main_proj = day_lines[0]["project"]
            seg_summary = " + ".join([f"{x['department']}({x['hours']}h)" for x in day_lines])
            lines_payload = json.dumps(day_lines)

            existing = conn.execute(
                "SELECT id FROM site_checkins WHERE status = 'Pending' AND employee_name = ? AND work_date = ?",
                (emp_name, d_str)
            ).fetchone()

            if existing:
                conn.execute(
                    """UPDATE site_checkins
                       SET project_name = ?, segment = ?, hours = ?, is_factory = ?, floor_tier = ?,
                           notes = ?, lines_json = ?, submitted_at = ?
                       WHERE id = ?""",
                    (
                        main_proj, seg_summary, float(tot_day_hrs),
                        0 if day_lines[0]["is_site"] else 1, day_lines[0]["floor"],
                        note_txt.strip(), lines_payload, now_str, existing[0]
                    )
                )
                conn.commit()
                st.session_state["mob_saved_msg"] = f"🔄 Updated pending day for **{emp_name}** on **{d_str}** ({seg_summary} = **{tot_day_hrs:.1f} hrs**)."
                st.session_state["clear_mob_checkin"] = True
                st.rerun()
            else:
                conn.execute(
                    """INSERT INTO site_checkins
                       (employee_name, work_date, project_name, segment, hours, is_factory, floor_tier, notes, status, submitted_at, lines_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?)""",
                    (
                        emp_name, d_str, main_proj, seg_summary, float(tot_day_hrs),
                        0 if day_lines[0]["is_site"] else 1, day_lines[0]["floor"],
                        note_txt.strip(), now_str, lines_payload
                    )
                )
                conn.commit()
                st.session_state["mob_saved_msg"] = f"✅ Submitted! **{emp_name}** logged **{seg_summary}** (**{tot_day_hrs:.1f} hrs** total) → Sent to approval folder."
                st.session_state["clear_mob_checkin"] = True
                st.rerun()


    st.markdown(f"#### 🕒 {emp_name}'s Recent Daily Submissions")
    recent_df = pd.read_sql_query(
        """SELECT work_date AS Date, project_name AS Primary_Project, segment AS Stage_Breakdown,
                  hours AS Total_Hrs, status AS Status, notes AS Notes
           FROM site_checkins
           WHERE employee_name = ?
           ORDER BY work_date DESC, id DESC LIMIT 10""",
        conn, params=(emp_name,)
    )
    if not recent_df.empty:
        st.dataframe(recent_df, use_container_width=True, hide_index=True)
def _post_checkin_to_ledger(conn, row, emp_map, projects_lookup, rates_row, class_ratios, mode="auto"):
    emp_name = row["employee_name"]
    if emp_name not in emp_map:
        return False, f"Employee '{emp_name}' not found."

    run_dt = pd.to_datetime(row["work_date"]).date()
    d_str = run_dt.strftime("%Y-%m-%d")

    raw_json = row.get("lines_json", "") if isinstance(row, dict) else (row["lines_json"] if "lines_json" in row.index else "")
    if raw_json:
        bundled_lines = json.loads(raw_json)
    else:
        bundled_lines = [{
            "project": row["project_name"],
            "department": row["segment"],
            "hours": float(row["hours"]),
            "is_site": not bool(row["is_factory"]),
            "floor": row["floor_tier"] or "None",
        }]

    override = get_scheduled_day_override(conn, emp_name, run_dt)

    if mode == "auto" and override:
        ov_type, _ = override
        tot_h = sum(x["hours"] for x in bundled_lines)
        ov_hrs = 7.2 if "rdo" in ov_type.lower() else min(tot_h, 8.0)
        lines_for_day = [{
            "project": ov_type,
            "department": ov_type,
            "hours": ov_hrs,
            "is_site": bundled_lines[0]["is_site"],
            "floor": "None",
        }]
        day_rows = calculate_timesheet_lines(
            emp_map[emp_name], run_dt, lines_for_day, projects_lookup, rates_row, class_ratios
        )
    else:
        day_rows = calculate_timesheet_lines(
            emp_map[emp_name], run_dt, bundled_lines, projects_lookup, rates_row, class_ratios
        )
        if mode == "double_time":
            for r_dict in day_rows:
                line_hrs = float(r_dict.get("hours_worked", 0.0))
                for k in list(r_dict.keys()):
                    if any(tag in k for tag in ["ord", "rdo", "15", "half"]):
                        r_dict[k] = 0.0
                    elif "double" in k or "2x" in k or "dble" in k:
                        r_dict[k] = line_hrs


    for r_dict in day_rows:
        cols = ", ".join(r_dict.keys())
        placeholders = ", ".join(["?"] * len(r_dict))
        conn.execute(f"INSERT INTO data_sheet ({cols}) VALUES ({placeholders})", list(r_dict.values()))

    conn.execute("UPDATE site_checkins SET status = 'Approved' WHERE id = ?", (int(row["id"]),))
    return True, d_str

def render_approvals_tab(conn, emp_df, projects_lookup, rates_row, class_ratios):
    init_checkin_table(conn)
    st.subheader("✅ Crew Timesheet Approval Folders")
    st.caption("Each employee's bundled daily shifts sit inside their own folder. Calendar conflicts (RDOs / Public Holidays) are flagged automatically so worked RDOs can be approved at Double Time.")

    if "app_msg" in st.session_state:
        st.success(st.session_state.pop("app_msg"))

    pending_df = pd.read_sql_query(
        "SELECT * FROM site_checkins WHERE status = 'Pending' ORDER BY employee_name ASC, work_date ASC, id ASC",
        conn
    )

    if pending_df.empty:
        st.info("🎉 All caught up! No pending employee check-in folders awaiting approval.")
        return

    emp_map = {r["name"]: r.to_dict() for _, r in emp_df.iterrows()}
    emp_groups = list(pending_df.groupby("employee_name", sort=True))

    m1, m2, m3 = st.columns([1.2, 1.2, 1.6])
    m1.metric("Employee Folders Pending", len(emp_groups))
    m2.metric("Total Unapproved Days", len(pending_df))
    with m3:
        st.write("")
        if st.button(f"⚡ Approve All Folders ({len(pending_df)} Days)", type="primary", use_container_width=True, key="app_all_folders"):
            cnt = 0
            for _, r in pending_df.iterrows():
                ok, _ = _post_checkin_to_ledger(conn, r, emp_map, projects_lookup, rates_row, class_ratios, mode="auto")
                if ok:
                    cnt += 1
            conn.commit()
            st.cache_data.clear()
            st.session_state["app_msg"] = f"Approved & posted all {cnt} bundled day(s) across {len(emp_groups)} folder(s) to Data_Sheet!"
            st.rerun()

    st.markdown("---")

    for emp_name, grp in emp_groups:
        tot_hrs = float(grp["hours"].sum())
        proj_summary = ", ".join(sorted(grp["project_name"].unique()))

        has_conflict = False
        for _, chk_r in grp.iterrows():
            if get_scheduled_day_override(conn, emp_name, pd.to_datetime(chk_r["work_date"]).date()):
                has_conflict = True
                break

        alert_prefix = "⚠️ " if has_conflict else ""
        folder_title = f"{alert_prefix}📁 {emp_name} — {len(grp)} Day(s) | {tot_hrs:.1f} hrs  ({proj_summary})"

        with st.expander(folder_title, expanded=has_conflict):
            f_top1, f_top2 = st.columns([2.2, 1.0])
            f_top1.caption(f"Reviewing bundled daily shifts for **{emp_name}**.")
            if f_top2.button(f"✅ Approve {emp_name}'s Folder", type="primary", use_container_width=True, key=f"app_folder_{emp_name}"):
                ok_cnt = 0
                for _, r in grp.iterrows():
                    ok, _ = _post_checkin_to_ledger(conn, r, emp_map, projects_lookup, rates_row, class_ratios, mode="auto")
                    if ok:
                        ok_cnt += 1
                conn.commit()
                st.cache_data.clear()
                st.session_state["app_msg"] = f"Approved {emp_name}'s folder ({ok_cnt} days, {tot_hrs:.1f} hrs) -> Posted to Data_Sheet!"
                st.rerun()

            for _, r in grp.iterrows():
                cid = int(r["id"])
                run_dt = pd.to_datetime(r["work_date"]).date()
                override = get_scheduled_day_override(conn, emp_name, run_dt)

                note_part = f" — *{r['notes']}*" if r["notes"] else ""
                ot_badge = f" 🔥 **(+{r['hours'] - 8.0:.1f}h OT)**" if r["hours"] > 8.0 else ""

                if override:
                    ov_type, _ = override
                    conflict_badge = f"  \n⚠️ **Calendar Alert ({ov_type}):** Choose whether to pay Double Time or convert to {ov_type}"
                    c_info, c_mode, c_ok, c_del = st.columns([2.6, 1.8, 0.9, 0.5])
                    c_info.markdown(
                        f"`{r['work_date']}` | **{r['project_name']}** → `{r['segment']}` | **{r['hours']:.1f}h**{ot_badge}{note_part}{conflict_badge}"
                    )
                    sel_mode_lbl = c_mode.selectbox(
                        "Rule",
                        [
                            "Worked RDO/Hol (2.0x Double Time)",
                            f"Convert to {ov_type} (Unworked)",
                            "Normal Work Day (Ignore Calendar)",
                        ],
                        label_visibility="collapsed",
                        key=f"fld_mode_{cid}"
                    )
                    mode_map = {
                        "Worked RDO/Hol (2.0x Double Time)": "double_time",
                        f"Convert to {ov_type} (Unworked)": "auto",
                        "Normal Work Day (Ignore Calendar)": "normal",
                    }
                    chosen_mode = mode_map[sel_mode_lbl]
                else:
                    c_info, c_ok, c_del = st.columns([3.8, 1.1, 0.6])
                    c_info.markdown(
                        f"`{r['work_date']}` | **{r['project_name']}** → `{r['segment']}` | **Total: {r['hours']:.1f}h**{ot_badge}{note_part}"
                    )
                    chosen_mode = "auto"

                if c_ok.button("✅ Approve", key=f"fld_ok_{cid}", use_container_width=True):
                    ok, msg = _post_checkin_to_ledger(conn, r, emp_map, projects_lookup, rates_row, class_ratios, mode=chosen_mode)
                    if ok:
                        conn.commit()
                        st.cache_data.clear()
                        st.session_state["app_msg"] = f"Approved {emp_name} ({r['hours']:.1f}h on {msg}) -> Posted to Data_Sheet!"
                        st.rerun()

                if c_del.button("🗑️", key=f"fld_del_{cid}", help="Delete duplicate / rejected entry"):
                    conn.execute("DELETE FROM site_checkins WHERE id = ?", (cid,))
                    conn.commit()
                    st.rerun()

