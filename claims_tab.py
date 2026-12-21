import pandas as pd
import streamlit as st

def auto_parse_messy_quote(uploaded_file, default_type: str = "Site") -> pd.DataFrame:
    xl = pd.ExcelFile(uploaded_file)
    for sheet in xl.sheet_names:
        raw = xl.parse(sheet, header=None)
        for r_idx in range(min(25, len(raw))):
            row_vals = [str(v).strip().lower() for v in raw.iloc[r_idx].tolist()]
            seg_col = next((i for i, v in enumerate(row_vals) if v in ["segment", "seg", "cost code", "code"]), None)
            fac_col = next((i for i, v in enumerate(row_vals) if "factory" in v and "hour" in v or v in ["factory hrs", "fac hrs"]), None)
            site_col = next((i for i, v in enumerate(row_vals) if "site" in v and "hour" in v or v in ["site hrs"]), None)
            gen_hrs_col = next((i for i, v in enumerate(row_vals) if ("hour" in v or v in ["hrs", "quoted hrs", "man hours"]) and i not in [fac_col, site_col]), None)

            if seg_col is not None and (fac_col is not None or site_col is not None or gen_hrs_col is not None):
                rows = []
                for _, r in raw.iloc[r_idx + 1:].iterrows():
                    seg = str(r[seg_col]).strip().upper()
                    if not pd.Series([seg]).str.match(r"^(S\d+|V\d+)$", na=False).iloc[0]:
                        continue
                    def clean_num(idx):
                        if idx is None:
                            return 0.0
                        val = pd.to_numeric(str(r[idx]).replace("$", "").replace(",", ""), errors="coerce")
                        return 0.0 if pd.isna(val) else float(val)

                    if fac_col is not None or site_col is not None:
                        f_h, s_h = clean_num(fac_col), clean_num(site_col)
                        if f_h > 0:
                            rows.append({"Segment": seg, "Work_Type": "Factory", "Hours": f_h})
                        if s_h > 0:
                            rows.append({"Segment": seg, "Work_Type": "Site", "Hours": s_h})
                    elif gen_hrs_col is not None:
                        g_h = clean_num(gen_hrs_col)
                        if g_h > 0:
                            rows.append({"Segment": seg, "Work_Type": default_type, "Hours": g_h})

                if rows:
                    df_out = pd.DataFrame(rows)
                    return df_out.groupby(["Segment", "Work_Type"], as_index=False)["Hours"].sum().round(2)
    return pd.DataFrame(columns=["Segment", "Work_Type", "Hours"])

def render_claims_tab(conn, proj_df):
    st.subheader("Director Quote vs. Actual Hours Radar (Excludes Draft/Admin)")
    if proj_df.empty:
        st.warning("Create a Project in the Projects tab first.")
        return

    top1, top2, top3 = st.columns([3, 1, 1])
    with top1:
        sel_proj = st.selectbox("Select Project", proj_df["project_name"].tolist(), key="claim_proj_sel")
    with top2:
        st.write("")
        st.write("")
        show_site = st.checkbox("Show Site Graph", value=True)
    with top3:
        st.write("")
        st.write("")
        show_fac = st.checkbox("Show Factory Graph", value=True)

    q_raw = pd.read_sql_query("SELECT mapped_seg AS Segment, COALESCE(work_type, 'Site') AS Work_Type, SUM(quoted_hrs) AS Quoted_Hrs FROM claim_items WHERE project_name=? GROUP BY mapped_seg, COALESCE(work_type, 'Site')", conn, params=(sel_proj,))
    a_raw = pd.read_sql_query("""
        SELECT d.department AS Segment, d.genre AS Work_Type, SUM(d.hours) AS Actual_Hrs
        FROM data_sheet d
        LEFT JOIN employees e ON d.employee_name = e.name
        WHERE d.project = ? AND COALESCE(e.position, 'Qualified') NOT IN ('Draft', 'Admin')
        GROUP BY d.department, d.genre
    """, conn, params=(sel_proj,))

    if not q_raw.empty or not a_raw.empty:
        q_piv = q_raw.pivot(index="Segment", columns="Work_Type", values="Quoted_Hrs").reindex(columns=["Factory", "Site"], fill_value=0.0).rename(columns={"Factory": "Fac_Quoted", "Site": "Site_Quoted"})
        a_piv = a_raw.pivot(index="Segment", columns="Work_Type", values="Actual_Hrs").reindex(columns=["Factory", "Site"], fill_value=0.0).rename(columns={"Factory": "Fac_Actual", "Site": "Site_Actual"})

        comp = q_piv.join(a_piv, how="outer").fillna(0.0).reset_index().sort_values("Segment")
        comp["Fac_Rem"] = (comp["Fac_Quoted"] - comp["Fac_Actual"]).round(2)
        comp["Site_Rem"] = (comp["Site_Quoted"] - comp["Site_Actual"]).round(2)
        comp["Total_Quoted"] = (comp["Fac_Quoted"] + comp["Site_Quoted"]).round(2)
        comp["Total_Actual"] = (comp["Fac_Actual"] + comp["Site_Actual"]).round(2)
        comp["Total_Rem"] = (comp["Total_Quoted"] - comp["Total_Actual"]).round(2)

        

        active_charts = [x for x in ["Site" if show_site else None, "Factory" if show_fac else None] if x]
        if active_charts:
            cols = st.columns(len(active_charts))
            for idx, ctype in enumerate(active_charts):
                with cols[idx]:
                    if ctype == "Site":
                        st.markdown("**🏗️ Site Hours (Quoted vs. Actual)**")
                        if comp["Site_Quoted"].sum() > 0 or comp["Site_Actual"].sum() > 0:
                            st.bar_chart(comp.set_index("Segment")[["Site_Quoted", "Site_Actual"]], stack=False)
                        else:
                            st.info("No Site hours quoted or logged on this project.")
                    else:
                        st.markdown("**🏭 Factory Hours (Quoted vs. Actual)**")
                        if comp["Fac_Quoted"].sum() > 0 or comp["Fac_Actual"].sum() > 0:
                            st.bar_chart(comp.set_index("Segment")[["Fac_Quoted", "Fac_Actual"]], stack=False)
                        else:
                            st.info("No Factory hours quoted or logged on this project.")

        with st.expander("📊 Detailed Segment Breakdown Table", expanded=False):
            cols_order = ["Segment", "Site_Quoted", "Site_Actual", "Site_Rem", "Fac_Quoted", "Fac_Actual", "Fac_Rem", "Total_Quoted", "Total_Actual", "Total_Rem"]
            st.dataframe(comp[cols_order].round(2), use_container_width=True, hide_index=True)
    else:
        st.info("No quote or trade hours recorded for this project yet. Open the uploader below to load a quote.")
    st.divider()
    st.markdown("#### PM Progress Claim (% Complete per Segment — Drives Director Forecast)")
    pm_df = pd.read_sql_query("""
        SELECT mapped_seg AS Segment, COALESCE(work_type, 'Site') AS Type,
               SUM(quoted_hrs) AS Quoted_Hrs, MAX(curr_pct) AS Pct_Claimed
        FROM claim_items WHERE project_name=?
        GROUP BY mapped_seg, COALESCE(work_type, 'Site') ORDER BY mapped_seg
    """, conn, params=(sel_proj,))
    if not pm_df.empty:
        ed_pm = st.data_editor(
            pm_df,
            use_container_width=True,
            hide_index=True,
            disabled=["Segment", "Type", "Quoted_Hrs"],
            column_config={"Pct_Claimed": st.column_config.NumberColumn("% Claimed", min_value=0.0, max_value=100.0, step=5.0, format="%.1f%%")}
        )
        if st.button("💾 Save % Claimed for Director Forecast", type="primary"):
            for _, r in ed_pm.iterrows():
                conn.execute(
                    "UPDATE claim_items SET curr_pct=? WHERE project_name=? AND mapped_seg=? AND COALESCE(work_type, 'Site')=?",
                    (float(r["Pct_Claimed"]), sel_proj, r["Segment"], r["Type"])
                )
            conn.commit()
            st.success("Updated % Claimed — Director Dashboard forecast refreshed!")
            st.rerun()

    st.divider()
    with st.expander("📥 Admin / Estimator: Upload or Update Quote Excel", expanded=(q_raw.empty and a_raw.empty)):
        u1, u2 = st.columns([1.5, 3.5])
        quote_type = u1.radio("Quote File Type (if single hours column)", ["Site", "Factory"], horizontal=True)
        up = u2.file_uploader("Drop Estimator Quote (.xlsx / .xlsm)", type=["xlsx", "xlsm"], key="smart_q_up")
        if up:
            detected_df = auto_parse_messy_quote(up, default_type=quote_type)
            if detected_df.empty:
                st.error("Could not auto-detect 'Segment' (S11–S18 / V1+) and 'Hours' columns.")
            else:
                st.success(f"Auto-detected {len(detected_df)} clean Segment/Type rows!")
                st.dataframe(detected_df, use_container_width=True, hide_index=True)
                if st.button("💾 Save Detected Quote to Project", type="primary"):
                    for wtype in detected_df["Work_Type"].unique():
                        conn.execute("DELETE FROM claim_items WHERE project_name=? AND work_type=?", (sel_proj, wtype))
                    for _, r in detected_df.iterrows():
                        conn.execute(
                            "INSERT INTO claim_items (project_name, item_code, description, mapped_seg, quoted_hrs, item_value, prev_pct, curr_pct, work_type) VALUES (?, ?, '', ?, ?, 0.0, 0.0, 0.0, ?)",
                            (sel_proj, r["Segment"], r["Segment"], float(r["Hours"]), r["Work_Type"])
                        )
                    conn.commit()
                    st.rerun()
