#!/bin/bash
# api.sh METHOD PATH [curl args...] : the app's API with the local token
m=$1; p=$2; shift 2
curl -s --noproxy '*' -X $m -H "X-OTP-Local-Token: $(cat ${OTP_E2E_STATE}/local_token)" "http://127.0.0.1:8766$p" "$@"
