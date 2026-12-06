---
title: عميل مونجيز
sdk: docker
app_port: 7860
pinned: false
---

# عميل مونجيز (Mongez Agent)

مساعد شخصي ووكيل ذكاء اصطناعي مبني بلغة Python للعمل عبر Telegram ونقاط اتصال HTTP، مع دعم إدارة المهام عبر Supabase وذاكرة المحادثات وأدوات تنفيذ المهام.

## التثبيت والتشغيل

يتطلب Python 3.10 أو أحدث:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
