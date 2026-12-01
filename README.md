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
- `EXTERNAL_SUPABASE_URL` و`EXTERNAL_SUPABASE_ANON_KEY`: إعدادات Supabase الأساسية. الاسمان القديمان `SUPABASE_URL` و`SUPABASE_ANON_KEY` مدعومان.
- `SUPABASE_SERVICE_ROLE_KEY`: اختياري للخادم فقط؛ لا تضعه في عميل أو واجهة عامة.
- `EMBEDDING_API_KEY` أو `LLM_API_KEY`/مفتاح المزود: مطلوب لإنشاء متجهات الحقائق. يمكن تخصيص `EMBEDDING_API_BASE_URL` و`EMBEDDING_MODEL`، والأبعاد الافتراضية `EMBEDDING_DIMENSIONS=1536` يجب أن تطابق migration.
- طبّق migrations من `supabase/migrations` بالترتيب. تتطلب ذاكرة الحقائق migration `20261201000000_add_agent_fact_embeddings.sql` (امتداد pgvector، `agent_facts.is_active` و`agent_facts.embedding vector(1536)`).
- تخزين المهام يعتمد `agent_tasks.id` (UUID), `title`, `status`, `tool_result`, `created_at`, `updated_at`، وتحديثها يتطلب migration `20261129000000_allow_agent_task_updates.sql`.
- `LLM_PROVIDER`: `openai` (افتراضي) أو `groq` أو `gemini`.
- `LLM_API_KEY` أو مفتاح المزود (`OPENAI_API_KEY` / `GROQ_API_KEY` / `GEMINI_API_KEY`): مطلوب لإجابات المحادثة واستدعاء الأدوات.
- `LLM_MODEL` و`LLM_BASE_URL`: اختياريان لتخصيص النموذج أو endpoint المتوافق مع OpenAI.
- `LLM_FALLBACK_MODELS`: نماذج بديلة مفصولة بفواصل.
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

لا تُرسل مفاتيح الأسرار أو بيانات الاعتماد إلى السجل.

## API

- `GET /` فحص حالة الخدمة.
- `POST /chat` يستقبل `{ "prompt": "...", "session_id": "optional-session" }`. تُعامل جلسات HTTP كغير مالكة، ولا توجد مصادقة HTTP مفعّلة؛ أضف المصادقة قبل نشرها للعامة.

## عقل منجز وأدواته

النموذج يعالج الرسائل العادية أولاً، ويمكنه اختيار `list_tasks` و`add_task` و`update_task` للمالك فقط، أو `remember` و`search_memory`، وكذلك `get_services` و`create_order`. أوامر مثل «أضف مهمة: ...» تحفظ في `agent_tasks` ولا يؤكد المساعد النجاح قبل إرجاع سجل المهمة من Supabase.

حقائق الذاكرة محفوظة في `agent_facts` بالأعمدة `id` UUID و`content` و`metadata` و`is_active` و`embedding` و`created_at`. الحقائق النشطة فقط تدخل سياق المالك أو تظهر في البحث؛ الحقائق أو الرسائل التي تحتوي وسوم `<thought>` أو `<|tool_call|>` لا تُحفظ أو تمرر كنص عادي. بيانات العملاء والتذكيرات والمهام المحلية القديمة تبقى في ملفاتها كما هي.
