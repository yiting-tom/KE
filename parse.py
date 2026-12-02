"""命令列版：pptx / PDF → out/<檔名>/（各層說明見 pipeline.py）。網頁上傳與校正用 serve.py。

.env 沒設 LITELLM_BASE_URL 時跳過 VLM。重跑時沿用上次的 VLM.json，只重打有變動的圖片；
既有的人工校驗（REVIEW.json）會重新套用。

用法：uv run python parse.py 檔案.pptx [--prompts image_prompts.yaml] [--refresh "#/pictures/2" ...] [--publish]
    --refresh    指定圖片不用快取、重新分類與描述（VLM 偶發答壞時用）；給 all 表示全部重跑
    --publish    處理完直接產生定稿版本 out/<檔名>/releases/v<n>/
PDF 在筆電上：版面與表格模型要在 81.x 跑，先 remote/pdf_l0.sh 檔案.pdf，再 parse.py 檔案.pdf --l0 out/<檔名>/L0.json
"""
import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from pipeline import process, publish
from vlm import load_config

if __name__ == "__main__":
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?", default="sample.pptx", type=Path)
    ap.add_argument("--prompts", default="image_prompts.yaml")
    ap.add_argument("--refresh", nargs="*", default=[])
    ap.add_argument("--l0", type=Path, help="PDF 用：在 81.x 跑好的 L0.json")
    ap.add_argument("--publish", action="store_true")
    args = ap.parse_args()
    cfg = load_config(args.prompts) if os.getenv("LITELLM_BASE_URL") else None  # 設定有錯就在解析前停下
    out = Path("out") / args.src.stem
    try:
        process(args.src, out, cfg, args.refresh, args.l0, on_stage=lambda s: print(f"[{s}]", file=sys.stderr))
    except (ValueError, RuntimeError) as e:
        sys.exit(str(e))
    if args.publish:
        print("published", publish(out, args.src)["version"])
    print(f"wrote {out}/")
