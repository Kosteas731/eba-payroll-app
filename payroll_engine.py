import datetime
import sqlite3

FLOOR_OPTIONS = ["None", "Height Allow 15th", "HA 16 to 30", "HA 31 to 45", "HA 46 to 60", "Above 60"]
LEAVE_PROJECTS = ["RDO", "SICK PAY", "PUBLIC HOLIDAY", "HOLIDAY PAY"]
MEAL_TRIGGER_OPTS = [0.0, 7.5, 8.0, 8.5, 9.0, 9.5, 10.0, 10.5, 11.0, 11.5, 12.0]

DEFAULT_CLASSES = [
    ("Class 1", 1.00, 48.00), ("Class 2", 1.00, 46.00), ("Class 3", 1.00, 44.00),
    ("Class 4", 1.00, 42.00), ("Class 5", 1.00, 40.00),
    ("Appren 1", 0.50, 24.00), ("Appren 2", 0.60, 28.80),
    ("Appren 3", 0.70, 33.60), ("Appren 4", 0.90, 43.20),
    ("Draft", 1.00, 45.00), ("Admin", 1.00, 38.00), ("Other", 1.00, 40.00)
]

def init_db():
    conn = sqlite3.connect("payroll.db")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS employees (
            name TEXT PRIMARY KEY, status TEXT, position TEXT, classification TEXT,
            cert_allowance INTEGER, dirty_work INTEGER, height_allowance INTEGER,
            confined_space INTEGER, first_aid INTEGER, leading_hand INTEGER, travel_allowance INTEGER
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            project_name TEXT PRIMARY KEY, site_rate REAL,
            travel_rate REAL DEFAULT 35.0, meal_rate REAL DEFAULT 25.0, meal_trigger_hrs REAL DEFAULT 9.5,
            seg1 TEXT, seg2 TEXT, seg3 TEXT, seg4 TEXT, seg5 TEXT, seg6 TEXT, seg7 TEXT, seg8 TEXT
        )
    """)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(projects)").fetchall()]
    for col, sql_def in [("travel_rate", "REAL DEFAULT 35.0"), ("meal_rate", "REAL DEFAULT 25.0"), ("meal_trigger_hrs", "REAL DEFAULT 9.5")]:
        if col not in cols:
            conn.execute(f"ALTER TABLE projects ADD COLUMN {col} {sql_def}")

    conn.execute("CREATE TABLE IF NOT EXISTS classifications (classification TEXT PRIMARY KEY, ratio REAL, base_rate REAL)")
    conn.executemany("INSERT OR IGNORE INTO classifications VALUES (?, ?, ?)", DEFAULT_CLASSES)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS allowance_rates (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            cert_rate REAL, dirt_rate REAL, first_aid_rate REAL, higher_qual_rate REAL,
            travel_rate REAL, meal_rate REAL, height_15th REAL, height_16_30 REAL,
            height_31_45 REAL, height_46_60 REAL, height_above_60 REAL
        )
    """)
    conn.execute("INSERT OR IGNORE INTO allowance_rates VALUES (1, 0.76, 0.76, 3.23, 5.10, 35.00, 25.00, 1.10, 1.85, 2.60, 3.40, 4.25)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS data_sheet (
            id INTEGER PRIMARY KEY AUTOINCREMENT, line_no INTEGER, employee_name TEXT,
            date_worked TEXT, week_ending TEXT, project TEXT, department TEXT, genre TEXT,
            hours REAL, ord_rdo_hrs REAL, cum_speed REAL, overtime_1_5x REAL, double_time_2x REAL,
            site_allowance REAL, rdo_accrual REAL, rdo_pay_hrs REAL, sick_pay_hrs REAL,
            public_holiday_hrs REAL, holiday_pay_hrs REAL, cert_allowance REAL, dirt_allowance REAL,
            first_aid_allowance REAL, higher_qual_allowance REAL, travel_allowance REAL,
            meal_allowance REAL, height_allowance REAL, floor_tier TEXT, emp_status TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS project_variations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_name TEXT,
            var_code TEXT,
            description TEXT DEFAULT '',
            quoted_value REAL DEFAULT 0.0,
            UNIQUE(project_name, var_code)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS claim_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_name TEXT,
            item_code TEXT,
            description TEXT,
            mapped_seg TEXT,
            quoted_hrs REAL DEFAULT 0.0,
            item_value REAL DEFAULT 0.0,
            prev_pct REAL DEFAULT 0.0,
            curr_pct REAL DEFAULT 0.0
        )
    """)
    try:
        conn.execute("ALTER TABLE claim_items ADD COLUMN work_type TEXT DEFAULT 'Site'")
    except sqlite3.OperationalError:
        pass

    conn.commit()
    return conn

    

def get_tuesday_week_ending(work_date: datetime.date) -> datetime.date:
    vba_weekday = ((work_date.weekday() + 1) % 7) + 1
    offset = (vba_weekday - 10) if vba_weekday > 3 else (vba_weekday - 3)
    return work_date - datetime.timedelta(days=offset)

def calculate_timesheet_lines(emp_row: dict, work_date: datetime.date, lines: list,
                              projects_map: dict, rates: dict, class_ratios: dict) -> list:
    vba_weekday = ((work_date.weekday() + 1) % 7) + 1
    is_weekday = 1 < vba_weekday < 7
    week_ending = get_tuesday_week_ending(work_date)

    emp_name, full_casual_part, emp_position = emp_row["name"], emp_row["status"], emp_row["position"]
    ratio = float(class_ratios.get(emp_row["classification"], 1.0))
    speed, no_of_loops, results = 0.0, len(lines), []
    height_map = {1: rates["height_15th"], 2: rates["height_16_30"], 3: rates["height_31_45"], 4: rates["height_46_60"], 5: rates["height_above_60"]}

    max_site_travel = 0.0
    site_meal_candidates = []

    for idx, line in enumerate(lines, start=1):
        hrs = round(float(line["hours"]), 2)
        proj, dept, is_site = line["project"], line["department"], bool(line["is_site"])
        floor_label = line["floor"]
        floor_idx = FLOOR_OPTIONS.index(floor_label) if floor_label in FLOOR_OPTIONS else 0

        previous = speed
        speed = round(speed + hrs, 4)

        rdo_true, sick_true = (proj == "RDO"), (proj == "SICK PAY")
        pub_hol, hol_true = (proj == "PUBLIC HOLIDAY"), (proj == "HOLIDAY PAY")
        is_leave = rdo_true or sick_true or pub_hol or hol_true
        if rdo_true:
            hrs = min(hrs, 7.2)
            speed = round(previous + hrs, 4)

        is_qualified = (emp_position == "Qualified")
        do_calc_allow = bool(is_site and is_qualified and not is_leave)
        genre = ("Site" if is_site else "Factory") if is_qualified else emp_position

        if do_calc_allow and proj in projects_map:
            p_info = projects_map[proj]
            max_site_travel = max(max_site_travel, float(p_info["travel_rate"]))
            site_meal_candidates.append((float(p_info["meal_trigger_hrs"]), float(p_info["meal_rate"])))

        rdo_factor = 1.0 if (full_casual_part == "Casual" or not is_qualified or rdo_true) else (0.90 if is_site else 0.95)
        normal_hrs = round(hrs, 2) if (is_weekday and speed <= 8.0) else (round(8.0 - previous, 2) if (is_weekday and previous < 8.0) else 0.0)
        rdo_hrs = normal_hrs * rdo_factor
        rdo_accrual = round(normal_hrs - rdo_hrs, 2)

        overtime_hrs = 0.0
        if is_weekday and not is_site and speed > 8.0 and previous <= 10.0:
            overtime_hrs = round((speed - 8.0) - max(0.0, previous - 8.0) - max(0.0, speed - 10.0), 2)

        df = (8.0 if is_site else 10.0) if is_weekday else 0.0
        double_time_hrs = round((speed - df) - max(0.0, previous - df), 2) if speed > df else 0.0

        site_allowing = round(projects_map[proj]["site_rate"] * hrs * ratio, 2) if (do_calc_allow and proj in projects_map) else 0.0
        delta = round(speed - previous, 4)
        cert_allow = round(rates["cert_rate"] * delta * ratio, 2) if (do_calc_allow and emp_row["cert_allowance"]) else 0.0
        dirt_allow = round(rates["dirt_rate"] * delta * ratio, 2) if (do_calc_allow and emp_row["dirty_work"]) else 0.0
        height_allow = round(height_map[floor_idx] * delta * ratio, 2) if (do_calc_allow and emp_row["height_allowance"] and floor_idx > 0) else 0.0

        first_aid_allow = higher_qual_allow = travel_allow = meal_allow = 0.0
        if idx == no_of_loops and is_qualified and not is_leave:
            if emp_row["first_aid"] and do_calc_allow:
                first_aid_allow = round(rates["first_aid_rate"] * ratio, 2)
            if emp_row["confined_space"] and do_calc_allow:
                higher_qual_allow = round(rates["higher_qual_rate"] * ratio, 2)
            if emp_row["leading_hand"] and max_site_travel > 0:
                travel_allow = round(max_site_travel, 2)
            if emp_row["travel_allowance"] and site_meal_candidates:
                triggered = [m_rate for m_trig, m_rate in site_meal_candidates if speed >= m_trig]
                if triggered:
                    meal_allow = round(max(triggered), 2)

        results.append({
            "line_no": idx, "employee_name": emp_name,
            "date_worked": work_date.strftime("%Y-%m-%d"), "week_ending": week_ending.strftime("%Y-%m-%d"),
            "project": proj, "department": dept, "genre": genre, "hours": hrs,
            "ord_rdo_hrs": round(rdo_hrs, 2) if not is_leave else 0.0, "cum_speed": round(speed, 2),
            "overtime_1_5x": overtime_hrs, "double_time_2x": double_time_hrs, "site_allowance": site_allowing,
            "rdo_accrual": rdo_accrual, "rdo_pay_hrs": round(rdo_hrs, 2) if rdo_true else 0.0,
            "sick_pay_hrs": round(rdo_hrs, 2) if sick_true else 0.0,
            "public_holiday_hrs": round(rdo_hrs, 2) if pub_hol else 0.0,
            "holiday_pay_hrs": round(rdo_hrs, 2) if hol_true else 0.0,
            "cert_allowance": cert_allow, "dirt_allowance": dirt_allow,
            "first_aid_allowance": first_aid_allow, "higher_qual_allowance": higher_qual_allow,
            "travel_allowance": travel_allow, "meal_allowance": meal_allow, "height_allowance": height_allow,
            "floor_tier": "" if floor_label == "None" else floor_label, "emp_status": full_casual_part,
        })
    return results
