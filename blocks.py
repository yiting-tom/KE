"""L0 區塊與頁索引：從 pptx 讀出 docling 文件樹看不到的元素關係（L0_blocks），以及每頁索引（L0_pages）。

區塊只用 self_ref（例如 "#/texts/12"）引用 docling 文件樹，不修改它。
- flow：連接線（箭頭）接到哪些圖形
- table：疊在儲存格上的圖片 / 儲存格背景圖，屬於哪一格

儲存格背景圖 docling 讀不到，所以轉換前先用 materialize_cell_backgrounds 在記憶體裡
複製一份 pptx，把背景圖變成蓋在該格上的普通圖片（名稱 "cell-bg r,c"），docling 就會把它
當一般圖片處理，也會送 VLM。原檔不動。
"""
from io import BytesIO

from docling.backend.mspowerpoint_backend import MsPowerpointDocumentBackend
from docling_core.types.doc import ContentLayer, DoclingDocument
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn
from pptx.shapes.picture import Picture

_to_slide = MsPowerpointDocumentBackend._to_slide_coordinates
CELL_BG = "cell-bg"


def _walk(shapes):
    for sh in shapes:
        yield sh
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _walk(sh.shapes)


def _box(shape):
    """與 docling _generate_prov 相同的換算，結果才能和 prov.bbox 比對。"""
    l, t = shape.left, shape.top
    return tuple(round(v) for v in _to_slide(shape, [l, t, l + shape.width, t + shape.height]))


def _cells(shape):
    """table shape -> [(row, col, 儲存格, slide 座標 [l, t, r, b])]"""
    tbl = shape.table
    xs, ys = [shape.left], [shape.top]
    for col in tbl.columns:
        xs.append(xs[-1] + col.width)
    for row in tbl.rows:
        ys.append(ys[-1] + row.height)
    # ponytail: 合併儲存格算在圖片中心所在的那一格，不回推到合併起點
    return [(r, c, tbl.cell(r, c), _to_slide(shape, [xs[c], ys[r], xs[c + 1], ys[r + 1]]))
            for r in range(len(tbl.rows)) for c in range(len(tbl.columns))]


def materialize_cell_backgrounds(pptx_path) -> BytesIO:
    prs = Presentation(pptx_path)
    for slide in prs.slides:
        for sh in list(_walk(slide.shapes)):
            if not sh.has_table:
                continue
            for r, c, cell, (l, t, rr, b) in _cells(sh):
                blip = cell._tc.find(f"{qn('a:tcPr')}/{qn('a:blipFill')}/{qn('a:blip')}")
                if blip is None or blip.get(qn("r:embed")) is None:
                    continue
                img = slide.part.related_part(blip.get(qn("r:embed"))).blob
                pic = slide.shapes.add_picture(BytesIO(img), round(l), round(t), round(rr - l), round(b - t))
                pic.name = f"{CELL_BG} {r},{c}"
    buf = BytesIO()
    prs.save(buf)
    buf.seek(0)
    return buf


def _items_by_box(doc, page_no):
    """(left, top, right, bottom) -> 該圖形產生的 L0 項目（一個圖形可拆成多段文字）。"""
    out = {}
    for item, _ in doc.iterate_items(with_groups=False, included_content_layers=set(ContentLayer)):
        for p in getattr(item, "prov", []):
            if p.page_no == page_no:
                b = p.bbox
                out.setdefault((round(b.l), round(b.t), round(b.r), round(b.b)), []).append(item)
    return out


def _has_arrow(ln, end):
    el = None if ln is None else ln.find(qn(f"a:{end}"))
    return el is not None and el.get("type", "none") != "none"


def _flow(page_no, shapes, items):
    by_id = {sh.shape_id: sh for sh in shapes}

    def endpoint(cxn, tag):
        el = cxn.find(f"{qn('p:nvCxnSpPr')}/{qn('p:cNvCxnSpPr')}/{qn(f'a:{tag}')}")
        target = el is not None and by_id.get(int(el.get("id")))
        found = target and items.get(_box(target))
        # 接到沒有被 docling 輸出的圖形（例如空白方框）時，只留 shape 名稱
        return (found[0].self_ref, " ".join(i.text for i in found if hasattr(i, "text"))) if found \
            else (None, target.name if target else None)

    edges, unconnected = [], 0
    for sh in shapes:
        if sh._element.tag != qn("p:cxnSp"):
            continue
        (a, a_txt), (b, b_txt) = endpoint(sh._element, "stCxn"), endpoint(sh._element, "endCxn")
        if a_txt is None or b_txt is None:
            unconnected += 1
            continue
        ln = sh._element.spPr.find(qn("a:ln"))
        head, tail = _has_arrow(ln, "headEnd"), _has_arrow(ln, "tailEnd")
        if head and not tail:  # 箭頭畫在起點：方向反過來
            (a, a_txt), (b, b_txt) = (b, b_txt), (a, a_txt)
        edges.append({"from": a, "to": b, "from_text": a_txt, "to_text": b_txt, "directed": head != tail})
    if not edges and not unconnected:
        return None
    refs = list(dict.fromkeys(r for e in edges for r in (e["from"], e["to"]) if r))
    return {"type": "flow", "items": refs, "edges": edges, "unconnected": unconnected}


def _tables(shapes, items):
    pics = [(sh, items.get(_box(sh))) for sh in shapes if isinstance(sh, Picture)]
    blocks = []
    for sh in shapes:
        if not sh.has_table or not items.get(_box(sh)):
            continue
        cell_images = []
        for r, c, _, (l, t, rr, b) in _cells(sh):
            for pic, found in pics:
                cx, cy = pic.left + pic.width / 2, pic.top + pic.height / 2
                cx, cy, *_ = _to_slide(pic, [cx, cy, cx, cy])
                if found and l <= cx < rr and t <= cy < b:
                    cell_images.append({"row": r, "col": c, "picture": found[0].self_ref,
                                        "source": "cell_background" if pic.name.startswith(CELL_BG) else "overlay"})
        if cell_images:
            ref = items[_box(sh)][0].self_ref
            blocks.append({"type": "table", "items": [ref] + [ci["picture"] for ci in cell_images],
                           "table": ref, "cell_images": cell_images})
    return blocks


def extract_blocks(doc: DoclingDocument, pptx) -> dict:
    """L0_blocks：{"slides": [{"page_no": 5, "blocks": [{"id": "p5-b0", "type": "flow", ...}]}]}"""
    slides = []
    for idx, slide in enumerate(Presentation(pptx).slides):
        page_no = idx + 1
        shapes = list(_walk(slide.shapes))
        items = _items_by_box(doc, page_no)
        found = [b for b in [_flow(page_no, shapes, items), *_tables(shapes, items)] if b]
        if found:
            slides.append({"page_no": page_no,
                           "blocks": [{"id": f"p{page_no}-b{i}", **b} for i, b in enumerate(found)]})
    return {"slides": slides}


def deck_manifest(doc: DoclingDocument, l0_blocks: dict) -> dict:
    """L0_pages：每頁的標題（閱讀順序第一段文字）、備註、區塊 id。"""
    blocks = {s["page_no"]: [b["id"] for b in s["blocks"]] for s in l0_blocks["slides"]}
    pages = {}
    for item, _ in doc.iterate_items(with_groups=False, included_content_layers=set(ContentLayer)):
        if not getattr(item, "prov", None):
            continue
        p = pages.setdefault(item.prov[0].page_no, {"title": None, "notes": []})
        if item.content_layer == ContentLayer.NOTES:
            p["notes"].append(item.text)
        elif p["title"] is None and getattr(item, "text", ""):
            p["title"] = item.text
    return {"name": doc.name, "slides": [
        {"page_no": n, **pages.get(n, {"title": None, "notes": []}), "blocks": blocks.get(n, [])}
        for n in sorted(doc.pages)]}


if __name__ == "__main__":  # 自我檢查：sample.pptx 第 5、7 頁
    from docling.datamodel.base_models import DocumentStream
    from docling.document_converter import DocumentConverter

    buf = materialize_cell_backgrounds("sample.pptx")
    d = DocumentConverter().convert(DocumentStream(name="sample.pptx", stream=buf)).document
    buf.seek(0)
    l0_blocks = extract_blocks(d, buf)
    by_page = {s["page_no"]: s["blocks"] for s in l0_blocks["slides"]}
    flow = by_page[5][0]
    assert [(e["from_text"], e["to_text"], e["directed"]) for e in flow["edges"]] == \
        [("光阻塗佈", "曝光", True), ("曝光", "顯影", True), ("顯影", "蝕刻", True)], flow
    tb = next(b for b in by_page[7] if b["type"] == "table")
    assert [(c["row"], c["col"], c["source"]) for c in tb["cell_images"]] == \
        [(1, 1, "overlay"), (2, 1, "cell_background")], tb
    l0_pages = deck_manifest(d, l0_blocks)
    assert len(l0_pages["slides"]) == 9 and l0_pages["slides"][4]["blocks"] == ["p5-b0"]
    assert l0_pages["slides"][0]["notes"] == ["講者備註：良率數據來自 FAB18 內部報表。"]
    print("ok")
