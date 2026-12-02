"""在 81.x 執行：PDF → docling 文件樹 JSON（存回後為 L0_document.json）（版面與表格模型在本機 CPU 跑，模型從 ./models 讀，不連網）。
用法：.venv/bin/python run_l0.py input.pdf L0.json
"""
import sys
import time
from pathlib import Path

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption

src, out = Path(sys.argv[1]), Path(sys.argv[2])
opts = PdfPipelineOptions(
    artifacts_path=Path(__file__).parent / "models",
    do_ocr=False,                  # PDF 有文字層；掃描檔才需要 OCR
    do_table_structure=True,
    generate_picture_images=True,  # 圖片存進 L0，之後 VLM 與檢視頁要用
    images_scale=2.0,
)
t = time.time()
doc = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}).convert(src).document
doc.save_as_json(out)
print(f"{len(doc.pages)} pages, {len(doc.texts)} texts, {len(doc.tables)} tables, {len(doc.pictures)} pictures, "
      f"{time.time() - t:.0f}s -> {out}")
