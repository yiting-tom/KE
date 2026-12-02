"""單一文件的處理與定稿（parse.py 與 serve.py 共用）。

process(src, out)   pptx/pdf → out/ 底下的 L0/L1/L2/VLM、投影片圖、view.md/html
publish(out)        套用人工校驗 → out/releases/v<n>/（定稿，不再修改）：
    document.json   套用校正的 DoclingDocument（圖片描述寫在 picture.meta.description）
    chunks.jsonl    RAG 用切塊：text、頁碼、來源 L0 參照、是否經人工確認
    L1.json L2.json VLM.json REVIEW.json  當時的各層快照
    manifest.json   版本、來源檔雜湊、數量統計、校驗統計
PDF 的版面與表格模型只在設了 DOCLING_ARTIFACTS（模型目錄）的機器上跑，也就是 81.x。
"""
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

from docling.datamodel.base_models import DocumentStream, InputFormat
from docling.document_converter import DocumentConverter
from docling_core.types.doc import DescriptionMetaField, DoclingDocument, PictureMeta, RefItem

from blocks import deck_manifest, extract_blocks, materialize_cell_backgrounds
from view import _pages, apply_review, rebuild, render_slides
from vlm import describe_pictures, output_text

KINDS = (".pptx", ".pdf")


def _load(p: Path):
    return json.loads(p.read_text()) if p.exists() else None


def _write(p: Path, data):
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def convert_pdf(src: Path) -> DoclingDocument:
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import PdfFormatOption

    artifacts = os.getenv("DOCLING_ARTIFACTS")
    if not artifacts:
        raise RuntimeError("PDF 的版面與表格模型要在 81.x 跑（設定 DOCLING_ARTIFACTS）；"
                           "筆電上請先用 remote/pdf_l0.sh 產生 L0.json 再用 --l0")
    opts = PdfPipelineOptions(artifacts_path=Path(artifacts), do_ocr=False,  # 有文字層；掃描檔要另開 OCR
                              do_table_structure=True, generate_picture_images=True, images_scale=2.0)
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
                             ).convert(src).document


def process(src: Path, out: Path, cfg: dict | None = None, refresh=(), l0: Path | None = None,
            on_stage=lambda stage: None) -> None:
    kind = src.suffix.lower()
    if kind not in KINDS:
        raise ValueError(f"只支援 {'、'.join(KINDS)}")
    out.mkdir(parents=True, exist_ok=True)
    on_stage("parsing")
    if kind == ".pptx":
        buf = materialize_cell_backgrounds(src)
        doc = DocumentConverter().convert(DocumentStream(name=src.name, stream=buf)).document
        buf.seek(0)
        l1 = extract_blocks(doc, buf)
    else:  # L1 的箭頭與儲存格圖片是 pptx 專屬
        # 資料夾裡已有 L0.json（例如 81.x 跑好拉回來的）就沿用：同一份 PDF 版面結果不變
        l0 = l0 or (out / "L0.json" if (out / "L0.json").exists() else None)
        doc = DoclingDocument.load_from_json(l0) if l0 else convert_pdf(src)
        l1 = {"slides": []}
    l2 = deck_manifest(doc, l1)
    vlm = None
    if cfg:
        on_stage("vlm")
        prev = None if "all" in refresh else _load(out / "VLM.json")
        vlm = describe_pictures(doc, l1, l2, cfg, prev=prev, refresh=set(refresh))
    doc.save_as_json(out / "L0.json")
    for name, data in [("L1.json", l1), ("L2.json", l2), ("VLM.json", vlm)]:
        if data is not None:
            _write(out / name, data)
    on_stage("rendering")
    render_slides(src, out / "slides")
    rebuild(out, [t["name"] for t in cfg["types"]] if cfg else [])


def _verified(doc, ref: str, state: dict) -> bool:
    """元素本身或它所在的頂層元素（例如清單）被勾了「已確認」。"""
    while ref and ref != "#/body":
        if state.get(ref, {}).get("verified"):
            return True
        item = RefItem(cref=ref).resolve(doc)
        ref = item.parent.cref if item.parent else None
    return False


def build_chunks(doc: DoclingDocument, l1: dict, l2: dict, state: dict) -> list[dict]:
    from docling_core.transforms.chunker.hierarchical_chunker import HierarchicalChunker

    slides = bool(_pages(doc)) and all(getattr(c.resolve(doc), "name", "").startswith("slide-")
                                       for c in doc.body.children)
    titles = {s["page_no"]: s["title"] or "" for s in l2["slides"]}
    chunks = []
    for c in HierarchicalChunker().chunk(doc):
        items = c.meta.doc_items
        pages = sorted({p.page_no for i in items for p in i.prov})
        # pptx 只有第一頁用標題版位時，docling 的 headings 會一路沿用到後面每頁，改用該頁標題
        heads = [titles.get(pages[0], "")] if slides and pages else list(c.meta.headings or [])
        heads = [h for h in heads if h and h != c.text]
        refs = [i.self_ref for i in items]
        chunks.append({"text": "\n".join([*heads, c.text]), "pages": pages, "refs": refs,
                       "headings": heads, "verified": all(_verified(doc, r, state) for r in refs)})
    for s in l1["slides"]:  # L1 流程另成一塊：A → B 的關係本身就是知識
        for b in s["blocks"]:
            if b["type"] == "flow" and b["edges"]:
                line = "；".join(f"{e['from_text']} {'→' if e['directed'] else '—'} {e['to_text']}" for e in b["edges"])
                head = titles.get(s["page_no"], "")
                chunks.append({"text": "\n".join(x for x in [head, f"流程：{line}"] if x), "pages": [s["page_no"]],
                               "refs": b["items"], "headings": [head] if head else [], "block": b["id"],
                               "verified": all(_verified(doc, r, state) for r in b["items"])})
    for i, ch in enumerate(chunks):
        ch["id"] = f"c{i:04d}"
    return chunks


def publish(out: Path, source: Path | None = None) -> dict:
    """套用 REVIEW.json 產生定稿 out/releases/v<n>/，回傳 manifest。"""
    doc0 = DoclingDocument.load_from_json(out / "L0.json")
    l1, vlm0, review = (_load(out / n) for n in ("L1.json", "VLM.json", "REVIEW.json"))
    doc, vlm, state = apply_review(doc0, vlm0, review)
    l2 = deck_manifest(doc, l1)  # 頁標題可能被校正過，用校正後的內容重算
    model = (vlm0 or {}).get("model", "vlm")
    for ref, e in vlm["pictures"].items():
        if text := output_text(e):
            pic = RefItem(cref=ref).resolve(doc)
            pic.meta = pic.meta or PictureMeta()
            human = state.get(ref, {}).get("edited")
            pic.meta.description = DescriptionMetaField(text=text, created_by="human" if human else model)

    rels = out / "releases"
    rels.mkdir(exist_ok=True)
    n = 1 + max((int(p.name[1:]) for p in rels.glob("v*") if p.name[1:].isdigit()), default=0)
    tmp = rels / f".v{n}.tmp"  # 先寫暫存資料夾，全部寫完才換名，下游不會讀到寫一半的版本
    tmp.mkdir()
    doc.save_as_json(tmp / "document.json")
    chunks = build_chunks(doc, l1, l2, state)
    (tmp / "chunks.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks))
    for name, data in [("L1.json", l1), ("L2.json", l2), ("VLM.json", vlm), ("REVIEW.json", review or {"items": {}})]:
        _write(tmp / name, data)
    manifest = {
        "version": n,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "source": {"name": doc.name, **({"sha256": hashlib.sha256(source.read_bytes()).hexdigest()} if source else {})},
        "counts": {"pages": len(doc.pages), "texts": len(doc.texts), "tables": len(doc.tables),
                   "pictures": len(doc.pictures), "chunks": len(chunks)},
        "review": {"verified": sum(s["verified"] for s in state.values()),
                   "edited": sum(s["edited"] for s in state.values()),
                   "stale": sum(s["stale"] for s in state.values()),
                   "chunks_verified": sum(c["verified"] for c in chunks)},
        "files": sorted(p.name for p in tmp.iterdir()) + ["manifest.json"],
    }
    _write(tmp / "manifest.json", manifest)
    tmp.rename(rels / f"v{n}")
    return manifest


if __name__ == "__main__":  # 自我檢查：sample.pptx（不打 VLM、不轉投影片圖）
    import shutil
    import tempfile

    out = Path(tempfile.mkdtemp())
    process(Path("sample.pptx"), out)
    (out / "REVIEW.json").write_text(json.dumps({"items": {
        "#/texts/0": {"text": "N3 良率檢討（校正）", "orig": "N3 製程良率檢討", "verified": True},
        "#/groups/1": {"verified": True}}}, ensure_ascii=False))
    m1 = publish(out, Path("sample.pptx"))
    m2 = publish(out)
    assert (m1["version"], m2["version"]) == (1, 2) and not list((out / "releases").glob(".*"))
    rel = out / "releases" / "v1"
    d = DoclingDocument.load_from_json(rel / "document.json")
    assert d.texts[0].text == "N3 良率檢討（校正）"
    assert DoclingDocument.load_from_json(out / "L0.json").texts[0].text == "N3 製程良率檢討"  # L0 不動
    chunks = [json.loads(x) for x in (rel / "chunks.jsonl").read_text().splitlines()]
    first = next(c for c in chunks if "#/texts/1" in c["refs"])
    assert first["verified"] and first["pages"] == [1]  # 勾了清單本身 → 清單裡的項目都算已確認
    assert first["headings"] == ["N3 良率檢討（校正）"]  # 頁標題用校正後的
    assert json.loads((rel / "L2.json").read_text())["slides"][0]["title"] == "N3 良率檢討（校正）"
    p3 = next(c for c in chunks if "#/tables/0" in c["refs"])
    assert p3["headings"] == ["各廠區良率比較"] and not p3["verified"]  # 用該頁標題，不是第 1 頁的
    assert any(c.get("block") == "p5-b0" and "光阻塗佈 → 曝光" in c["text"] for c in chunks)
    assert m1["source"]["sha256"] and m1["review"]["verified"] == 2 and m1["counts"]["chunks"] == len(chunks)
    shutil.rmtree(out)
    print("ok")
