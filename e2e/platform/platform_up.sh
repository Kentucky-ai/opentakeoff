#!/bin/bash
# Local platform (web+worker, SQLite) pointed at the PRODUCTION Plan Indexer. Secret read from file, never printed.
set -euo pipefail
ROOT=/home/user/kentuck-ai-train; STATE=$ROOT/.local-stack; LOGS=$STATE/logs; PY=$ROOT/.venv/bin/python
redis-cli -p 63799 ping >/dev/null 2>&1 || redis-server --port 63799 --bind 127.0.0.1 --save '' --appendonly no --daemonize yes --pidfile $STATE/redis.pid >/dev/null
UNSET=(-u OPENAI_API_KEY -u ANTHROPIC_API_KEY -u KA_PRODUCTION -u KA_STRIPE_SECRET_KEY -u RESEND_API_KEY -u SENTRY_DSN -u KA_S3_BUCKET -u RELAY_R2_BUCKET -u KA_LLM_ALIASES -u KA_EXTERNAL_AUTH)
ENVV=(DJANGO_SETTINGS_MODULE=core.settings.label_studio SECRET_KEY="$(cat $STATE/secret_key)" DJANGO_DB=sqlite REDIS_URL=redis://127.0.0.1:63799/0
 LABEL_STUDIO_BASE_DATA_DIR=$STATE/data BASE_DATA_DIR=$STATE/data KA_STORAGE_BACKEND=local LABEL_STUDIO_HOST=http://127.0.0.1:8080
 KA_ALLOWED_EMAIL_DOMAINS=kentucky-ai.com,example.org KA_INDEXER_ENABLED=1 KA_INDEXER_URL=https://indexer-production-614e2083.up.railway.app
 KA_INDEXER_SECRET="$(cat /home/user/bench/.prod_ki_secret)" KA_OPS_HOST= LITELLM_LOCAL_MODEL_COST_MAP=True LITELLM_LOG=CRITICAL PYTHONUNBUFFERED=1 DEEPSEEK_API_KEY="$DEEPSEEK_API_KEY" KA_INDEXER_DRAWING_PAGE_USD=0 KA_INDEXER_SPEC_PAGE_USD=0 KA_BACKUP_ENABLED=1 KA_MAIL_INGESTION_MESSAGE_USD=0.02 ${EXTRA_ENV:-})
for p in web worker; do [ -f $STATE/$p.pid ] && kill $(cat $STATE/$p.pid) 2>/dev/null || true; done; sleep 2
cd $ROOT/label_studio
env "${UNSET[@]}" "${ENVV[@]}" $PY manage.py migrate --noinput > $LOGS/migrate.log 2>&1
(exec nohup env "${UNSET[@]}" "${ENVV[@]}" $PY -m gunicorn core.wsgi:application --bind 127.0.0.1:8080 --workers 1 --threads 8 --timeout 300 > $LOGS/web.log 2>&1 </dev/null) & echo $! > $STATE/web.pid
(exec nohup env "${UNSET[@]}" "${ENVV[@]}" $PY manage.py ka_worker > $LOGS/worker.log 2>&1 </dev/null) & echo $! > $STATE/worker.pid
for i in $(seq 90); do curl -sf 127.0.0.1:8080/health/ >/dev/null && break; sleep 1; done
curl -s 127.0.0.1:8080/health/ready/; echo
