#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'docker rm -f gateway-test >/dev/null 2>&1 || true; rm -rf "$tmp"' EXIT
printf 'server {\n    listen 80;\n    server_name _;\n' > "$tmp/default.conf"
cat ai.conf >> "$tmp/default.conf"
printf '    location / { root /usr/share/nginx/html; try_files $uri $uri/ /index.html; }\n}\n' >> "$tmp/default.conf"
cat >> "$tmp/default.conf" <<'NGINX'
server {
    listen 3000;
    location = /api/site-home/redirect {
        if (-f /state/down) { return 503; }
        if (-f /state/game) { return 302 https://anyi-game.com/game/$is_args$args; }
        return 302 https://anyi-game.com/ai/$is_args$args;
    }
}
NGINX
echo '安逸电竞' > "$tmp/index.html"
mkdir "$tmp/state"
docker run -d --add-host api:127.0.0.1 -v "$tmp/state:/state:ro" --name gateway-test -p 127.0.0.1:18088:80 \
  -v "$tmp/default.conf:/etc/nginx/conf.d/default.conf:ro" \
  -v "$tmp/index.html:/usr/share/nginx/html/index.html:ro" nginx:1.27-alpine
trap 'docker logs gateway-test' ERR
curl -fsS --retry 8 --retry-delay 1 --retry-all-errors -o /dev/null http://127.0.0.1:18088/index.html
probe() {
  bash check-routes.sh http://127.0.0.1:18088 "$tmp/index.html" "302 https://anyi-game.com/$1/"
}
probe ai
touch "$tmp/state/game"
probe game
touch "$tmp/state/down"
probe ai
