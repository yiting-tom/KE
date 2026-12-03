# 文件校正服務（serve.py）。81.18 沒有對外網路：在 mac 建好映像，docker save 推過去 docker load。
FROM python:3.12-slim

# LibreOffice：pptx 轉投影片圖；Noto CJK：中文不會變成方塊；libglib：opencv 需要
RUN apt-get update \
 && apt-get install -y --no-install-recommends libreoffice-impress fonts-noto-cjk libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# req.txt 是 Linux / Python 3.12 / CPU 版 torch 的完整鎖定清單（與 81.18 離線安裝同一份）
COPY remote/req.txt .
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r req.txt

COPY blocks.py vlm.py view.py pipeline.py serve.py parse.py densify.py cluster.py synthesize.py image_prompts.yaml densify.yaml cluster.yaml synthesize.yaml ./

# PDF 模型由 volume 掛進 /models（見 docker-compose.yaml），不從網路下載
ENV KE_DATA=/data DOCLING_ARTIFACTS=/models HF_HUB_OFFLINE=1 PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "serve.py", "--host", "0.0.0.0", "--port", "8000"]
