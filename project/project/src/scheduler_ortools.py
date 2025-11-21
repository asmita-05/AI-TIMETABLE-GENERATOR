# scheduler_ortools.py
# OR-Tools CP-SAT scheduler (runnable). Expects a folder "<base_dir>/data" with CSVs.
# Usage: python scheduler_ortools.py ..   (base_dir=".." so data folder is ../data)
from ortools.sat.python import cp_model
import csv, os, sys
from collections import defaultdict

def _read_csv(path):
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))

def generate(base_dir="."):
    """
    base_dir: project root (the function will look for base_dir/data/*csv)
    Returns: list of rows written to timetable.csv
    """
    data_dir = os.path.join(base_dir, "data")
    if not os.path.exists(data_dir):
        print("[ORTools] data folder not found:", data_dir)
        return []

    # Load CSVs (defensive)
    try:
        sections = _read_csv(os.path.join(data_dir, "sections.csv"))
        section_subject_map = _read_csv(os.path.join(data_dir, "section_subject_map.csv"))
        subjects = _read_csv(os.path.join(data_dir, "subjects.csv"))
        teachers = _read_csv(os.path.join(data_dir, "teachers.csv"))
        rooms = _read_csv(os.path.join(data_dir, "rooms.csv"))
        timeslots = _read_csv(os.path.join(data_dir, "timeslots.csv"))
    except Exception as e:
        print("[ORTools] CSV read error:", e)
        return []

    print("[ORTools] Loaded CSVs: sections={}, subjects={}, teachers={}, rooms={}, slots={}".format(
        len(sections), len(subjects), len(teachers), len(rooms), len(timeslots)
    ))

    # helper dicts
    sections_by_id = {s["section_id"]: s for s in sections}
    subjects_by_code = {s["subject_code"]: s for s in subjects}
    teacher_by_id = {t["teacher_id"]: t for t in teachers}
    all_rooms = [r["room_id"] for r in rooms]

    # timeslot ordering
    day_order = {"Monday":0,"Tuesday":1,"Wednesday":2,"Thursday":3,"Friday":4,"Saturday":5,"Sunday":6}
    timeslots_list = sorted(
        [(ts["slot_id"], ts.get("day",""), ts.get("start_time",""), ts.get("end_time","")) for ts in timeslots],
        key=lambda x: (day_order.get(x[1],99), x[2])
    )
    slot_ids = [s[0] for s in timeslots_list]
    slots_by_day = defaultdict(list)
    for sid, day, st, et in timeslots_list:
        slots_by_day[day].append(sid)

    # section -> list of subject codes (these subject codes SHOULD already be split per-section by subjects.csv & section_subject_map)
    sec_to_subjects = defaultdict(list)
    for r in section_subject_map:
        sec_to_subjects[r["section_id"]].append(r["subject_code"])

    # required slots (hours_per_week) and detect labs by subject name/code
    required_slots = {}
    is_lab = {}
    for s in subjects:
        code = s["subject_code"]
        try:
            h = int(float(s.get("hours_per_week","1")))
            if h <= 0: h = 1
        except:
            h = 1
        required_slots[code] = h
        name = s.get("subject_name","")
        # heuristics: PCS- prefix or "Lab" in name -> lab
        if code.upper().startswith("PCS") or "lab" in str(name).lower():
            is_lab[code] = True
        else:
            is_lab[code] = False

    # model
    model = cp_model.CpModel()

    # decision variables: x[(sec,sub,sid,room)]
    x = {}
    for sec, subs in sec_to_subjects.items():
        for sub in subs:
            # allowed rooms: prefer lab rooms if lab, else all rooms
            # detect lab rooms by rooms.csv room_type field
            lab_pref = is_lab.get(sub, False)
            allowed_rooms = []
            for r in rooms:
                typ = r.get("room_type","").strip().lower()
                rid = r["room_id"]
                if lab_pref and ("lab" in typ or "lab" in rid.lower()):
                    allowed_rooms.append(rid)
            if not allowed_rooms:  # fallback to all rooms
                allowed_rooms = all_rooms.copy()
            for sid in slot_ids:
                for room in allowed_rooms:
                    x[(sec, sub, sid, room)] = model.NewBoolVar(f"x_{sec}_{sub}_{sid}_{room}")

    # assign_count per (sec,sub)
    assign_count = {}
    for sec, subs in sec_to_subjects.items():
        for sub in subs:
            ub = required_slots.get(sub, 1)
            v = model.NewIntVar(0, ub, f"count_{sec}_{sub}")
            assign_count[(sec,sub)] = v
            model.Add(v == sum(x[(sec,sub,sid,room)] for sid in slot_ids for room in all_rooms if (sec,sub,sid,room) in x))

    # enforce equality to required slots (try exact)
    for (sec,sub), v in assign_count.items():
        req = required_slots.get(sub,1)
        model.Add(v == req)

    # section: at most one class per slot
    for sec, subs in sec_to_subjects.items():
        for sid in slot_ids:
            model.Add(sum(x[(sec, sub, sid, room)] for sub in subs for room in all_rooms if (sec,sub,sid,room) in x) <= 1)

    # room: single use per slot
    for room in all_rooms:
        for sid in slot_ids:
            model.Add(sum(x[(sec,sub,sid,room)] for sec in sec_to_subjects for sub in sec_to_subjects[sec] if (sec,sub,sid,room) in x) <= 1)

    # teacher: each subject in subjects.csv has teacher_id assigned (we split per-section); ensure teacher not double-booked
    subject_teacher = {s["subject_code"]: s.get("teacher_id","") for s in subjects}
    for t_id in teacher_by_id:
        for sid in slot_ids:
            model.Add(sum(
                x[(sec, sub, sid, room)]
                for sec in sec_to_subjects
                for sub in sec_to_subjects[sec]
                if subject_teacher.get(sub,"") == t_id
                for room in all_rooms
                if (sec,sub,sid,room) in x
            ) <= 1)

    # bonus: prefer consecutive slots for subjects that might be double (not enforced)
    bonus_terms = []
    # If a subject has hours_per_week >=2, encourage pairing on same day
    for sec in sec_to_subjects:
        for sub in sec_to_subjects[sec]:
            if required_slots.get(sub,0) < 2:
                continue
            for day, sids in slots_by_day.items():
                for i in range(len(sids)-1):
                    s1, s2 = sids[i], sids[i+1]
                    # b1 true iff sub assigned at s1 (any room)
                    b1 = model.NewBoolVar(f"b1_{sec}_{sub}_{s1}")
                    b2 = model.NewBoolVar(f"b2_{sec}_{sub}_{s2}")
                    model.Add(sum(x[(sec,sub,s1, r)] for r in all_rooms if (sec,sub,s1,r) in x) >= 1).OnlyEnforceIf(b1)
                    model.Add(sum(x[(sec,sub,s1, r)] for r in all_rooms if (sec,sub,s1,r) in x) == 0).OnlyEnforceIf(b1.Not())
                    model.Add(sum(x[(sec,sub,s2, r)] for r in all_rooms if (sec,sub,s2,r) in x) >= 1).OnlyEnforceIf(b2)
                    model.Add(sum(x[(sec,sub,s2, r)] for r in all_rooms if (sec,sub,s2,r) in x) == 0).OnlyEnforceIf(b2.Not())
                    y = model.NewBoolVar(f"yy_{sec}_{sub}_{s1}_{s2}")
                    model.Add(y <= b1)
                    model.Add(y <= b2)
                    model.Add(b1 + b2 - y <= 1)
                    bonus_terms.append(y)

    # objective: maximize total assigned (big weight) + bonus terms
    total_assigned = []
    for v in assign_count.values():
        total_assigned.append(v)
    if total_assigned:
        obj = 1000 * sum(total_assigned)
        if bonus_terms:
            obj = obj + sum(bonus_terms)
        model.Maximize(obj)

    # solver
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 30.0
    solver.parameters.num_search_workers = max(1, os.cpu_count() or 1)
    status = solver.Solve(model)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        print("[ORTools] No feasible solution:", status)
        return []

    # extract rows
    rows = []
    for sec in sec_to_subjects:
        for sub in sec_to_subjects[sec]:
            subj_info = subjects_by_code.get(sub, {})
            t_id = subj_info.get("teacher_id", "")
            t_name = teacher_by_id.get(t_id, {}).get("teacher_name","")
            for sid, day, st, et in timeslots_list:
                for room in all_rooms:
                    key = (sec, sub, sid, room)
                    if key not in x:
                        continue
                    try:
                        val = solver.Value(x[key])
                    except Exception:
                        val = 0
                    if val == 1:
                        rows.append({
                            "section_id": sec,
                            "section_name": sections_by_id.get(sec, {}).get("section_name", sec),
                            "subject_code": sub,
                            "subject_name": subj_info.get("subject_name", sub),
                            "teacher_id": t_id,
                            "teacher_name": t_name,
                            "room_id": room,
                            "slot_id": sid,
                            "day": day,
                            "start_time": st,
                            "end_time": et
                        })

    # write csv
    out_path = os.path.join(data_dir, "timetable.csv")
    if rows:
        fieldnames = list(rows[0].keys())
        with open(out_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            for r in rows:
                w.writerow(r)
        print("[ORTools] timetable.csv written:", out_path)
    else:
        print("[ORTools] No rows produced")

    return rows

if __name__ == "__main__":
    # allow running from src directory: pass ".." to look at ../data
    base = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.abspath("..")
    print("[ORTools] Running with base_dir:", base)
    r = generate(base)
    print("[ORTools] Done. Rows:", len(r))
