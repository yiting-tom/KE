#!/bin/bash
# PDF → L0_document.json：PDF 經 mac 推到 81.18，在那裡跑 docling（版面、表格模型，CPU），結果拉回 out/<檔名>/L0_document.json
# 前置：remote/stage_mac.sh 已在 mac 上執行過（離線安裝包與模型已推到 81.18:~/ke-docling）
# 用法：remote/pdf_l0.sh 檔案.pdf
set -euo pipefail
PDF=$1
STEM=$(basename "$PDF" .pdf)
H=sysadmin@192.168.81.18
mkdir -p "out/$STEM"

# 第一次：用離線安裝包建環境（81.x 沒有對外網路）
ssh mac "ssh $H 'cd ke-docling && [ -x .venv/bin/python ] || (./uv venv -q --python /usr/bin/python3 .venv && ./uv pip install -q --python .venv/bin/python --no-index --find-links wheels -r req.txt)'"

ssh mac "ssh $H 'mkdir -p ke-docling/in ke-docling/out && cat > ke-docling/in/$STEM.pdf'" < "$PDF"
ssh mac "ssh $H 'cd ke-docling && HF_HUB_OFFLINE=1 .venv/bin/python run_l0.py in/$STEM.pdf out/$STEM.L0.json'"
ssh mac "ssh $H 'cat ke-docling/out/$STEM.L0.json'" > "out/$STEM/L0_document.json"
echo "-> out/$STEM/L0_document.json"
