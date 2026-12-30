import sqlite3
import pandas as pd
import streamlit as st
import datetime
import sqlite3

from payroll_engine import MEAL_TRIGGER_OPTS
def safe_float(val, default):
    try:
        return float(val) if val is not None and str(val).strip() != "" else default
    except (ValueError, TypeError):
        return default

def render_admin_tabs(conn, tab_emp, tab_proj, tab_rates, emp_df, proj_df, rates_row):
    with tab_emp:
        STATUS_OPTS = ["Full", "Part Time", "Casual"]
        POSITION_OPTS = ["Qualified", "Draft", "Admin", "Other"]
        CLASS_OPTS = ["Class 1", "Class 2", "Class 3", "Class 4", "Class 5", "Appren 1", "Appren 2", "Appren 3", "Appren 4", "Draft", "Admin", "Other"]
        mode = st.radio("Employee Action", ["Add New Employee", "Edit / Delete Existing Employee"], horizontal=True)
        defaults = {"name": "", "status": "Full", "position": "Qualified", "classification": "Class 1", "cert_allowance": 0, "dirty_work": 0, "height_allowance": 0, "confined_space": 0, "first_aid": 0, "leading_hand": 0, "travel_allowance": 0}
        if mode == "Edit / Delete Existing Employee" and not emp_df.empty:
            sel_emp = st.selectbox("Select Employee to Edit", emp_df["name"].tolist())
            defaults = emp_df[emp_df["name"] == sel_emp].iloc[0].to_dict()

        if mode == "Add New Employee" or not emp_df.empty:
            col1, col2 = st.columns(2)
            with col1:
                emp_name = st.text_input("Employee Name", value=defaults["name"], disabled=(mode != "Add New Employee"))
                status = st.selectbox("Employment Status", STATUS_OPTS, index=STATUS_OPTS.index(defaults["status"]) if defaults["status"] in STATUS_OPTS else 0)
                position = st.selectbox("Position (Qualified includes Apprentices)", POSITION_OPTS, index=POSITION_OPTS.index(defaults["position"]) if defaults["position"] in POSITION_OPTS else 0)
                classification = st.selectbox("Classification", CLASS_OPTS, index=CLASS_OPTS.index(defaults["classification"]) if defaults["classification"] in CLASS_OPTS else 0)
            with col2:
                cert = st.checkbox("Col 9: Cert Allowance", value=bool(defaults["cert_allowance"]))
                dirty = st.checkbox("Col 10: Dirt Allowance", value=bool(defaults["dirty_work"]))
                first_aid = st.checkbox("Col 11: First Aid", value=bool(defaults["first_aid"]))
                higher_qual = st.checkbox("Col 12: Higher Qual", value=bool(defaults["confined_space"]))
                travel = st.checkbox("Col 13: Project Travel Eligible", value=bool(defaults["leading_hand"]))
                meal = st.checkbox("Col 14: Project Meal Eligible", value=bool(defaults["travel_allowance"]))
                height = st.checkbox("Col 15: Height Allowance", value=bool(defaults["height_allowance"]))

            if mode == "Add New Employee":
                if st.button("Add Employee", type="primary") and emp_name.strip():
                    try:
                        conn.execute("INSERT INTO employees (name, status, position, classification, cert_allowance, dirty_work, height_allowance, confined_space, first_aid, leading_hand, travel_allowance, pin_code) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (emp_name.strip(), status, position, classification, int(cert), int(dirty), int(height), int(higher_qual), int(first_aid), int(travel), int(meal), "1234"))
                        conn.commit()
                        st.rerun()
                    except sqlite3.IntegrityError:
                        st.error("Employee already exists.")

            else:
                c1, c2 = st.columns([1, 4])
                with c1:
                    if st.button("Save Employee Changes", type="primary"):
                        conn.execute("UPDATE employees SET status=?, position=?, classification=?, cert_allowance=?, dirty_work=?, height_allowance=?, confined_space=?, first_aid=?, leading_hand=?, travel_allowance=? WHERE name=?", (status, position, classification, int(cert), int(dirty), int(height), int(higher_qual), int(first_aid), int(travel), int(meal), emp_name))
                        conn.commit()
                        st.rerun()
                with c2:
                    if st.button("Delete Employee"):
                        conn.execute("DELETE FROM employees WHERE name=?", (emp_name,))
                        conn.commit()
                        st.rerun()
        st.dataframe(pd.read_sql_query("SELECT * FROM employees ORDER BY name", conn), use_container_width=True)

    with tab_proj:
        p_cols = [r[1] for r in conn.execute("PRAGMA table_info(projects)").fetchall()]
        if "start_date" not in p_cols:
            conn.execute("ALTER TABLE projects ADD COLUMN start_date TEXT DEFAULT ''")
        if "end_date" not in p_cols:
            conn.execute("ALTER TABLE projects ADD COLUMN end_date TEXT DEFAULT ''")
        conn.commit()
        proj_df = pd.read_sql_query("SELECT * FROM projects ORDER BY project_name", conn)

        SEG_OPTS = ["None"] + [f"S{x + 10}" for x in range(1, 9)]
        proj_mode = st.radio("Project Action", ["Add New Project", "Edit Project & Issue Variations"], horizontal=True)
        p_defaults = {"project_name": "", "site_rate": 0.0, "travel_rate": 35.0, "meal_rate": 25.0, "meal_trigger_hrs": 9.5, "start_date": "", "end_date": "", **{f"seg{i}": "" for i in range(1, 9)}}
        if proj_mode == "Edit Project & Issue Variations" and not proj_df.empty:
            sel_proj = st.selectbox("Select Project", proj_df["project_name"].tolist())
            p_defaults = proj_df[proj_df["project_name"] == sel_proj].iloc[0].to_dict()

        if proj_mode == "Add New Project" or not proj_df.empty:
            p1, p2, p3, p4, p5 = st.columns([3, 2, 2, 2, 2])
            with p1:
                proj_name = st.text_input("Project Name", value=p_defaults["project_name"], disabled=(proj_mode != "Add New Project"))
            with p2:
                site_rate = st.number_input("Site Rate ($/hr)", min_value=0.0, value=safe_float(p_defaults.get("site_rate"), 0.0), step=0.50)
            with p3:
                travel_rate = st.number_input("Travel Allow ($/day)", min_value=0.0, value=safe_float(p_defaults.get("travel_rate"), 35.0), step=1.0)
            with p4:
                meal_rate = st.number_input("Meal Allow ($/day)", min_value=0.0, value=safe_float(p_defaults.get("meal_rate"), 25.0), step=1.0)
            with p5:
                cur_trig = safe_float(p_defaults.get("meal_trigger_hrs"), 9.5)
                trig_idx = MEAL_TRIGGER_OPTS.index(cur_trig) if cur_trig in MEAL_TRIGGER_OPTS else 5
                meal_trig = st.selectbox("Meal Trigger Hrs (0 = Any Site Day)", MEAL_TRIGGER_OPTS, index=trig_idx)


            def_start = pd.to_datetime(p_defaults["start_date"]).date() if p_defaults.get("start_date") else datetime.date.today()
            def_end = pd.to_datetime(p_defaults["end_date"]).date() if p_defaults.get("end_date") else (datetime.date.today() + datetime.timedelta(weeks=12))
            dt1, dt2, _ = st.columns([2, 2, 4])
            pred_start = dt1.date_input("Predicted Start Date", value=def_start, key="proj_pred_start")
            pred_end = dt2.date_input("Target Finish Date", value=def_end, key="proj_pred_end")

            st.markdown("**Original Contract Segments (`S11–S18`)**")
            seg_cols = st.columns(4)
            segs = [seg_cols[i % 4].selectbox(f"Segment {i + 1}", SEG_OPTS, index=SEG_OPTS.index(p_defaults.get(f"seg{i+1}") or "None") if (p_defaults.get(f"seg{i+1}") or "None") in SEG_OPTS else 0, key=f"seg_{i}") for i in range(8)]

            if proj_mode == "Add New Project":
                if st.button("Add Project", type="primary") and proj_name.strip():
                    try:
                        clean_segs = ["" if s == "None" else s for s in segs]
                        conn.execute(
                            "INSERT INTO projects (project_name, site_rate, travel_rate, meal_rate, meal_trigger_hrs, seg1, seg2, seg3, seg4, seg5, seg6, seg7, seg8, start_date, end_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (proj_name.strip(), site_rate, travel_rate, meal_rate, meal_trig, *clean_segs, pred_start.strftime("%Y-%m-%d"), pred_end.strftime("%Y-%m-%d"))
                        )
                        conn.commit()
                        st.rerun()
                    except sqlite3.IntegrityError:
                        st.error("Project already exists.")
            else:
                pc1, pc2 = st.columns([1, 4])
                with pc1:
                    if st.button("Save Project Changes", type="primary"):
                        clean_segs = ["" if s == "None" else s for s in segs]
                        conn.execute(
                            "UPDATE projects SET site_rate=?, travel_rate=?, meal_rate=?, meal_trigger_hrs=?, seg1=?, seg2=?, seg3=?, seg4=?, seg5=?, seg6=?, seg7=?, seg8=?, start_date=?, end_date=? WHERE project_name=?",
                            (site_rate, travel_rate, meal_rate, meal_trig, *clean_segs, pred_start.strftime("%Y-%m-%d"), pred_end.strftime("%Y-%m-%d"), proj_name)
                        )
                        conn.commit()
                        st.success(f"Updated {proj_name}!")
                        st.rerun()

                with pc2:
                    if st.button("Delete Project"):
                        conn.execute("DELETE FROM projects WHERE project_name=?", (proj_name,))
                        conn.commit()
                        st.rerun()

                st.divider()
                st.subheader(f"Builder Variations Register for {proj_name} (Unlimited: V1 – V100+)")
                vc1, vc2, vc3, vc4 = st.columns([2, 4, 2, 2])
                v_code = vc1.selectbox("Variation #", [f"V{v}" for v in range(1, 101)])
                v_desc = vc2.text_input("Variation Description (Optional)", placeholder="e.g. Extra steel lintel Level 3")
                v_quote = vc3.number_input("Quoted Value ($)", min_value=0.0, value=0.0, step=100.0)
                with vc4:
                    st.write("")
                    st.write("")
                    if st.button("➕ Issue Variation"):
                        conn.execute("INSERT OR REPLACE INTO project_variations (project_name, var_code, description, quoted_value) VALUES (?, ?, ?, ?)", (proj_name, v_code, v_desc.strip(), v_quote))
                        conn.commit()
                        st.success(f"Issued {v_code} on {proj_name}!")
                        st.rerun()

                var_df = pd.read_sql_query("SELECT var_code, description, quoted_value FROM project_variations WHERE project_name=? ORDER BY id", conn, params=(proj_name,))
                if not var_df.empty:
                    st.dataframe(var_df, use_container_width=True, hide_index=True)

        st.divider()
        st.dataframe(pd.read_sql_query("SELECT * FROM projects ORDER BY project_name", conn), use_container_width=True)

    with tab_rates:
        st.subheader("1. Classification & Apprentice Ratios (Editable Above-Award)")
        cls_df = pd.read_sql_query("SELECT * FROM classifications", conn)
        edited_cls = st.data_editor(cls_df, use_container_width=True, hide_index=True, key="cls_editor")
        if st.button("Save Classification Ratios & Base Rates"):
            for _, crow in edited_cls.iterrows():
                conn.execute("UPDATE classifications SET ratio=?, base_rate=? WHERE classification=?", (float(crow["ratio"]), float(crow["base_rate"]), crow["classification"]))
            conn.commit()
            st.success("Classification ratios updated!")
            st.rerun()

        st.divider()
        st.subheader("2. Standard Allowance Rates")
        rc1, rc2 = st.columns(2)
        with rc1:
            r_cert = st.number_input("Col 9: Cert Allowance ($/hr)", value=float(rates_row["cert_rate"]), step=0.05)
            r_dirt = st.number_input("Col 10: Dirt Allowance ($/hr)", value=float(rates_row["dirt_rate"]), step=0.05)
            r_fa = st.number_input("Col 11: First Aid ($/day)", value=float(rates_row["first_aid_rate"]), step=0.10)
            r_hq = st.number_input("Col 12: Higher Qual ($/day)", value=float(rates_row["higher_qual_rate"]), step=0.10)
        with rc2:
            r_h15 = st.number_input("Col 15: Height Allow 15th ($/hr)", value=float(rates_row["height_15th"]), step=0.05)
            r_h30 = st.number_input("Col 16: HA 16 to 30 ($/hr)", value=float(rates_row["height_16_30"]), step=0.05)
            r_h45 = st.number_input("Col 17: HA 31 to 45 ($/hr)", value=float(rates_row["height_31_45"]), step=0.05)
            r_h60 = st.number_input("Col 18: HA 46 to 60 ($/hr)", value=float(rates_row["height_46_60"]), step=0.05)
            r_habv = st.number_input("Col 19: Above 60 ($/hr)", value=float(rates_row["height_above_60"]), step=0.05)
        if st.button("Save Standard Allowance Rates", type="primary"):
            conn.execute("UPDATE allowance_rates SET cert_rate=?, dirt_rate=?, first_aid_rate=?, higher_qual_rate=?, height_15th=?, height_16_30=?, height_31_45=?, height_46_60=?, height_above_60=? WHERE id=1", (r_cert, r_dirt, r_fa, r_hq, r_h15, r_h30, r_h45, r_h60, r_habv))
            conn.commit()
            st.success("Allowance rates updated!")
            st.rerun()

