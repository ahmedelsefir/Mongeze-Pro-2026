"""Persistent tools used by MongezAgent; facts are stored in Supabase."""

import ast
import csv
import json
import os
import re
import threading
from datetime import date, datetime
from pathlib import Path

from supabase_memory import clean_plain_text, save_fact, search_facts

BASE_DIR = Path(__file__).resolve().parent
MEMORY_PATH = BASE_DIR / "memory.json"  # Kept for legacy file compatibility; new facts use agent_facts.
ORDERS_PATH = BASE_DIR / "orders.txt"
TASKS_PATH = BASE_DIR / "tasks.txt"
CLIENTS_PATH = BASE_DIR / "data.csv"
REMINDERS_PATH = BASE_DIR / "reminders.jsonl"
_DATA_LOCK = threading.RLock()
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _normalize_digits(value: str) -> str:
    return str(value).translate(_ARABIC_DIGITS)


def _local_timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def tool_get_services() -> str:
    return "خدماتنا:\n• كاميرات\n• صيانة DVR\n• أنظمة تحكم\n• دش وشاشات"


def add_client(name: str, area: str, service: str) -> str:
    client = {"name": (name or "").strip(), "area": (area or "").strip(), "service": (service or "").strip()}
    if not all(client.values()):
        return "لازم تبعت الاسم والمنطقة والخدمة عشان أسجل العميل."
    row = ["عميل", json.dumps(client, ensure_ascii=False), _local_timestamp()]
    with _DATA_LOCK:
        CLIENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        needs_header = not CLIENTS_PATH.exists() or CLIENTS_PATH.stat().st_size == 0
        with CLIENTS_PATH.open("a", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            if needs_header:
                writer.writerow(["intent", "question", "answer"])
            writer.writerow(row)
            handle.flush()
            os.fsync(handle.fileno())
    return f"تمام، سجلت العميل {client['name']} في {client['area']} لخدمة {client['service']}."


def _client_rows() -> list[dict[str, str]]:
    with _DATA_LOCK:
        if not CLIENTS_PATH.exists():
            return []
        clients = []
        try:
            with CLIENTS_PATH.open("r", encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle):
                    if row.get("intent") != "عميل":
                        continue
                    try:
                        client = json.loads(row.get("question", "{}"))
                    except json.JSONDecodeError:
                        continue
                    if isinstance(client, dict):
                        client["timestamp"] = row.get("answer", "")
                        clients.append(client)
        except (OSError, csv.Error):
            return []
        return clients


def list_today_jobs() -> str:
    today = date.today().isoformat()
    jobs = [job for job in _client_rows() if str(job.get("timestamp", "")).startswith(today)]
    if not jobs:
        return "مفيش طلبات مسجلة لنهارده لحد دلوقتي."
    lines = [f"طلبات النهارده ({len(jobs)}):"]
    lines.extend(f"• {job.get('name', '—')} — {job.get('area', '—')} — {job.get('service', '—')}" for job in jobs)
    return "\n".join(lines)


def remind_me(text: str, time: str) -> str:
    clean_text = _normalize_digits((text or "").strip())
    clean_time = _normalize_digits((time or "").strip())
    if not clean_text:
        return "اكتبلي محتوى التذكير الأول."
    reminder = {"text": clean_text, "time": clean_time or "بدون ميعاد محدد", "created_at": _local_timestamp()}
    with _DATA_LOCK:
        REMINDERS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with REMINDERS_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(reminder, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    return f"حفظتلك التذكير: {clean_text} — {reminder['time']}"


def list_reminders() -> str:
    with _DATA_LOCK:
        if not REMINDERS_PATH.exists():
            return "مفيش تذكيرات مسجلة لحد دلوقتي."
        reminders = []
        try:
            with REMINDERS_PATH.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(item, dict) and item.get("text"):
                        reminders.append(item)
        except OSError:
            return "تعذر قراءة التذكيرات حالياً."
    if not reminders:
        return "مفيش تذكيرات مسجلة لحد دلوقتي."
    return "التذكيرات المسجلة:\n" + "\n".join(
        f"• {item.get('text', '')} — {item.get('time', 'بدون ميعاد محدد')}" for item in reminders
    )


def calculate_price(items) -> str:
    if isinstance(items, dict):
        pairs = [(str(name), value) for name, value in items.items()]
    elif isinstance(items, (list, tuple)):
        pairs = [(str(index + 1), value) for index, value in enumerate(items)]
    else:
        normalized = _normalize_digits(str(items or ""))
        pairs = []
        for part in re.split(r"[,،\n]+", normalized):
            part = part.strip()
            if not part:
                continue
            match = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:جنيه|جنيهًا|جنيهات|جنيه مصري|EGP|LE)?\s*$", part, re.I)
            if not match:
                return f"مش واضح سعر البند «{part}». ابعت كل بند ومعاه سعره؛ مش هافترض أسعار."
            label = part[:match.start()].strip(" :-–") or "بند"
            pairs.append((label, float(match.group(1)))
            )
    if not pairs:
        return "ابعت البنود وأسعارها عشان أحسب الإجمالي."
    total, lines = 0.0, []
    for label, amount in pairs:
        try:
            value = float(_normalize_digits(str(amount)))
        except (TypeError, ValueError):
            return f"سعر «{label}» مش رقم واضح. ابعت الأسعار بالأرقام."
        if value < 0:
            return "الأسعار لازم تكون أرقام موجبة أو صفر."
        total += value
        lines.append(f"💰 {label}: {value:g} جنيه")
    return "التكلفة حسب الأسعار اللي بعتها:\n" + "\n".join(lines) + f"\nالإجمالي: {total:g} جنيه"


def tool_organize_tasks(task: str) -> str:
    clean_task = _normalize_digits((task or "").strip())
    if not clean_task:
        return "ابعت المهمة اللي عايز تنظمها."
    with _DATA_LOCK:
        TASKS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with TASKS_PATH.open("a", encoding="utf-8") as handle:
            handle.write(f"[{_local_timestamp()}] {clean_task}\n")
            handle.flush()
            os.fsync(handle.fileno())
    return f"أضفت المهمة لقائمة الشغل:\n{clean_task}"


def list_tasks() -> str:
    with _DATA_LOCK:
        if not TASKS_PATH.exists():
            return "مفيش مهام مسجلة لحد دلوقتي."
        try:
            lines = [line.strip() for line in TASKS_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
        except OSError:
            return "تعذر قراءة المهام حالياً."
    if not lines:
        return "مفيش مهام مسجلة لحد دلوقتي."
    return "المهام المسجلة:\n" + "\n".join(f"• {_normalize_digits(line)}" for line in lines)


def tool_explain_code(code: str) -> str:
    clean_code = code.strip()
    if not clean_code:
        return "مفيش كود اتبعت عشان أشرحه."
    result = ["شرح مبسط للكود (من غير تشغيله):"]
    for number, line in enumerate((line.strip() for line in clean_code.splitlines() if line.strip()), 1):
        if line.startswith(("#", "//")):
            description = "تعليق توضيحي."
        elif line.startswith(("def ", "async def ")):
            description = "تعريف دالة قابلة للاستدعاء."
        elif line.startswith("class "):
            description = "تعريف صنف يجمع بيانات وسلوكاً."
        elif line.startswith(("for ", "while ")):
            description = "حلقة تكرار."
        elif line.startswith(("if ", "elif ", "else")):
            description = "فرع أو شرط للتحكم في التنفيذ."
        elif line.startswith(("import ", "from ")):
            description = "استيراد مكتبة أو مكوّن."
        elif line.startswith("return "):
            description = "إرجاع نتيجة من الدالة."
        elif "=" in line:
            description = "تعيين قيمة لمتغير أو خاصية."
        else:
            description = "تعليمة؛ تفسيرها الدقيق يعتمد على سياق البرنامج."
        result.append(f"{number}. `{line}` — {description}")
    result.append("ما شغلتش الكود. ابعت اللغة والسياق لو عايز شرح أعمق.")
    return "\n".join(result)


def tool_fix_code(code: str) -> str:
    clean_code = code.strip()
    if not clean_code:
        return "مفيش كود اتبعت عشان أراجعه."
    try:
        ast.parse(clean_code)
    except SyntaxError as error:
        location = f"السطر {error.lineno or '?'}"
        if error.offset:
            location += f"، العمود {error.offset}"
        detail = error.msg or "خطأ نحوي"
        return f"فيه خطأ نحوي مبدئي في Python عند {location}: {detail}.\nراجع النقطتين والأقواس وعلامات الاقتباس. ده فحص نحوي بس؛ ما شغلتش الكود.\n```python\n{clean_code}\n```"
    except (ValueError, TypeError):
        pass
    return f"الكود عدى فحص البنية النحوية الأساسية لـ Python، لكن محتاج رسالة الخطأ الكاملة والمدخلات والسلوك المتوقع لتحديد مشكلة التشغيل. ما شغلتش الكود.\n```text\n{clean_code}\n```"


def tool_remember(fact: str) -> str:
    clean_fact = clean_plain_text(_normalize_digits((fact or "").strip()))
    if not clean_fact:
        return "لم أحفظ المعلومة: النص فارغ أو يحتوي وسوم تفكير/أداة داخلية. أرسل حقيقة عادية من فضلك."
    row = save_fact(clean_fact, metadata={"source": "remember_tool"})
    return f"حفظت المعلومة في ذاكرة Supabase:\n{row['content']}"


def tool_search_memory(query: str) -> str:
    clean_query = clean_plain_text(_normalize_digits((query or "").strip())).casefold()
    matches = [value for value in search_facts(query) if not clean_query or clean_query in _normalize_digits(value).casefold()]
    if not matches:
        return f"مفيش معلومات محفوظة بتطابق: {query}" if clean_query else "مفيش معلومات محفوظة لحد دلوقتي."
    return "لقيت المعلومات دي في الذاكرة:\n- " + "\n- ".join(matches)
