#!/usr/bin/env bash
# Use a disposable volume, private network namespace and no host ports.
set -euo pipefail
: "${MPP_IMAGE:?Set MPP_IMAGE to the local image tag}"
docker compose config -q
id=$(docker run --detach --network none --memory 896m --tmpfs /state:uid=1000,gid=1000,mode=0700 \
  "$MPP_IMAGE" sh -ec '
    python -c "import json,secrets; json.dump(dict(api_token=secrets.token_urlsafe(), data_root=\"/state/data\", ytdlp_auto_update=False),open(\"/state/config.json\", \"w\"))"
    exec python -m app.cli serve --host 0.0.0.0 --port 18000
  ')
trap 'docker rm -f "$id" >/dev/null' EXIT
for attempt in {1..45}; do
  if docker exec "$id" python -c '
import json, tomllib, urllib.request
def get(path):
    return urllib.request.urlopen("http://localhost:18000"+path, timeout=3).read()
assert b"<html" in get("/")
with open("/app/pyproject.toml", "rb") as project:
    assert json.loads(get("/health"))["version"] == tomllib.load(project)["project"]["version"]
assert json.loads(get("/api/auth/status"))["required"] is True
assert json.loads(get("/api/capabilities?include_compute=false"))["single_output_rerun"] is True
' 2>/dev/null; then
    printf '%s' '<html><head><title>MPP</title></head><body><article><p>Local article extraction smoke test for the MPP container. This paragraph should remain in the parsed Markdown.</p></article></body></html>' |
      docker exec -i "$id" node web/node_modules/defuddle/dist/cli.js parse - --md | grep -F 'Local article extraction' >/dev/null
    docker stats --no-stream --format "{{.MemUsage}}" "$id"
    exit 0
  fi
  [[ $(docker inspect --format '{{.State.Running}}' "$id") == true ]] || break
  sleep 2
done
docker logs --tail 60 "$id"
exit 1
