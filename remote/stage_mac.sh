#!/bin/bash
# 在 mac 上執行：下載 docling 離線安裝包與模型，推到 81.18 的 ~/ke-docling
set -euo pipefail
W=~/ke-docling-stage
HOST=sysadmin@192.168.81.18
mkdir -p "$W/wheels" "$W/models"
cd "$W"

echo "== 1. wheels (linux x86_64, cp312)"
PLAT=""
for v in 17 28 31 34 35 39; do PLAT="$PLAT --platform manylinux_2_${v}_x86_64"; done
pip3 download --no-deps --only-binary=:all: --python-version 3.12 --implementation cp \
  --abi cp312 --abi abi3 --abi none $PLAT --platform manylinux2014_x86_64 --platform linux_x86_64 --platform any \
  --extra-index-url https://download.pytorch.org/whl/cpu -r req.txt -d wheels -q
ls wheels | wc -l

echo "== 2. uv (linux)"
if [ ! -x uv ]; then
  curl -fsSL -o uv.tgz https://github.com/astral-sh/uv/releases/download/0.7.17/uv-x86_64-unknown-linux-gnu.tar.gz
  tar xzf uv.tgz --strip-components=1 uv-x86_64-unknown-linux-gnu/uv && rm uv.tgz
fi

echo "== 3. models (HF，用公開 DNS + --resolve 繞過網管 DNS)"
mkdir -p .ipcache  # mac 內建 bash 3.2 沒有 associative array，用檔案快取
pick_ip() {  # host → 連得上的 IP
  local host=$1
  [ -s ".ipcache/$host" ] && { cat ".ipcache/$host"; return; }
  # 公開 DNS 常只回 3.169.x（連不上）；huggingface.co 的 3.164.110.x 可以，當備援
  local extra=""; [ "$host" = huggingface.co ] && extra="3.164.110.5 3.164.110.19 3.164.110.111 3.164.110.119"
  for ip in $( (for d in 1.1.1.1 1.0.0.1 8.8.8.8 9.9.9.9; do dig +short +time=3 @$d "$host" A; done) | grep -E '^[0-9.]+$' | sort -u) $extra; do
    if curl -s -o /dev/null -m 8 --resolve "$host:443:$ip" "https://$host/"; then echo "$ip" > ".ipcache/$host"; echo "$ip"; return; fi
  done
  echo "no reachable IP for $host" >&2; return 1
}
hf_get() {  # repo rev path out
  local hf=huggingface.co ip url loc h hip
  ip=$(pick_ip $hf)
  url="https://$hf/$1/resolve/$2/$3"
  loc=$(curl -sI -m 30 --resolve "$hf:443:$ip" "$url" | awk 'tolower($1)=="location:"{print $2}' | tr -d '\r' | head -1)
  mkdir -p "$(dirname "$4")"
  if [ -z "$loc" ]; then curl -fsSL --resolve "$hf:443:$ip" -o "$4" "$url"; return; fi
  case "$loc" in /*) loc="https://$hf$loc";; esac
  h=$(echo "$loc" | awk -F/ '{print $3}')
  hip=$(pick_ip "$h")
  curl -fsSL -C - --resolve "$hf:443:$ip" --resolve "$h:443:$hip" -o "$4" "$loc"
}
hf_tree() {  # repo rev subdir → 檔案路徑清單
  local hf=huggingface.co ip; ip=$(pick_ip $hf)
  curl -fsSL --resolve "$hf:443:$ip" "https://$hf/api/models/$1/tree/$2/$3?recursive=1" |
    python3 -c 'import sys,json; [print(f["path"]) for f in json.load(sys.stdin) if f["type"]=="file"]'
}
dl_repo() {  # repo rev subdir
  local dest="models/${1//\//--}"
  local files; files=$(hf_tree "$1" "$2" "$3")  # 分開寫，抓清單失敗時 set -e 才會停下
  [ -n "$files" ] || { echo "empty file list for $1" >&2; exit 1; }
  for p in $files; do
    [ -s "$dest/$p" ] && continue
    echo "  $1/$p"; hf_get "$1" "$2" "$p" "$dest/$p"
  done
}
dl_repo docling-project/docling-layout-heron main ""
dl_repo docling-project/docling-models v2.3.0 model_artifacts/tableformer
du -sh models/*

echo "== 4. push to 81.18"
tar cf - req.txt run_l0.py uv wheels models | ssh "$HOST" 'mkdir -p ~/ke-docling && tar xf - -C ~/ke-docling && ls ~/ke-docling'
echo DONE
