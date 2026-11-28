# Mongez AI

منجز مساعد شخصي ذكي بواجهة Telegram وواجهة API مبنية على FastAPI. منطق المحادثة والتوجيه في `agent.py`، والتخزين والأدوات المحلية في `tools.py`. لا تحتاج الخدمة إلى Streamlit لتشغيلها.

## التثبيت والتشغيل

يتطلب Python 3.10 أو أحدث:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\\Scripts\\activate
python -m pip install -r requirements.txt
```

اضبط الأسرار في بيئة التشغيل، ولا تضع الرموز السرية في المستودع:

- `TELEGRAM_TOKEN`: مطلوب لتفعيل polling لبوت Telegram. عند عدم ضبطه يبدأ FastAPI وحده.
- `OWNER_TELEGRAM_IDS`: معرّف Telegram الرقمي للمالك (يمكن فصل عدة معرّفات بفواصل). توجد أيضاً مطابقة توافقية لاسم المستخدم القديم؛ يوصى بالاعتماد على المعرّف الرقمي.
- `PORT`: منفذ HTTP، افتراضياً `8000` (و`7860` في Docker/Hugging Face Spaces).

```bash
export TELEGRAM_TOKEN="YOUR_BOT_TOKEN"
export OWNER_TELEGRAM_IDS="123456789"
uvicorn bot:app --host 0.0.0.0 --port 8000
```

أو شغّل نقطة الدخول التوافقية:

```bash
python main.py
```

FastAPI lifespan يبدأ Telegram polling على حلقة asyncio التابعة للسيرفر، ويوقف polling والتطبيق بترتيب منظم عند الإغلاق. أوامر Telegram المنفصلة: `/start` و`/email` و`/services`، أما الرسائل النصية العادية فتمر عبر `MongezAgent`.

## API

- `GET /` فحص حالة الخدمة.
- `POST /chat` يستقبل `{ "prompt": "...", "session_id": "optional-session" }`. تُعامل جلسات HTTP كغير مالكة، ولا توجد مصادقة HTTP مفعّلة؛ أضف المصادقة وتحديد المعدل قبل إتاحته للعامة.

## قدرات المساعد والتخزين

يوجه `MongezAgent` الطلبات لتسجيل العملاء، عرض الخدمات، التذكيرات، حساب الأسعار الواردة من المستخدم، متابعة طلبات اليوم، المهام، التلخيص، الذاكرة المحلية، وشرح/فحص الكود دون تشغيله. عند نقص بيانات الطلب أو ميعاد التذكير، يحتفظ الوكيل بحالة متابعة منفصلة لكل `session_id` حتى الرسالة التالية.

البيانات محلية بجانب ملفات المشروع: بيانات العملاء في `data.csv`، التذكيرات في `reminders.jsonl`، المهام في `tasks.txt`، والذاكرة في `memory.json`. استخدم تخزيناً دائماً عند النشر في بيئة مؤقتة. لا تحفظ معلومات حساسة في الذاكرة المشتركة.

`main.py` لم يعد واجهة Streamlit؛ يشغّل خدمة FastAPI. ملفات Streamlit القديمة إن وجدت ليست جزءاً من مسار تشغيل البوت ولا تُثبت متطلباتها لتشغيل الخدمة.
