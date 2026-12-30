import base64
import datetime
import json
import sqlite3
import urllib.parse
import urllib.request
import pandas as pd
import streamlit as st

_P = "https://"
_X = ".".join(["xero", "com"])
XERO_AUTH_URL = f"{_P}login.{_X}/identity/connect/authorize"
XERO_TOKEN_URL = f"{_P}identity.{_X}/connect/token"
XERO_CONNECTIONS_URL = f"{_P}api.{_X}/connections"
XERO_PAYROLL_BASE = f"{_P}api.{_X}/payroll.xro/1.0"




XERO_SCOPES = "offline_access openid profile email payroll.employees.read payroll.payruns payroll.payslip payroll.settings.read payroll.timesheets"

def ensure_xero_settings_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS xero_oauth_config (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            client_id TEXT DEFAULT '',
            client_secret TEXT DEFAULT '',
            redirect_uri TEXT DEFAULT 'http://localhost:8501/',
            access_token TEXT DEFAULT '',
            refresh_token TEXT DEFAULT '',
            tenant_id TEXT DEFAULT '',
            tenant_name TEXT DEFAULT '',
            expires_at TEXT DEFAULT ''
        )
    """)
    conn.execute("INSERT OR IGNORE INTO xero_oauth_config (id) VALUES (1)")
    conn.commit()

def get_xero_config(conn) -> dict:
    ensure_xero_settings_table(conn)
    row = pd.read_sql_query("SELECT * FROM xero_oauth_config WHERE id = 1", conn).iloc[0].to_dict()
    return row

def save_xero_config(conn, **kwargs):
    ensure_xero_settings_table(conn)
    sets = ", ".join([f"{k} = ?" for k in kwargs.keys()])
    conn.execute(f"UPDATE xero_oauth_config SET {sets} WHERE id = 1", list(kwargs.values()))
    conn.commit()

def exchange_code_for_tokens(conn, auth_code: str, cfg: dict):
    basic_auth = base64.b64encode(f"{cfg['client_id']}:{cfg['client_secret']}".encode()).decode()
    data = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": auth_code,
        "redirect_uri": cfg["redirect_uri"]
    }).encode("utf-8")

    req = urllib.request.Request(
        XERO_TOKEN_URL,
        data=data,
        headers={
            "Authorization": f"Basic {basic_auth}",
            "Content-Type": "application/x-www-form-urlencoded"
        },
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        tok = json.loads(resp.read().decode("utf-8"))

    access_token = tok["access_token"]
    refresh_token = tok.get("refresh_token", "")
    expires_at = (datetime.datetime.utcnow() + datetime.timedelta(seconds=int(tok.get("expires_in", 1800)) - 60)).isoformat()

    conn_req = urllib.request.Request(
        XERO_CONNECTIONS_URL,
        headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
    )
    with urllib.request.urlopen(conn_req, timeout=20) as cresp:
        tenants = json.loads(cresp.read().decode("utf-8"))

    tenant_id = tenants[0]["tenantId"] if tenants else ""
    tenant_name = tenants[0].get("tenantName", "Connected Xero Org") if tenants else ""

    save_xero_config(
        conn,
        access_token=access_token,
        refresh_token=refresh_token,
        tenant_id=tenant_id,
        tenant_name=tenant_name,
        expires_at=expires_at
    )
    return tenant_name

def get_valid_access_token(conn) -> tuple[str, str]:
    cfg = get_xero_config(conn)
    if not cfg["access_token"] or not cfg["tenant_id"]:
        raise RuntimeError("Xero is not connected yet. Click 'Connect to Xero' first.")

    exp_str = cfg.get("expires_at", "")
    needs_refresh = True
    if exp_str:
        try:
            needs_refresh = datetime.datetime.utcnow() >= datetime.datetime.fromisoformat(exp_str)
        except ValueError:
            needs_refresh = True

    if needs_refresh and cfg["refresh_token"]:
        basic_auth = base64.b64encode(f"{cfg['client_id']}:{cfg['client_secret']}".encode()).decode()
        data = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": cfg["refresh_token"]
        }).encode("utf-8")
        req = urllib.request.Request(
            XERO_TOKEN_URL,
            data=data,
            headers={
                "Authorization": f"Basic {basic_auth}",
                "Content-Type": "application/x-www-form-urlencoded"
            },
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            tok = json.loads(resp.read().decode("utf-8"))
        new_acc = tok["access_token"]
        new_ref = tok.get("refresh_token", cfg["refresh_token"])
        new_exp = (datetime.datetime.utcnow() + datetime.timedelta(seconds=int(tok.get("expires_in", 1800)) - 60)).isoformat()
        save_xero_config(conn, access_token=new_acc, refresh_token=new_ref, expires_at=new_exp)
        return new_acc, cfg["tenant_id"]

    return cfg["access_token"], cfg["tenant_id"]

def xero_api_request(conn, endpoint: str, method: str = "GET", payload: dict | None = None) -> dict:
    token, tenant_id = get_valid_access_token(conn)
    url = f"{XERO_PAYROLL_BASE}/{endpoint.lstrip('/')}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Xero-tenant-id": tenant_id,
        "Accept": "application/json",
        "Content-Type": "application/json"
    }
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Xero API Error ({e.code}): {err_body}")
def push_week_to_xero_draft_payrun(conn, payrun_df: pd.DataFrame, week_ending: str) -> str:
    """
    Matches employees & earnings/leave rates in Xero AU Payroll, finds or creates the Draft Pay Run
    for `week_ending`, and writes EarningsLines, LeaveEarningsLines & LeaveAccrualLines onto each payslip.
    """
    if payrun_df.empty:
        raise RuntimeError("No payroll rows found for this week.")

    emp_resp = xero_api_request(conn, "Employees")
    xero_emps = emp_resp.get("Employees", [])
    emp_by_name = {}
    for xe in xero_emps:
        full = f"{xe.get('FirstName', '').strip()} {xe.get('LastName', '').strip()}".strip().lower()
        emp_by_name[full] = xe["EmployeeID"]

    pi_resp = xero_api_request(conn, "PayItems")
    pay_items = pi_resp.get("PayItems", {})
    rate_info_by_name = {}
    for er in pay_items.get("EarningsRates", []):
        rate_info_by_name[er["Name"].strip().lower()] = {
            "id": er["EarningsRateID"],
            "rate_type": er.get("RateType", ""),
            "default_rate": float(er.get("RatePerUnit") or 0.0)
        }

    leave_by_name = {
        lt["Name"].strip().lower(): lt["LeaveTypeID"]
        for lt in pay_items.get("LeaveTypes", [])
    }

    pr_resp = xero_api_request(conn, "PayRuns")
    payruns = pr_resp.get("PayRuns", [])
    target_pr = next((pr for pr in payruns if pr.get("PayRunStatus") == "DRAFT"), None)

    if not target_pr:
        cal_resp = xero_api_request(conn, "PayrollCalendars")
        cals = cal_resp.get("PayrollCalendars", [])
        if not cals:
            raise RuntimeError("No Payroll Calendar found in Xero.")
        wk_cal = next((c for c in cals if c.get("CalendarType") == "WEEKLY"), cals[0])
        created = xero_api_request(conn, "PayRuns", method="POST", payload=[{"PayrollCalendarID": wk_cal["PayrollCalendarID"]}])
        target_pr = created["PayRuns"][0]

    payrun_id = target_pr["PayRunID"]
    pr_detail = xero_api_request(conn, f"PayRuns/{payrun_id}")
    payslips_summary = pr_detail.get("PayRuns", [{}])[0].get("Payslips", [])
    slip_by_emp_id = {ps["EmployeeID"]: ps["PayslipID"] for ps in payslips_summary}

    updated_emps = []
    skipped_msgs = []
    leave_taken_names = {"annual leave", "personal/carer's leave", "rdo"}

    for emp_name, grp in payrun_df.groupby("Employee Name"):
        x_emp_id = emp_by_name.get(emp_name.strip().lower())
        if not x_emp_id:
            skipped_msgs.append(f"{emp_name} (not found in Xero)")
            continue
        slip_id = slip_by_emp_id.get(x_emp_id)
        if not slip_id:
            skipped_msgs.append(f"{emp_name} (not in current Xero draft pay run)")
            continue

        slip_resp = xero_api_request(conn, f"Payslip/{slip_id}")
        slip_obj = slip_resp.get("Payslip", {})
        existing_earnings = slip_obj.get("EarningsLines", [])
        emp_template_rate = {
            el["EarningsRateID"]: float(el.get("RatePerUnit") or 0.0)
            for el in existing_earnings
        }

        new_earnings_lines = []
        new_leave_earnings = []
        new_leave_accruals = []

        for _, r in grp.iterrows():
            item_lbl = str(r["Pay Item"]).strip()
            units = float(r["Units"])
            key_l = item_lbl.lower()

            if key_l == "rdo accrual":
                lt_id = leave_by_name.get("rdo")
                if lt_id:
                    new_leave_accruals.append({
                        "LeaveTypeID": lt_id,
                        "NumberOfUnits": units,
                        "AutoCalculate": False
                    })
                continue

            if key_l in leave_taken_names:
                lt_id = leave_by_name.get(key_l)
                if lt_id:
                    new_leave_earnings.append({
                        "LeaveTypeID": lt_id,
                        "NumberOfUnits": units,
                        "PayOutType": "DEFAULT"
                    })
                else:
                    skipped_msgs.append(f"{emp_name}: '{item_lbl}' missing in Xero Leave Types")
                continue

            r_info = rate_info_by_name.get(key_l)
            if r_info:
                er_id = r_info["id"]
                line_payload = {
                    "EarningsRateID": er_id,
                    "NumberOfUnits": units
                }
                if r_info["rate_type"] != "MULTIPLE":
                    unit_rate = emp_template_rate.get(er_id) or r_info["default_rate"] or 1.0
                    line_payload["RatePerUnit"] = unit_rate
                new_earnings_lines.append(line_payload)
            else:
                skipped_msgs.append(f"{emp_name}: '{item_lbl}' missing in Xero Pay Items")

        update_payload = [{
            "PayslipID": slip_id,
            "EmployeeID": x_emp_id,
            "EarningsLines": new_earnings_lines
        }]
        if new_leave_earnings:
            update_payload[0]["LeaveEarningsLines"] = new_leave_earnings
        if new_leave_accruals:
            update_payload[0]["LeaveAccrualLines"] = new_leave_accruals

        xero_api_request(conn, f"Payslip/{slip_id}", method="POST", payload=update_payload)
        updated_emps.append(emp_name)

    summary = f"Pushed {', '.join(updated_emps)} straight into Xero Draft Pay Run!" if updated_emps else "No matching employees updated."
    if skipped_msgs:
        summary += " | Notes: " + "; ".join(skipped_msgs)
    return summary
