#!/bin/bash
# the premium app (local mode) from /home/user/prem-e2e on :8766, signed in to the platform given by KA (default local :8080)
S=${OTP_E2E_STATE}
for p in $(pgrep -f "backend/local_server.py --port 8766"); do kill $p; done; for i in $(seq 60); do pgrep -f "backend/local_server.py --port 8766" >/dev/null || break; sleep 1; done
cd /home/user/prem-e2e
(exec nohup env NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=1 OTP_MARKETPLACE_OPEN=1   OTP_LOCAL_TOKEN=$(cat $S/local_token) SPLINE_WORKSPACE=${WS:-$S/app-ws} KENTUCKY_AI_URL=${KA:-http://127.0.0.1:8080}   SPLINE_SESSION_SECRET=e2e-session-secret-0123456789abcdef0123 OTP_SECRET_KEY=e2e-otp-secret-key-0123456789abcdef   KENTUCKY_TEAMS_RELAY=${RELAY:-ws://127.0.0.1:8792} SPLINE_AGENT_TOKEN=$(cat $S/agent_token) OPENTAKEOFF_HOME=${WS:-$S/app-ws}/home   /home/user/opentakeoff/backend/.venv/bin/python backend/local_server.py --port 8766 --log-level warning > $S/app.log 2>&1 </dev/null) &
for i in $(seq 120); do curl -s -o /dev/null http://127.0.0.1:8766/api/mcp/hello && break; sleep 1; done
curl -s http://127.0.0.1:8766/api/mcp/hello; echo
