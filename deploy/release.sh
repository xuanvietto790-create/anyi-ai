#!/usr/bin/env bash
set -euo pipefail
umask 077
sha=${1:?}
[[ "$sha" =~ ^[a-f0-9]{40}$ ]]
mode=${2:-full}
[[ "$mode" == full || "$mode" == gateway ]]
trap 'echo "Release failed at line $LINENO" >&2' ERR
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
python3 "$work/gateway.py"
base=http://127.0.0.1:8080
docker exec "$web" nginx -t
docker exec "$web" cat /usr/share/nginx/html/index.html > "$work/home"
grep -q '安逸电竞' "$work/home"
mkdir -p "$root/ai-backups"
cp "$work/before" "$root/ai-backups/nginx-$(date +%s).conf"
old=0
if [[ "$mode" == full ]] && docker inspect anyi-ai >/dev/null 2>&1; then
  test "$(docker inspect -f '{{index .Config.Labels "anyi.service"}}' anyi-ai)" = ai
  docker rename anyi-ai anyi-ai-previous
  old=1
fi
rollback() {
  trap - EXIT ERR
  echo "Rolling back gateway" >&2
  set +e
  if [[ "$mode" == full ]]; then
    docker rm -f anyi-ai
    if ((old)); then docker rename anyi-ai-previous anyi-ai; docker start anyi-ai; fi
  fi
  cat "$work/before" > "$conf"
  docker exec "$web" nginx -t && docker exec "$web" nginx -s reload
}
trap rollback EXIT
if [[ "$mode" == full ]]; then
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
else
  echo "Keeping the running AI container for a gateway update"
fi
cat "$work/after" > "$conf"
docker exec "$web" nginx -t
docker exec "$web" nginx -s reload
sleep 2
bash "$work/check-routes.sh" "$base" "$work/home"
curl -fsS --retry 4 --max-time 10 "$base/ai/api/health" | python3 -c 'import json,sys; r=json.load(sys.stdin); assert r["configured"] and r["name"]=="安逸智能AI"'
curl -fsS "$base/ai/" | grep '安逸智能AI' >/dev/null
curl -fsS --max-time 10 "$base/admin/" | grep '安逸管理后台' >/dev/null
curl -fsS "$base/api/health" | grep '"ok":true' >/dev/null
trap - EXIT
if ((old)); then docker rm anyi-ai-previous; fi
