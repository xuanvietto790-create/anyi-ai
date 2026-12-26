#!/usr/bin/env bash
set -euo pipefail
umask 077
sha=${1:?}
[[ "$sha" =~ ^[a-f0-9]{40}$ ]]
work=$PWD
root=/www/wwwroot/anyi
cd "$root/runtime"
exec 9>"$root/deploy.lock"
flock -w 900 9
web=$(docker compose ps -q web)
test -n "$web"
net=$(docker inspect -f '{{range $name, $v := .NetworkSettings.Networks}}{{println $name}}{{end}}' "$web")
[[ "$net" =~ ^[a-zA-Z0-9_.-]+$ ]]
conf=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/etc/nginx/conf.d/default.conf"}}{{println .Source}}{{else if eq .Destination "/etc/nginx/conf.d"}}{{println .Source "/default.conf"}}{{end}}{{end}}' "$web" | sed 's| /default.conf|/default.conf|')
if [[ ! -f "$conf" || ! -w "$conf" ]]; then
  echo 'Cannot identify writable default.conf. No changes made.'
  docker inspect -f '{{range .Mounts}}{{println .Destination}}{{end}}' "$web"
  exit 1
fi
cp "$conf" "$work/before"
python3 - "$work" <<'PY'
import pathlib,re,sys
d=pathlib.Path(sys.argv[1])
s=(d/'before').read_text()
snippet=(d/'ai.conf').read_text()
root_proxy = re.search(r'(?ms)^\s*location\s+/\s*\{[^{}]*?\bproxy_pass\s+(http://[^;]+);', s)
if not root_proxy:
    sys.exit('Existing H5 upstream could not be identified. No changes made.')
snippet = snippet.replace('http://web:80', root_proxy.group(1))
previous=(d/'ai-v1.conf').read_text()
if previous in s:
    s=s.replace(previous,snippet,1)
elif '$anyi_ai_backend' in s:
    s, removed = re.subn(r'(?ms)^    location = /ai.*?^    }\s*\n', '', s, count=1)
    if removed != 1:
        sys.exit('Managed AI Nginx block could not be identified. No changes made.')
if snippet not in s:
    matches=list(re.finditer(r'(?m)^[ \t]*location\s+/\s*\{',s))
    if len(matches)!=1 or re.search(r'location[^\n]*\s/ai(?:/|\s)',s):
        sys.exit('Unexpected Nginx layout. No changes made.')
    i=matches[0].start()
    s=s[:i]+snippet+s[i:]
(d/'after').write_text(s)
PY
base=http://127.0.0.1:8080
curl -fsS "$base/" > "$work/home"
grep -q '安逸电竞' "$work/home"
docker exec "$web" nginx -t
mkdir -p "$root/ai-backups"
cp "$work/before" "$root/ai-backups/nginx-$(date +%s).conf"
old=0
if docker inspect anyi-ai >/dev/null 2>&1; then
  test "$(docker inspect -f '{{index .Config.Labels "anyi.service"}}' anyi-ai)" = ai
  docker rename anyi-ai anyi-ai-previous
  old=1
fi
rollback() {
  trap - EXIT
  set +e
  docker rm -f anyi-ai
  if ((old)); then docker rename anyi-ai-previous anyi-ai; docker start anyi-ai; fi
  cat "$work/before" > "$conf"
  docker exec "$web" nginx -t && docker exec "$web" nginx -s reload
}
trap rollback EXIT
if ((old)); then docker stop anyi-ai-previous; fi
docker run -d --name anyi-ai --label anyi.service=ai --restart unless-stopped \
  --network "$net" --env-file "$work/env" -e ANYI_COOKIE_PATH=/ai \
  -e ANYI_AUTH_BASE_URL=https://anyi-game.com -e ANYI_AUTH_ALLOW_MOCK=false \
  -v anyi-ai-data:/var/lib/anyi-ai "anyi-ai:$sha"
for i in {1..30}; do
  if docker exec anyi-ai python -c 'import urllib.request,json; assert json.load(urllib.request.urlopen("http://127.0.0.1:8000/api/health",timeout=3))["configured"]' 2>/dev/null; then break; fi
  if ((i==30)); then exit 1; fi
  sleep 2
done
cat "$work/after" > "$conf"
docker exec "$web" nginx -t
docker exec "$web" nginx -s reload
sleep 2
curl -fsS --retry 4 --max-time 10 "$base/ai/api/health" | python3 -c 'import json,sys; r=json.load(sys.stdin); assert r["configured"] and r["name"]=="安逸智能AI"'
curl -fsS "$base/ai/" | grep '安逸智能AI' >/dev/null
curl -fsS "$base/game/" | cmp - "$work/home"
curl -fsS "$base/api/health" | grep '"ok":true' >/dev/null
trap - EXIT
if ((old)); then docker rm anyi-ai-previous; fi
