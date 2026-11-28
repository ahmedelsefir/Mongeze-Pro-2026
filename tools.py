"""Persistent local tools used by MongezAgent; no paid services are required."""

import ast
import csv
import json
import re
import threading
from datetime import date, datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MEMORY_PATH = BASE_DIR / "memory.json"
ORDERS_PATH = BASE_DIR / "orders.txt"
TASKS_PATH = BASE_DIR / "tasks.txt"
CLIENTS_PATH = BASE_DIR / "data.csv"
REMINDERS_PATH = BASE_DIR / "reminders.jsonl"
_DATA_LOCK = threading.Lock()


def _load_memory() -> dict:
    if not MEMORY_PATH.exists():
        return {"facts": [], "orders": []}
    try:
        with MEMORY_PATH.open("r", encoding="utf-8") as handle:
            memory = json.load(handle)
        if not isinstance(memory, dict):
            return {"facts": [], "orders": []}
        memory.setdefault("facts", [])
        memory.setdefault("orders", [])
        return memory
    except (json.JSONDecodeError, OSError):
        return {"facts": [], "orders": []}


def _save_memory(memory: dict) -> None:
    with MEMORY_PATH.open("w", encoding="utf-8") as handle:
        json.dump(memory, handle, ensure_ascii=False, indent=2)


def tool_get_services() -> str:
    """Return the requested services in concise Egyptian Arabic."""
    return "خدماتنا:\n• كاميرات\n• صيانة DVR\n• أنظمة تحكم\n• دش وشاشات"


def add_client(name: str, area: str, service: str) -> str:
    """Append a client to the existing CSV without replacing training data."""
    client = {
        "name": (name or "").strip(),
        "area": (area or "").strip(),
        "service": (service or "").strip(),
    }
    if not all(client.values()):
        return "لازم تبعت الاسم والمنطقة والخدمة عشان أسجل العميل."

    timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
    # Existing data.csv has the stable intent,question,answer training-data header.
    # New client entries use intent=عميل and a JSON object in question, so no old
    # rows or columns are rewritten and clients can be distinguished reliably.
    row = ["عميل", json.dumps(client, ensure_ascii=False), timestamp]
    with _DATA_LOCK:
        CLIENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        needs_header = not CLIENTS_PATH.exists() or CLIENTS_PATH.stat().st_size == 0
        with CLIENTS_PATH.open("a", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            if needs_header:
                writer.writerow(["intent", "question", "answer"])
            writer.writerow(row)
            handle.flush()
            import os
            os.fsync(handle.fileno())
    return f"تمام، سجلت العميل {client['name']} في {client['area']} لخدمة {client['service']}."


def _client_rows() -> list[dict[str, str]]:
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
    """List client jobs appended to data.csv today, using local time."""
    today = date.today().isoformat()
    jobs = [job for job in _client_rows() if str(job.get("timestamp", "")).startswith(today)]
    if not jobs:
        return "مفيش طلبات مسجلة لنهارده لحد دلوقتي."
    lines = [f"طلبات النهارده ({len(jobs)}):"]
    lines.extend(
        f"• {job.get('name', '—')} — {job.get('area', '—')} — {job.get('service', '—')}"
        for job in jobs
    )
    return "\n".join(lines)


def remind_me(text: str, time: str) -> str:
    """Persist a reminder locally as append-only JSON Lines."""
    clean_text = (text or "").strip()
    clean_time = (time or "").strip()
    if not clean_text:
        return "اكتبلي محتوى التذكير الأول."
    reminder = {
        "text": clean_text,
        "time": clean_time or "بدون ميعاد محدد",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with _DATA_LOCK:
        with REMINDERS_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(reminder, ensure_ascii=False) + "\n")
            handle.flush()
            import os
            os.fsync(handle.fileno())
    return f"حفظتلك التذكير: {clean_text} — {reminder['time']}"


def calculate_price(items) -> str:
    """Sum explicit item prices; never invent a price for an item."""
    if isinstance(items, dict):
        pairs = [(str(name), value) for name, value in items.items()]
    elif isinstance(items, (list, tuple)):
        pairs = [(str(index + 1), value) for index, value in enumerate(items)]
    else:
        pairs = []
        for part in re.split(r"[,،\n]+", str(items or "")):
            part = part.strip()
            if not part:
                continue
            match = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:جنيه|جنيهًا|جنيهات|جنيه مصري|EGP|LE)?\s*$", part, re.I)
            if match:
                label = part[:match.start()].strip(" :-–") or "بند"
                pairs.append((label, float(match.group(1))))
            else:
                return f"مش واضح سعر البند «{part}». ابعت كل بند ومعاه سعره؛ مش هافترض أسعار."

    if not pairs:
        return "ابعت البنود وأسعارها عشان أحسب الإجمالي."
    total = 0.0
    lines = []
    for label, amount in pairs:
        try:
            value = float(amount)
        except (TypeError, ValueError):
            return f"سعر «{label}» مش رقم واضح. ابعت الأسعار بالأرقام."
        if value < 0:
            return "الأسعار لازم تكون أرقام موجبة أو صفر."
        total += value
        lines.append(f"• {label}: {value:g} جنيه")
    return "التكلفة حسب الأسعار اللي بعتها:\n" + "\n".join(lines) + f"\nالإجمالي: {total:g} جنيه"


def tool_create_order(name: str, place: str, service: str) -> str:
    """Keep compatibility with older callers while storing new inquiries in CSV."""
    return add_client(name, place, service)


def tool_organize_tasks(task: str) -> str:
    """Append a personal task to the existing tasks.txt file."""
    clean_task = task.strip()
    if not clean_task:
        return "ابعت المهمة اللي عايز تنظمها."
    timestamp = datetime.now(timezone.utc).isoformat()
    with TASKS_PATH.open("a", encoding="utf-8") as handle:
        handle.write(f"[{timestamp}] {clean_task}\n")
        handle.flush()
        import os
        os.fsync(handle.fileno())
    return f"أضفت المهمة لقائمة الشغل:\n{clean_task}"


def tool_explain_code(code: str) -> str:
    """Provide a lightweight structural explanation without executing code."""
    clean_code = code.strip()
    if not clean_code:
        return "مفيش كود اتبعت عشان أشرحه."
    lines = [line.strip() for line in clean_code.splitlines() if line.strip()]
    result = ["شرح مبسط للكود (من غير تشغيله):"]
    for number, line in enumerate(lines, start=1):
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
    """Perform safe Python syntax diagnostics and request context for runtime bugs."""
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
        return (
            f"فيه خطأ نحوي مبدئي في Python عند {location}: {detail}.\n"
            "راجع النقطتين والأقواس وعلامات الاقتباس. ده فحص نحوي بس؛ ما شغلتش الكود.\n"
            f"```python\n{clean_code}\n```"
        )
    except (ValueError, TypeError):
        pass
    return (
        "الكود عدى فحص البنية النحوية الأساسية لـ Python، لكن محتاج رسالة الخطأ الكاملة "
        "والمدخلات والسلوك المتوقع لتحديد مشكلة التشغيل. ما شغلتش الكود.\n"
        f"```text\n{clean_code}\n```"
    )


def tool_remember(fact: str) -> str:
    """Save a personal fact in the existing memory.json store."""
    clean_fact = fact.strip()
    if not clean_fact:
        return "اكتب المعلومة اللي عايزني أحفظها."
    memory = _load_memory()
    memory.setdefault("facts", []).append({"fact": clean_fact, "timestamp": datetime.now(timezone.utc).isoformat()})
    _save_memory(memory)
    return f"حفظت المعلومة:\n{clean_fact}"


def tool_search_memory(query: str) -> str:
    """Search the existing JSON fact memory case-insensitively."""
    clean_query = (query or "").strip().casefold()
    memory = _load_memory()
    matches = []
    for item in memory.get("facts", []):
        value = item.get("fact", "") if isinstance(item, dict) else str(item)
        if not clean_query or clean_query in value.casefold():
            matches.append(value)
    if not matches:
        return f"مفيش معلومات محفوظة بتطابق: {query}" if clean_query else "مفيش معلومات محفوظة لحد دلوقتي."
    return "لقيت المعلومات دي في الذاكرة:\n- " + "\n- ".join(matches)
