#!/usr/bin/env bash
set -euo pipefail
base=${1:?}
home=${2:?}
fetch=(curl -fsS --connect-timeout 3 --max-time 10)
public=("${fetch[@]}" -H 'Host: anyi-game.com')
check_redirect() {
  local result
  result=$("${public[@]}" -o /dev/null -w '%{http_code} %{redirect_url}' "$base$1")
  echo "$1 -> $result"
  [[ "$result" == "$2" ]]
}
target=${3:-}
if [[ -z "$target" ]]; then
  target=$("${public[@]}" -o /dev/null -w '%{http_code} %{redirect_url}' "$base/api/site-home/redirect")
fi
[[ "$target" == '302 https://anyi-game.com/ai/' || "$target" == '302 https://anyi-game.com/game/' ]]
check_redirect / "$target"
check_redirect '/?src=check' "$target?src=check"
check_redirect /game '308 https://anyi-game.com/game/'
check_redirect /ai '308 https://anyi-game.com/ai/'
check_redirect '/?invite=TEST1234' '302 https://anyi-game.com/game/?invite=TEST1234'
check_redirect '/?out_trade_no=123' '302 https://anyi-game.com/game/?out_trade_no=123'
echo "Comparing the H5 release probe and /game/ with the mounted storefront"
"${fetch[@]}" -H 'Host: 127.0.0.1:8080' "$base/" | cmp - "$home"
"${public[@]}" "$base/game/" | cmp - "$home"
"${public[@]}" "$base/game/?invite=TEST1234" | cmp - "$home"
