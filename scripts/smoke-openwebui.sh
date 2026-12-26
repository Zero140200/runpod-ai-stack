#!/bin/bash
set -euo pipefail
# Isolated build-time smoke; no production tokens, private documents or GPU.
umask 077
tmp=$(mktemp -d)
gateway_pid='' ui_pid=''
cleanup() {
  if [[ -n "$ui_pid" ]]; then kill "$ui_pid" 2>/dev/null || true; wait "$ui_pid" 2>/dev/null || true; fi
  if [[ -n "$gateway_pid" ]]; then kill "$gateway_pid" 2>/dev/null || true; wait "$gateway_pid" 2>/dev/null || true; fi
  rm -rf "$tmp"
}
trap cleanup EXIT
export OPEN_WEBUI_DATA_DIR="$tmp/data" OPEN_WEBUI_PORT=18080 OPEN_WEBUI_BIND=127.0.0.1
export WEBUI_ADMIN_EMAIL=smoke@example.com WEBUI_ADMIN_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export WEBUI_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
python3 - <<'PY' &
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        data = json.dumps({"object":"list","data":[{"id":"nemotron","object":"model","owned_by":"local"},{"id":"deepseek","object":"model","owned_by":"local"}]}).encode()
        if self.path != "/v1/models":
            self.send_error(404)
            return
        self.send_response(200); self.send_header("Content-Type","application/json"); self.end_headers(); self.wfile.write(data)
HTTPServer(("127.0.0.1",4000), Handler).serve_forever()
PY
gateway_pid=$!
/bin/bash /opt/stack/scripts/start-openwebui.sh >"$tmp/ui.log" 2>&1 &
ui_pid=$!
for ((i=0;i<180;i++)); do
  if curl --noproxy '*' -fsS --max-time 2 http://127.0.0.1:18080/ready >/dev/null 2>&1; then break; fi
  if ! kill -0 "$ui_pid" 2>/dev/null; then tail -80 "$tmp/ui.log"; exit 1; fi
  sleep 2
done
curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:18080/ready || { tail -80 "$tmp/ui.log"; exit 1; }
# Use Python to avoid putting ephemeral passwords/tokens into command arguments.
python3 - <<'PY'
import json, os, urllib.request, urllib.error
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
base = "http://127.0.0.1:18080"
def request(path, payload=None, token=None):
    headers = {"Content-Type":"application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(base+path, data=json.dumps(payload).encode() if payload is not None else None, headers=headers)
    return json.load(opener.open(req, timeout=30))
try:
    request("/api/models")
except urllib.error.HTTPError as e:
    assert e.code in (401,403), e.code
else:
    raise RuntimeError("Unauthenticated model list was allowed")
auth = request("/api/v1/auths/signin", {"email":os.environ["WEBUI_ADMIN_EMAIL"],"password":os.environ["WEBUI_ADMIN_PASSWORD"]})
models = request("/api/models", token=auth["token"])
assert {"nemotron","deepseek"} <= {m["id"] for m in models["data"]}, models
print("Open WebUI build smoke passed: offline boot, sign-in, unauthenticated denial and synthetic model discovery")
PY
