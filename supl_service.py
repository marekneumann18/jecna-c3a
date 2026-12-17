import json
import os
import re
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta
import hashlib

API_URL = "https://jecnarozvrh.jzitnik.dev/versioned/v3"
CONFIG_FILE = os.path.join(os.path.dirname(__file__), "config.json")
TIMETABLE_FILE = os.path.join(os.path.dirname(__file__), "timetable_c3a.json")

# Persistent notification state (which phase of a day was already sent).
# Must survive between runs -> tracked in git and committed back by the workflow.
# Override with SUPL_STATE_FILE (used by tests / alternative deployments).
STATE_FILE = os.environ.get("SUPL_STATE_FILE") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "state", "supl_state.json"
)
STATE_KEEP_DAYS = 21

PERIOD_TIMES = [
    ("1. hodina", "07:30 – 08:15"),
    ("2. hodina", "08:25 – 09:10"),
    ("3. hodina", "09:20 – 10:05"),
    ("4. hodina", "10:20 – 11:05"),
    ("5. hodina", "11:15 – 12:00"),
    ("6. hodina", "12:10 – 12:55"),
    ("7. hodina", "13:05 – 13:50"),
    ("8. hodina", "14:00 – 14:45"),
    ("9. hodina", "14:50 – 15:35"),
    ("10. hodina", "15:40 – 16:25"),
]

WEEKDAYS_CZ = {
    0: "Pondělí",
    1: "Úterý",
    2: "Středa",
    3: "Čtvrtek",
    4: "Pátek",
    5: "Sobota",
    6: "Neděle"
}


def load_timetable():
    if os.path.exists(TIMETABLE_FILE):
        try:
            with open(TIMETABLE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"Chyba při čtení timetable_c3a.json: {e}")
    return {}


def load_config():
    cfg = {
        "target_class": "C3a",
        "discord_webhook_url": "",
        "check_interval_seconds": 300,
        "port": 8080,
        "notify_on_in_work": True,
        "selected_group": "all"
    }
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            print(f"Chyba při čtení config.json: {e}")

    env_webhook = os.environ.get("DISCORD_WEBHOOK_URL")
    if env_webhook:
        cfg["discord_webhook_url"] = env_webhook.strip()

    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"Chyba při ukládání config.json: {e}")


def load_state():
    """Načte, co už bylo odesláno.

    Formát: {datum: {"sent": {"in_work", "final"}, "final_hash": str|None}}
    Umí přečíst i starší formát (seznam fází) — viz verze 1.
    """
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        raw_days = data.get("days", data) if isinstance(data, dict) else {}
        state = {}
        for date_key, value in raw_days.items():
            if isinstance(value, list):
                state[date_key] = {"sent": set(value), "final_hash": None}
            elif isinstance(value, str):
                state[date_key] = {"sent": {value}, "final_hash": None}
            elif isinstance(value, dict):
                state[date_key] = {
                    "sent": set(value.get("sent") or []),
                    "final_hash": value.get("final_hash"),
                }
        return state
    except Exception as e:
        print(f"Chyba při čtení stavu {STATE_FILE}: {e}")
        return {}


def save_state(state):
    """Uloží stav odesílání (staré dny se zahazují, soubor zůstává malý)."""
    try:
        parent = os.path.dirname(STATE_FILE)
        if parent:
            os.makedirs(parent, exist_ok=True)
        cutoff = (datetime.now() - timedelta(days=STATE_KEEP_DAYS)).strftime("%Y-%m-%d")
        days = {}
        for date_key, entry in sorted(state.items()):
            if date_key < cutoff:
                continue
            sent = sorted(entry.get("sent") or [])
            final_hash = entry.get("final_hash")
            if not sent and not final_hash:
                continue
            days[date_key] = {"sent": sent}
            if final_hash:
                days[date_key]["final_hash"] = final_hash
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"version": 2, "days": days}, f, indent=2, ensure_ascii=False)
            f.write("\n")
    except Exception as e:
        print(f"Chyba při ukládání stavu {STATE_FILE}: {e}")


def format_czech_date(date_str):
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        w_name = WEEKDAYS_CZ.get(dt.weekday(), "")
        return f"{w_name} {dt.day}. {dt.month}. {dt.year}"
    except Exception:
        return date_str


def format_regular_lesson(lesson_data):
    if not lesson_data:
        return None
    if isinstance(lesson_data, list):
        parts = []
        for item in lesson_data:
            g = f"[{item.get('group', '')}]" if item.get('group') else ""
            parts.append(f"{g} {item.get('subject')} ({item.get('teacher')}, uč. {item.get('room')})")
        return " / ".join(parts)
    elif isinstance(lesson_data, dict):
        return f"{lesson_data.get('subject')} ({lesson_data.get('teacher')}, uč. {lesson_data.get('room')})"
    return str(lesson_data)


def fetch_raw_api_data():
    req = urllib.request.Request(
        API_URL,
        headers={"User-Agent": "JecnaSuplMonitor/1.0 (Student Tool for C3a)"}
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_schedule_for_class(raw_data, target_class="C3a"):
    status = raw_data.get("status", {})
    schedule_data = raw_data.get("schedule", {})
    announcements = raw_data.get("announcements", {})
    timetable_info = load_timetable()
    tt_days = timetable_info.get("timetable", {})
    subjects_map = timetable_info.get("subjects", {})

    parsed_days = []
    today_str = datetime.now().strftime("%Y-%m-%d")

    for date_key, day_data in schedule_data.items():
        if date_key < today_str:
            continue
        info = day_data.get("info", {})
        in_work = info.get("inWork", False)
        all_changes = day_data.get("changes", {})
        c3a_changes = all_changes.get(target_class, [None] * 10)
        takes_place = day_data.get("takesPlace", "") or ""
        absence = day_data.get("absence", []) or []
        reserved_rooms = day_data.get("reservedRooms", []) or []
        day_announcements = announcements.get(date_key, []) or []

        # Determine weekday 0..6
        try:
            dt = datetime.strptime(date_key, "%Y-%m-%d")
            w_idx = str(dt.weekday())
        except Exception:
            w_idx = "-1"

        regular_day_timetable = tt_days.get(w_idx, {}).get("periods", {})

        # Find specific changes for target class
        changes_list = []
        for period_idx, cell in enumerate(c3a_changes):
            p_num = period_idx + 1
            p_label, p_time = PERIOD_TIMES[period_idx]
            reg_lesson = regular_day_timetable.get(str(p_num))
            reg_lesson_formatted = format_regular_lesson(reg_lesson)

            if cell is not None:
                text = cell.get("text", "").strip()
                bg = cell.get("backgroundColor", "")
                fg = cell.get("foregroundColor", "")

                # Detect type of change
                change_type = "substitute"
                lower_text = text.lower()
                if "odpadá" in lower_text:
                    change_type = "cancelled"
                elif "exkurze" in lower_text or "akce" in lower_text or "úklid" in lower_text:
                    change_type = "event"
                elif "spoj" in lower_text:
                    change_type = "merged"
                elif "změna uč" in lower_text or "posun" in lower_text or "přesun" in lower_text:
                    change_type = "room_change"

                changes_list.append({
                    "period_index": p_num,
                    "period_label": p_label,
                    "period_time": p_time,
                    "regular_lesson": reg_lesson,
                    "regular_formatted": reg_lesson_formatted,
                    "raw_text": text,
                    "clean_text": " ".join(text.split()),
                    "bg_color": bg,
                    "fg_color": fg,
                    "type": change_type
                })

        # Check if target class is mentioned in takes_place
        class_pattern = rf"\b{re.escape(target_class)}\b"
        class_actions = []
        other_actions = []

        if takes_place:
            for line in takes_place.split("\n"):
                line = line.strip()
                if not line:
                    continue
                if re.search(class_pattern, line, re.IGNORECASE):
                    class_actions.append(line)
                else:
                    other_actions.append(line)

        has_changes = len(changes_list) > 0 or len(class_actions) > 0

        # Build state hash to detect modifications
        state_repr = json.dumps({
            "in_work": in_work,
            "changes": changes_list,
            "class_actions": class_actions
        }, sort_keys=True)
        day_hash = hashlib.md5(state_repr.encode("utf-8")).hexdigest()

        # Build complete 10-periods grid with regular lesson info
        periods_grid = []
        for idx in range(10):
            p_num = idx + 1
            reg_lesson = regular_day_timetable.get(str(p_num))
            change_obj = next((c for c in changes_list if c["period_index"] == p_num), None)

            periods_grid.append({
                "period": p_num,
                "label": PERIOD_TIMES[idx][0],
                "time": PERIOD_TIMES[idx][1],
                "regular": reg_lesson,
                "regular_formatted": format_regular_lesson(reg_lesson),
                "change": change_obj
            })

        parsed_days.append({
            "date": date_key,
            "formatted_date": format_czech_date(date_key),
            "in_work": in_work,
            "has_changes": has_changes,
            "changes": changes_list,
            "class_actions": class_actions,
            "all_actions": other_actions,
            "full_takes_place": takes_place,
            "absence": absence,
            "announcements": day_announcements,
            "day_hash": day_hash,
            "periods_grid": periods_grid
        })

    return {
        "status": status,
        "target_class": target_class,
        "subjects": subjects_map,
        "last_checked": datetime.now().strftime("%d.%m.%Y %H:%M:%S"),
        "days": parsed_days
    }


def _extract_regular_subjects(reg_lesson):
    if not reg_lesson:
        return ""
    if isinstance(reg_lesson, list):
        subjects = []
        for item in reg_lesson:
            subj = item.get("subject")
            if subj and subj not in subjects:
                subjects.append(subj)
        return "/".join(subjects)
    if isinstance(reg_lesson, dict):
        return reg_lesson.get("subject", "")
    return ""


def format_change_text_for_discord(ch):
    text = ch.get("clean_text", "").strip()
    if not text:
        return ""

    # If cell only contains teacher info like "(Su)", prepend regular subject for context
    if text.startswith("("):
        reg_subj = _extract_regular_subjects(ch.get("regular_lesson"))
        if reg_subj:
            text = f"{reg_subj} {text}"

    # Replace Teacher(OriginalTeacher)+ or Teacher(OriginalTeacher) -> **Teacher** za OriginalTeacher
    text = re.sub(
        r"\b([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][a-záčďéěíňóřšťúůýž]{1,2})\(([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽa-záčďéěíňóřšťúůýž,]+)\)\+?",
        r"• **\1** za \2",
        text
    )

    # Highlight standalone substitute teacher marker like "Hr+" -> "• **Hr**"
    text = re.sub(
        r"\b([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][a-záčďéěíňóřšťúůýž]{1,2})\+",
        r"• **\1**",
        text
    )

    # Clean up action tags
    text = re.sub(r"\bodpadá\b", "— **ODPADÁ**", text, flags=re.IGNORECASE)
    text = re.sub(r"\bspoj\.?", "*(spojeno)*", text, flags=re.IGNORECASE)
    text = re.sub(r"\bzměna uč\.?", "*(změna učebny)*", text, flags=re.IGNORECASE)
    text = re.sub(r"\bposun\b", "*(posun)*", text, flags=re.IGNORECASE)

    # Separate 1/2 ... 2/2 ... halves cleanly if both appear in one cell
    if "1/2" in text and "2/2" in text:
        text = re.sub(r"\s+(2/2\b)", r" | \1", text)

    # Collapse whitespace and clean duplicate bullets
    text = " ".join(text.split())
    text = text.replace("• •", "•")
    return text


def group_consecutive_changes(changes):
    """Groups consecutive periods that have identical change text and type."""
    if not changes:
        return []

    sorted_changes = sorted(changes, key=lambda c: c["period_index"])
    groups = []

    for ch in sorted_changes:
        p_times = ch.get("period_time", "").replace("–", "-").split("-")
        start_t = p_times[0].strip() if p_times else ""
        end_t = p_times[-1].strip() if len(p_times) > 1 else start_t

        if (
            groups
            and ch["period_index"] == groups[-1]["end_period"] + 1
            and ch["clean_text"] == groups[-1]["clean_text"]
            and ch["type"] == groups[-1]["type"]
        ):
            groups[-1]["end_period"] = ch["period_index"]
            groups[-1]["end_time"] = end_t
        else:
            groups.append({
                "start_period": ch["period_index"],
                "end_period": ch["period_index"],
                "start_time": start_t,
                "end_time": end_t,
                "clean_text": ch["clean_text"],
                "type": ch["type"],
                "sample": ch,
            })

    return groups


def create_discord_payload(day_info, target_class="C3a", is_test=False, is_update=False):
    date_str = day_info["formatted_date"]
    in_work = day_info["in_work"]
    has_changes = day_info["has_changes"]
    changes = day_info["changes"]
    class_actions = day_info["class_actions"]

    if not has_changes:
        color = 0x2ECC71  # Green
    elif in_work:
        color = 0xF39C12  # Orange
    else:
        color = 0x3498DB  # Blue

    test_prefix = "🧪 [TEST] " if is_test else ""
    work_prefix = "⚠️ " if (in_work and has_changes) else ""
    update_prefix = "🔄 " if is_update else ""
    title = f"{test_prefix}{work_prefix}{update_prefix}Suplování {target_class} • {date_str}"

    lines = []
    for grp in group_consecutive_changes(changes):
        if grp["start_period"] == grp["end_period"]:
            p_label = f"**{grp['start_period']}. hod**"
        else:
            p_label = f"**{grp['start_period']}.–{grp['end_period']}. hod**"

        time_span = f"`{grp['start_time']}–{grp['end_time']}`" if grp["start_time"] else ""
        formatted_text = format_change_text_for_discord(grp["sample"])

        ch_type = grp["type"]
        if ch_type == "cancelled":
            icon = "🔴"
        elif ch_type == "event":
            icon = "🚩"
        elif ch_type in ("merged", "room_change"):
            icon = "🔵"
        else:
            icon = "🟡"

        lines.append(f"{icon} {p_label} {time_span} • {formatted_text}")

    fields = []
    if class_actions:
        actions_formatted = "\n".join(f"🚩 {act}" for act in class_actions)
        fields.append({
            "name": "📌 Akce třídy",
            "value": actions_formatted,
            "inline": False
        })

    if lines:
        description = "\n".join(lines)
    elif class_actions:
        description = None
    else:
        description = "✅ Žádné suplování — učí se podle běžného rozvrhu."

    if is_update and description:
        description = f"*🔄 Finální rozvrh byl po zveřejnění změněn.*\n\n{description}"

    footer_text = "⚠️ Předběžný rozvrh (v přípravě) • SPŠE Ječná" if in_work else "SPŠE Ječná"

    embed = {
        "title": title,
        "color": color,
        "footer": {"text": footer_text},
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    }
    if description:
        embed["description"] = description
    if fields:
        embed["fields"] = fields

    return {
        "username": f"Ječná Supl – {target_class}",
        "embeds": [embed]
    }


def send_discord_webhook(webhook_url, payload):
    if not webhook_url or not webhook_url.startswith("http"):
        return False, "Není nastavena platná Discord Webhook URL"

    try:
        data_bytes = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            webhook_url,
            data=data_bytes,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "JecnaSuplNotifier/1.0"
            }
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status in (200, 204):
                return True, "Odesláno úspěšně"
            return False, f"Discord vrátil stavový kód: {resp.status}"
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="ignore")
        return False, f"Chyba Discord HTTP {e.code}: {err_msg}"
    except Exception as e:
        return False, f"Chyba při odesílání na Discord: {str(e)}"


def check_and_notify_changes(force_notify=False, dry_run=False):
    """Zkontroluje suplování a pošle omezený počet zpráv na den a třídu.

    Fáze dne: "in_work" (předběžný rozvrh v přípravě) a "final" (hotový rozvrh).
    Každá fáze se odešle jen jednou; u finálního rozvrhu navíc jednou pro
    každou další změnu obsahu (notify_on_final_update). Stav přežívá mezi
    spuštěními ve STATE_FILE.
    """
    cfg = load_config()
    webhook_url = cfg.get("discord_webhook_url", "").strip()
    target_class = cfg.get("target_class", "C3a")
    notify_on_in_work = cfg.get("notify_on_in_work", True)
    notify_on_final_update = cfg.get("notify_on_final_update", True)

    notified = load_state()

    raw_data = fetch_raw_api_data()
    parsed = parse_schedule_for_class(raw_data, target_class=target_class)

    sent_count = 0
    notifications_log = []

    for day in parsed["days"]:
        date_key = day["date"]
        day_hash = day["day_hash"]
        in_work = day["in_work"]
        has_changes = day["has_changes"]

        phase = "in_work" if in_work else "final"
        entry = notified.setdefault(date_key, {"sent": set(), "final_hash": None})
        sent_phases = entry["sent"]
        final_sent = "final" in sent_phases
        final_changed = bool(entry.get("final_hash")) and entry["final_hash"] != day_hash

        should_send = False
        is_update = False

        if force_notify:
            should_send, reason = True, "test (--force)"
        elif in_work:
            if not has_changes:
                reason = f"žádné změny pro {target_class}"
            elif not notify_on_in_work:
                sent_phases.add("in_work")  # příprava vypnutá -> neposílat, jen si to poznamenat
                reason = "příprava je vypnutá (notify_on_in_work=false)"
            elif "in_work" in sent_phases:
                reason = "předběžný rozvrh už byl odeslán"
            else:
                should_send, reason = True, "předběžný rozvrh (v přípravě)"
        else:  # finální rozvrh
            if not final_sent:
                if not has_changes:
                    reason = f"žádné změny pro {target_class}"
                else:
                    should_send, reason = True, "finální rozvrh"
            elif final_changed and notify_on_final_update:
                should_send, is_update = True, True
                reason = "finální rozvrh se po zveřejnění změnil"
            elif not has_changes:
                reason = f"žádné změny pro {target_class}"
            else:
                reason = "finální rozvrh už byl odeslán"

        if not should_send:
            notifications_log.append(f"{date_key}: přeskočeno — {reason}")
            continue

        payload = create_discord_payload(
            day, target_class=target_class, is_test=force_notify, is_update=is_update
        )

        if dry_run:
            title = payload["embeds"][0].get("title", "")
            notifications_log.append(f"{date_key}: [DRY-RUN] poslalo by se „{title}“ ({reason})")
            continue

        if not webhook_url:
            notifications_log.append(f"{date_key}: změna nalezena, ale chybí Discord Webhook URL")
            continue

        ok, msg = send_discord_webhook(webhook_url, payload)
        if ok:
            sent_count += 1
            if not force_notify:
                sent_phases.add(phase)
                if phase == "final":
                    entry["final_hash"] = day_hash
            notifications_log.append(f"{date_key}: odesláno ({reason})")
        else:
            # při chybě se stav neukládá -> zkusí se to při další kontrole
            notifications_log.append(f"{date_key}: chyba odeslání ({msg})")

    if not dry_run:
        save_state(notified)

    return {
        "sent_count": sent_count,
        "logs": notifications_log,
        "parsed_data": parsed
    }


if __name__ == "__main__":
    import sys
    args = sys.argv[1:]
    force = "--force" in args
    dry_run = "--dry-run" in args

    cfg = load_config()
    print(f"Spouštím kontrolu suplování pro C3a... (stav: {STATE_FILE})")
    print(f"Discord webhook: {'nastaven' if cfg.get('discord_webhook_url') else 'CHYBÍ (nastav DISCORD_WEBHOOK_URL)'}")
    res = check_and_notify_changes(force_notify=force, dry_run=dry_run)
    print(f"Výsledek: odesláno {res['sent_count']} notifikací.")
    for l in res["logs"]:
        print(f" - {l}")

    # Testovací režim má ověřit webhook -> když nic neodešlo, spadni (v Actions to je červený křížek).
    if force and not dry_run and res["sent_count"] == 0:
        print("CHYBA: testovací režim neodeslal žádnou zprávu — zkontroluj DISCORD_WEBHOOK_URL.")
        sys.exit(1)
