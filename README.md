## التثبيت والتشغيل

يتطلب Python 3.10 أو أحدث:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\\Scripts\\activate
python -m pip install -r requirements.txt
```

اضبط الأسرار في بيئة التشغيل، ولا تضع الرموز السرية في المستودع:

- `TELEGRAM_TOKEN`: مطلوب لتفعيل polling لبوت Telegram.
- `OWNER_TELEGRAM_IDS`: معرّف Telegram الرقمي للمالك (يمكن فصل عدة معرّفات بفواصل).
- `EXTERNAL_SUPABASE_URL` و`EXTERNAL_SUPABASE_ANON_KEY`: إعدادات Supabase الأساسية لأدوات المهام. الأسماء القديمة `SUPABASE_URL` و`SUPABASE_ANON_KEY` مدعومة أيضاً.
- `SUPABASE_SERVICE_ROLE_KEY`: اختياري للخادم فقط؛ إذا ضُبط يستخدمه بوت Python بدلاً من anon key. لا تضعه في عميل أو واجهة عامة، ولا تشاركه في السجلات.
- طبّق migrations من `supabase/migrations` بالترتيب. يعتمد تخزين المهام على جدول `agent_tasks` وحقوله `id`, `title`, `status`, `tool_result`, `created_at`, `updated_at`.
- `LLM_PROVIDER`: `openai` (افتراضي) أو `groq` أو `gemini`.
- `LLM_API_KEY` أو مفتاح المزود (`OPENAI_API_KEY` / `GROQ_API_KEY` / `GEMINI_API_KEY`): مطلوب لإجابات المحادثة واستدعاء الأدوات.
- `LLM_MODEL` و`LLM_BASE_URL`: اختياريان لتخصيص النموذج أو endpoint المتوافق مع OpenAI؛ عند تركهما فارغين تستخدم القيم الافتراضية للمزود.
- `LLM_FALLBACK_MODELS`: اختياري؛ قائمة نماذج بديلة مفصولة بفواصل. عند استخدام Gemini، يجرب النظام تلقائياً `gemini-2.5-flash` ثم `gemini-2.0-flash` ثم `gemini-1.5-flash`، وبعدها يكتشف النماذج المتاحة من `/models` إذا لم ينجح أي نموذج.
- `PORT`: منفذ HTTP، افتراضياً `8000`.

```bash
export TELEGRAM_TOKEN="YOUR_BOT_TOKEN"
export OWNER_TELEGRAM_IDS="123456789"
export EXTERNAL_SUPABASE_URL="https://your-project.supabase.co"
export EXTERNAL_SUPABASE_ANON_KEY="YOUR_ANON_KEY"
export LLM_PROVIDER="openai"
export OPENAI_API_KEY="YOUR_LLM_KEY"
uvicorn bot:app --host 0.0.0.0 --port 8000
```

Gemini يستخدم OpenAI-compatible endpoint الافتراضي `generativelanguage.googleapis.com/v1beta/openai`، وGroq يستخدم `api.groq.com/openai/v1`. عند فشل معالجة رسالة Telegram أو أداة مهام، يسجل التطبيق الاستثناء والـ traceback والسبب في سجل الخدمة. لا تُرسل مفاتيح الأسرار أو محتوى بيانات الاعتماد إلى السجل.

## API

- `GET /` فحص حالة الخدمة.
- `POST /chat` يستقبل `{ "prompt": "...", "session_id": "optional-session" }`. تُعامل جلسات HTTP كغير مالكة، ولا توجد مصادقة HTTP مفعّلة؛ أضف المصادقة قبل نشرها للعامة.

## عقل منجز وأدواته

النموذج يعالج الرسائل العادية أولاً، ويمكنه اختيار `list_tasks` و`add_task` و`update_task` للمالك فقط، أو `remember` و`search_memory`، وكذلك `get_services` و`create_order`. تحديث المهام يتطلب تطبيق migration `20261129000000_allow_agent_task_updates.sql`. أوامر مثل «أضف مهمة: ...» تُحوّل إلى إضافة سجل في `agent_tasks` مع حالة `open`، ولا يؤكد المساعد النجاح إلا بعد إرجاع سجل المهمة من Supabase.

بيانات العملاء والتذكيرات القديمة محلية في ملفات المشروع؛ حقول المهام الجديدة محفوظة في `agent_tasks` عبر Supabase.
