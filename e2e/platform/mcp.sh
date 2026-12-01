#!/bin/bash
# mcp.sh METHOD PATH [json body]: the app's MCP routes as the opentakeoff MCP server calls them (agent token + connector header)
m=$1; p=$2; b=${3:-}
curl -s --noproxy '*' -X $m -H "X-OTP-Local-Token: $(cat ${OTP_E2E_STATE}/local_token)" -H "X-Spline-Agent-Token: $(cat ${OTP_E2E_STATE}/agent_token)" -H "X-OTP-Connector: opentakeoff-mcp/1.0.0" -H "Content-Type: application/json" ${b:+-d "$b"} "http://127.0.0.1:8766$p"
