"""閱讀與人工校驗用的輸出：view.md、view.html。

out/<檔名>/
    view.md / view.html
    slides/p5.png     LibreOffice 轉出的投影片圖（版面可能與 PowerPoint 略有差異）
    images/pic-4.png  L0 圖片原圖
    L0_review.json       人工校驗層（serve.py 存檔時寫入）；不改 L0 / L0_images.json，輸出時才套用

L0_review.json：
    {"updated_at": "...", "items": {
      "#/texts/17":   {"text": "改後", "orig": "原文", "verified": true},
      "#/tables/2":   {"cells": {"1,2": {"text": "改後", "orig": "原文"}}},
      "#/pictures/0": {"type": "wafer_map", "description": "改後", "orig_description": "VLM 原文"}}}
orig 和目前 L0 / VLM 的值不同時（重新解析過），該筆修正不套用、標為 stale，等人重新確認。
"""
import copy
import json
import shutil
import subprocess
import sys
import tempfile
from html import escape
from pathlib import Path

from docling_core.transforms.serializer.markdown import MarkdownDocSerializer, MarkdownParams
from docling_core.types.doc import (ContentLayer, DescriptionMetaField, DoclingDocument, ListGroup, PictureItem,
                                    PictureMeta, RefItem, TableCell, TableItem, TextItem)

from vlm import output_text


def render_slides(src: Path, out_dir: Path, width=1600) -> bool:
    """每頁轉 PNG：PDF 直接轉；pptx 先用 LibreOffice 轉 PDF。沒有 soffice 時回傳 False。"""
    import pypdfium2 as pdfium

    if src.suffix.lower() == ".pdf":
        out_dir.mkdir(parents=True, exist_ok=True)
        pdf = pdfium.PdfDocument(src)
        for i, page in enumerate(pdf):
            page.render(scale=width / page.get_width()).to_pil().save(out_dir / f"p{i + 1}.png")
        pdf.close()
        return True
    pptx = src
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        print("WARNING: 找不到 LibreOffice（soffice），不附投影片圖", file=sys.stderr)
        return False

    # ponytail: 每次都重轉（數秒），檔案很多時再依 pptx 修改時間跳過
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", tmp, str(pptx)],
                       check=True, capture_output=True, timeout=300)
        pdf = pdfium.PdfDocument(next(Path(tmp).glob("*.pdf")))
        out_dir.mkdir(parents=True, exist_ok=True)
        for i, page in enumerate(pdf):
            page.render(scale=width / page.get_width()).to_pil().save(out_dir / f"p{i + 1}.png")
        pdf.close()
    return True


def _pic_name(ref: str) -> str:
    return f"pic-{ref.rsplit('/', 1)[-1]}.png"


def _cell(table: TableItem, r: int, c: int) -> TableCell | None:
    return next((x for x in table.data.table_cells
                 if x.start_row_offset_idx == r and x.start_col_offset_idx == c), None)


def apply_review(doc: DoclingDocument, vlm: dict | None, review: dict | None):
    """回傳 (套用修正後的 doc 複本, vlm 複本, {ref: {"verified", "edited", "stale"}})，原物件不動。"""
    d, v = doc.model_copy(deep=True), copy.deepcopy(vlm) or {"pictures": {}}
    state = {}
    for ref, r in (review or {}).get("items", {}).items():
        st = state[ref] = {"verified": bool(r.get("verified")), "edited": False, "stale": False}
        try:
            item = RefItem(cref=ref).resolve(d)
        except Exception:  # 重新解析後這個參照不存在了
            st["stale"] = True
            continue
        if "text" in r:
            if getattr(item, "text", None) == r.get("orig"):
                item.text, st["edited"] = r["text"], True
            else:
                st["stale"] = True
        for key, cv in r.get("cells", {}).items():
            row, col = map(int, key.split(","))
            cell = _cell(item, row, col)
            if cell is None and cv.get("orig") == "":  # 原本是空白格（docling 不輸出空格）
                item.data.table_cells.append(TableCell(
                    text=cv["text"], start_row_offset_idx=row, end_row_offset_idx=row + 1,
                    start_col_offset_idx=col, end_col_offset_idx=col + 1))
                st["edited"] = True
            elif cell is not None and cell.text == cv.get("orig"):
                cell.text, st["edited"] = cv["text"], True
            else:
                st["stale"] = True
        if "description" in r or "type" in r:
            entry = v["pictures"].setdefault(ref, {})
            if "description" in r:
                if output_text(entry) == r.get("orig_description", ""):
                    entry["output"], st["edited"] = r["description"], True
                else:
                    st["stale"] = True
            if "type" in r:
                entry["type"], st["edited"] = r["type"], True
    return d, v, state


def prepare(doc: DoclingDocument, l0_blocks: dict, vlm: dict | None, review: dict | None, images: dict | None = None):
    """套用人工校正，圖片描述寫進 meta、儲存格圖片併入儲存格。回傳 (doc 複本, {頁碼: [流程文字]})。
    render_markdown 與 densify.py 共用。images：{picture ref: 連結}，有給時儲存格內標上圖片連結。"""
    images = images or {}
    v, vlm, _ = apply_review(doc, vlm, review)
    for ref, entry in vlm["pictures"].items():
        if text := output_text(entry):
            pic = RefItem(cref=ref).resolve(v)
            pic.meta = pic.meta or PictureMeta()
            pic.meta.description = DescriptionMetaField(text=f"[{entry.get('type', '')}] {text}")

    flows = {}
    for s in l0_blocks["slides"]:
        for b in s["blocks"]:
            if b["type"] == "flow" and b["edges"]:
                flows.setdefault(s["page_no"], []).append("流程：" + "；".join(
                    f"{e['from_text']} {'→' if e['directed'] else '—'} {e['to_text']}" for e in b["edges"]))
            elif b["type"] == "table":
                table = RefItem(cref=b["table"]).resolve(v)
                for ci in b["cell_images"]:
                    pic = RefItem(cref=ci["picture"]).resolve(v)
                    desc = pic.meta.description.text if pic.meta and pic.meta.description else ""
                    word = f"[圖片]({images[ci['picture']]})" if ci["picture"] in images else "[圖片]"
                    label = f"{word}：{' '.join(desc.split())}" if desc.strip() else word
                    cell = _cell(table, ci["row"], ci["col"])
                    if cell is None:
                        table.data.table_cells.append(TableCell(
                            text=label, start_row_offset_idx=ci["row"], end_row_offset_idx=ci["row"] + 1,
                            start_col_offset_idx=ci["col"], end_col_offset_idx=ci["col"] + 1))
                    else:
                        cell.text = f"{cell.text} {label}".strip()
                    pic.content_layer = ContentLayer.INVISIBLE  # 已填進儲存格，不再單獨輸出
    return v, flows


def render_markdown(doc: DoclingDocument, l0_blocks: dict, vlm: dict | None = None, out_dir: Path | None = None,
                    slides: bool = False, review: dict | None = None) -> str:
    """out_dir 有給時把圖片存到 out_dir/images/ 並連結；slides=True 時每頁連到 slides/p<n>.png。"""
    images = {}
    if out_dir:
        (out_dir / "images").mkdir(parents=True, exist_ok=True)
        for pic in doc.pictures:
            if img := pic.get_image(doc):
                img.save(out_dir / "images" / _pic_name(pic.self_ref))
                images[pic.self_ref] = f"images/{_pic_name(pic.self_ref)}"
    v, flows = prepare(doc, l0_blocks, vlm, review, images)

    visited: set[str] = set()  # 共用：圖片會一併輸出它的 caption，避免重複
    parts = []
    for page_no, children in _pages(v):
        head = f"## 第 {page_no} 頁"
        parts.append(f"{head} · [原始投影片](slides/p{page_no}.png)" if slides else head)
        notes = []
        for child in children:
            if child.content_layer == ContentLayer.NOTES:
                notes.append(child.text)
                continue
            if child.content_layer != ContentLayer.BODY or child.self_ref in visited:
                continue
            placeholder = f"![{child.self_ref}]({images[child.self_ref]})" if child.self_ref in images else ""
            ser = MarkdownDocSerializer(doc=v, params=MarkdownParams(image_placeholder=placeholder))
            text = ser.serialize(item=child, visited=visited).text.strip()
            if text:
                parts.append(f"{text}\n<!-- L0:{child.self_ref} p{page_no} -->")
        parts += flows.get(page_no, [])
        parts += [f"> 講者備註：{n}" for n in notes]
    return "\n\n".join(parts) + "\n"


def _page_of(doc, item) -> int | None:
    for p in getattr(item, "prov", []):
        return p.page_no
    for c in getattr(item, "children", []):
        if (n := _page_of(doc, c.resolve(doc))) is not None:
            return n
    return None


def _pages(doc: DoclingDocument) -> list[tuple[int, list]]:
    """[(頁碼, 該頁的頂層元素)]。pptx：body 底下每頁一個 slide-N 群組；PDF：元素直接在 body，依頁碼分組。"""
    top = [c.resolve(doc) for c in doc.body.children]
    if top and all(getattr(g, "name", "").startswith("slide-") for g in top):
        return [(i, [c.resolve(doc) for c in g.children]) for i, g in enumerate(top, start=1)]
    pages = {n: [] for n in sorted(doc.pages)}
    for item in top:
        pages.setdefault(_page_of(doc, item) or 1, []).append(item)
    return sorted(pages.items())


def _box(doc, item):
    """元素在投影片上的範圍（頁寬高的百分比）；群組（清單）取子項目的聯集。"""
    items = [item] if getattr(item, "prov", None) else [c.resolve(doc) for c in getattr(item, "children", [])]
    provs = [p for it in items for p in getattr(it, "prov", [])]
    if not provs:
        return None
    size = doc.pages[provs[0].page_no].size
    bbs = [p.bbox.to_top_left_origin(size.height) for p in provs]  # PDF 原點在左下，pptx 在左上
    l, t = min(x.l for x in bbs), min(x.t for x in bbs)
    r, b = max(x.r for x in bbs), max(x.b for x in bbs)
    return [100 * l / size.width, 100 * t / size.height, 100 * (r - l) / size.width, 100 * (b - t) / size.height]


def _descendants(doc, item) -> list[str]:
    out = []
    for c in getattr(item, "children", []):
        out += [c.cref, *_descendants(doc, c.resolve(doc))]
    return out


def render_html(doc: DoclingDocument, l0_blocks: dict, l0_pages: dict, vlm: dict | None, out_dir: Path, slides: bool,
                review: dict | None = None, types: list[str] | tuple = ()) -> str:
    """左邊投影片圖、右邊解析結果，滑鼠移到任一邊另一邊會亮起。
    編輯模式：文字、表格儲存格、圖片類型與描述可改，每個元素可勾「已確認」；經 serve.py 儲存到 L0_review.json。
    圖片需已由 render_markdown(out_dir=...) 存到 out_dir/images/。"""
    from docling_core.transforms.serializer.html import HTMLDocSerializer, HTMLParams
    from markdown_it import MarkdownIt

    md = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable("table")  # 不放行原始 HTML
    orig_doc, orig_vlm = doc, vlm or {"pictures": {}}
    doc, vlm, state = apply_review(doc, vlm, review)
    ser = HTMLDocSerializer(doc=doc, params=HTMLParams(enable_chart_tables=True, include_annotations=False))
    type_names = list(dict.fromkeys([*types, *(e["type"] for e in vlm["pictures"].values() if e.get("type"))]))
    cell_of = {ci["picture"]: (b["table"], ci) for s in l0_blocks["slides"] for b in s["blocks"]
               if b["type"] == "table" for ci in b["cell_images"]}
    flows = {s["page_no"]: [b for b in s["blocks"] if b["type"] == "flow"] for s in l0_blocks["slides"]}
    titles = {s["page_no"]: s["title"] or "" for s in l0_pages["slides"]}
    keep = {ref: r for ref, r in (review or {}).get("items", {}).items() if state.get(ref, {}).get("stale")}

    def orig(ref):
        return RefItem(cref=ref).resolve(orig_doc)

    def text_html(it, tag="p"):
        return (f'<{tag} class=ed data-ref="{it.self_ref}" data-orig="{escape(orig(it.self_ref).text)}">'
                f'{escape(it.text)}</{tag}>')

    def list_html(g):  # 子清單掛在項目底下；可編輯範圍只包項目自己的文字
        lis = []
        for c in (x.resolve(doc) for x in g.children):
            subs = [list_html(s) for s in (x.resolve(doc) for x in c.children) if isinstance(s, ListGroup)]
            if isinstance(c, TextItem):
                lis.append(f"<li>{text_html(c, 'span')}{''.join(subs)}</li>")
            elif isinstance(c, ListGroup):
                lis.append(f"<li>{list_html(c)}</li>")
        return f"<ul>{''.join(lis)}</ul>"

    def table_html(t):
        o, seen, rows = orig(t.self_ref), set(), []
        for r, row in enumerate(t.data.grid):
            cells = []
            for c, cell in enumerate(row):
                key = (cell.start_row_offset_idx, cell.start_col_offset_idx)
                if key in seen:
                    continue
                seen.add(key)
                tag = "th" if cell.column_header else "td"
                span = (f' rowspan={cell.row_span}' if cell.row_span > 1 else "") + \
                       (f' colspan={cell.col_span}' if cell.col_span > 1 else "")
                cells.append(f'<{tag} class=ed-cell data-rc="{key[0]},{key[1]}" '
                             f'data-orig="{escape(o.data.grid[r][c].text)}"{span}>{escape(cell.text)}</{tag}>')
            rows.append(f"<tr>{''.join(cells)}</tr>")
        return f'<table data-ref="{t.self_ref}">{"".join(rows)}</table>'

    def picture_html(p, visited):
        ref, e, oe = p.self_ref, vlm["pictures"].get(p.self_ref, {}), orig_vlm["pictures"].get(p.self_ref, {})
        img = out_dir / "images" / _pic_name(ref)
        if not img.exists() and not e:  # 原生圖表：沒有圖檔，顯示 docling 還原的資料表（不可編輯）
            return (ser.serialize(item=p, visited=visited).text
                    .replace('<details class="docling-meta">', '<details class="docling-meta" open>')
                    .replace("<summary>Meta</summary>", "<summary>原生圖表資料</summary>"))
        cap = ser.serialize(item=p, visited=visited).text  # 只剩 caption（若有）
        desc, typ = output_text(e), e.get("type") or ""
        badge = typ or e.get("skipped") or ("失敗" if "error" in e else "")
        opts = "".join(f"<option{' selected' if n == typ else ''}>{escape(n)}</option>" for n in type_names)
        where = ""
        if ref in cell_of:
            t, ci = cell_of[ref]
            where = f'<p class=hint>位於表格 {t} 第 {ci["row"]} 列第 {ci["col"]} 欄（{ci["source"]}）</p>'
        return (f'<figure>{f"<img src=images/{_pic_name(ref)} alt>" if img.exists() else ""}{cap}{where}'
                f'<span class="badge view">{escape(badge)}</span>'
                f'<select class="ed-type edit" data-ref="{ref}" data-orig="{escape(oe.get("type") or "")}">'
                f'<option value="">（未分類）</option>{opts}</select>'
                f'<div class="desc view">{md.render(desc) if desc else ""}</div>'
                f'<textarea class="ed-desc edit" data-ref="{ref}" data-orig="{escape(output_text(oe))}" '
                f'rows=6>{escape(desc)}</textarea>'
                f'{f"<pre class=err>{escape(e.get("error", ""))}</pre>" if "error" in e else ""}</figure>')

    visited: set[str] = set()
    sections, nav = [], []
    total = verified = 0
    for page_no, children in _pages(doc):
        boxes, rows, notes = [], [], []
        for child in children:
            ref = child.self_ref
            if child.content_layer == ContentLayer.NOTES:
                notes.append(escape(child.text))
                continue
            if child.content_layer != ContentLayer.BODY or ref in visited:
                continue
            if isinstance(child, PictureItem):
                body = picture_html(child, visited)
            elif isinstance(child, TableItem):
                body = table_html(child)
            elif isinstance(child, ListGroup):
                body = list_html(child)
            elif isinstance(child, TextItem):
                body = text_html(child) if child.text.strip() else ""
            else:
                body = ser.serialize(item=child, visited=visited).text
            visited.add(ref)
            if not body.strip():
                continue
            # 清單的修正記在各個 list item 上；旗標要看整串（勾「已確認」則記在清單本身）
            subs = [state.get(r, {}) for r in [ref, *_descendants(doc, child)]]
            st = {"verified": state.get(ref, {}).get("verified"),
                  "edited": any(s.get("edited") for s in subs), "stale": any(s.get("stale") for s in subs)}
            total += 1
            verified += bool(st.get("verified"))
            flags = (('<span class="flag ok">✓ 已確認</span>' if st.get("verified") else "") +
                     ('<span class="flag edited">已修正</span>' if st.get("edited") else "") +
                     ('<span class="flag stale">⚠ 原始內容已變動，修正未套用</span>' if st.get("stale") else ""))
            check = (f'<label class="chk edit"><input type=checkbox class=ver data-ref="{ref}"'
                     f'{" checked" if st.get("verified") else ""}> 已確認</label>')
            box = _box(doc, child)
            if box:
                boxes.append(f'<div class=box data-ref="{ref}" style="left:{box[0]:.2f}%;top:{box[1]:.2f}%;'
                             f'width:{box[2]:.2f}%;height:{box[3]:.2f}%"></div>')
            rows.append(f'<div class=item data-ref="{ref}"><div class=meta>{flags}{check}'
                        f'<code class=ref>{ref}</code></div>{body}</div>')
        for f in flows.get(page_no, []):
            line = "；".join(f"{escape(e['from_text'])} {'→' if e['directed'] else '—'} {escape(e['to_text'])}"
                            for e in f["edges"])
            rows.append(f'<div class="item flow" data-ref="{" ".join(f["items"])}"><div class=meta>'
                        f'<code class=ref>block {f["id"]}</code></div><p>流程：{line}</p></div>')
        rows += [f'<div class=notes>講者備註：{n}</div>' for n in notes]
        title = escape(titles.get(page_no, ""))
        nav.append(f'<a href="#p{page_no}">{page_no}. {title}</a>')
        stage = (f'<img src="slides/p{page_no}.png" alt="第 {page_no} 頁">' if slides
                 else '<div class=noimg>沒有投影片圖（需要 LibreOffice）</div>')
        sections.append(f'<section id="p{page_no}"><h2>第 {page_no} 頁 · {title}</h2><div class=grid>'
                        f'<div class=stage>{stage}{"".join(boxes)}</div>'
                        f'<div class=items>{"".join(rows)}</div></div></section>')

    releases = sorted((int(p.name[1:]), p) for p in (out_dir / "releases").glob("v*") if p.name[1:].isdigit())
    if releases:
        n, p = releases[-1]
        when = json.loads((p / "manifest.json").read_text()).get("created_at", "")
        release = (f'<span class=progress>最新定稿 <a href="releases/v{n}/manifest.json">v{n}</a>'
                   f'（{escape(when.replace("T", " "))}）</span>')
    else:
        release = "<span class=progress>尚未定稿</span>"
    if (out_dir / "l1.html").exists():  # densify.py 產生；L1 只抽查，唯讀
        release += ' <a class=progress href="l1.html">L1 事實</a>'
    data = json.dumps({"stem": out_dir.name, "keep": keep, "base": (review or {}).get("updated_at", "")},
                      ensure_ascii=False).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(doc.name)} · 解析結果</title>
<style>
:root {{ --bg:#F6F5F1; --card:#FFFFFF; --ink:#1B2433; --muted:#667085; --line:#DEDBD2; --accent:#D9692B; --hl:rgba(217,105,43,.16);
         --ok:#2E7D4F; --warn:#B45309; --edit:#FFF7E6; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#141922; --card:#1D2430; --ink:#E6EAF0; --muted:#98A2B3; --line:#2E3746;
         --accent:#F0904F; --hl:rgba(240,144,79,.18); --ok:#6CC08B; --warn:#F2B35A; --edit:#2A2618; }} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.6 "PingFang TC","Noto Sans TC","Microsoft JhengHei",sans-serif; }}
header {{ position:sticky; top:0; z-index:5; background:var(--bg); border-bottom:1px solid var(--line); padding:12px 24px; }}
.bar {{ display:flex; align-items:center; gap:12px; margin-bottom:6px; }}
header h1 {{ margin:0; font-size:18px; flex:1; }}
.progress {{ font-size:13px; color:var(--muted); }}
button {{ font:inherit; font-size:14px; border:1px solid var(--line); background:var(--card); color:var(--ink); border-radius:6px; padding:4px 12px; cursor:pointer; }}
button.primary {{ background:var(--accent); border-color:var(--accent); color:#fff; }}
button:disabled {{ opacity:.5; cursor:default; }}
#status {{ font-size:13px; color:var(--muted); }}
nav {{ display:flex; flex-wrap:wrap; gap:6px; }}
nav a {{ font-size:13px; color:var(--ink); text-decoration:none; border:1px solid var(--line); border-radius:999px; padding:2px 10px; background:var(--card); }}
nav a:hover {{ border-color:var(--accent); }}
section {{ padding:20px 24px 8px; scroll-margin-top:110px; }}
h2 {{ font-size:18px; margin:0 0 12px; }}
.grid {{ display:grid; grid-template-columns:minmax(0,1.1fr) minmax(0,1fr); gap:20px; align-items:start; }}
@media (max-width: 900px) {{ .grid {{ grid-template-columns:1fr; }} .stage {{ position:relative; top:0; }} }}
.stage {{ position:sticky; top:110px; border:1px solid var(--line); border-radius:8px; overflow:hidden; background:#fff; }}
.stage img {{ display:block; width:100%; }}
.noimg {{ aspect-ratio:4/3; display:grid; place-items:center; color:var(--muted); }}
.box {{ position:absolute; border:2px solid transparent; border-radius:3px; cursor:pointer; }}
.box:hover, .box.on {{ border-color:var(--accent); background:var(--hl); }}
.items {{ display:flex; flex-direction:column; gap:8px; }}
.item {{ background:var(--card); border:1px solid var(--line); border-radius:8px; padding:8px 12px; overflow-x:auto; }}
.item.on, .item:hover {{ border-color:var(--accent); box-shadow:0 0 0 2px var(--hl); }}
.item p {{ margin:2px 0; }} .item ul {{ margin:2px 0; padding-left:20px; }}
.meta {{ float:right; display:flex; gap:6px; align-items:center; margin-left:8px; }}
.ref {{ font-size:11px; color:var(--muted); }}
.flag {{ font-size:11px; font-weight:700; border-radius:999px; padding:0 7px; border:1px solid; }}
.flag.ok {{ color:var(--ok); }} .flag.edited {{ color:var(--accent); }} .flag.stale {{ color:var(--warn); }}
table {{ border-collapse:collapse; font-size:14px; margin:4px 0; }}
th, td {{ border:1px solid var(--line); padding:3px 8px; text-align:left; }}
figure {{ margin:0; }} figure img {{ max-width:180px; max-height:140px; border:1px solid var(--line); border-radius:4px; background:#fff; }}
.badge {{ display:inline-block; font-size:12px; font-weight:700; color:var(--accent); border:1px solid var(--accent); border-radius:999px; padding:0 8px; margin:4px 0; }}
.badge:empty {{ display:none; }}
.desc {{ font-size:14px; }} .desc p, .desc ul {{ margin:4px 0; }} .desc h1, .desc h2, .desc h3 {{ font-size:15px; margin:6px 0 2px; }}
pre.err {{ white-space:pre-wrap; font:inherit; font-size:14px; margin:4px 0 0; color:#C2410C; }}
.hint {{ font-size:13px; color:var(--muted); }}
.flow {{ border-style:dashed; }}
.notes {{ font-size:14px; color:var(--muted); border-left:3px solid var(--line); padding:4px 10px; }}
details summary {{ font-size:13px; color:var(--muted); cursor:pointer; }}
.docling-meta-field[data-meta-name=classification] {{ display:none; }}
.docling-meta-field-label {{ display:none; }}
/* 編輯模式 */
.edit {{ display:none; }}
body.editing .edit {{ display:revert; }}
body.editing .view {{ display:none; }}
body.editing .ed, body.editing .ed-cell {{ background:var(--edit); outline:1px dashed var(--line); cursor:text; }}
body.editing .ed:focus, body.editing .ed-cell:focus {{ outline:2px solid var(--accent); }}
.dirty {{ box-shadow:inset 3px 0 0 var(--accent); }}
textarea.ed-desc {{ width:100%; font:inherit; font-size:14px; margin-top:4px; background:var(--edit); color:var(--ink); border:1px solid var(--line); border-radius:4px; padding:6px; }}
select.ed-type {{ font:inherit; font-size:13px; margin:4px 0; }}
.chk {{ font-size:12px; white-space:nowrap; }}
#home {{ font-size:13px; color:var(--muted); text-decoration:none; white-space:nowrap; }}
.progress a {{ color:var(--accent); }}
</style></head><body>
<header><div class=bar><a id=home class=served href="../">← 文件清單</a><h1>{escape(doc.name)}</h1>
<span class=progress>已確認 {verified} / {total}</span>
{release}
<span id=status></span>
<button id=toggle>編輯模式：關</button>
<button id=save class=primary disabled>儲存</button>
<button id=publish class=served>確認送出（定稿）</button></div>
<nav>{"".join(nav)}</nav></header>
{"".join(sections)}
<script>
const DATA = {data};
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const status = t => document.getElementById('status').textContent = t;

// 同一個 L0 參照的元素一起亮：右邊 .item 與左邊 .box（flow 列出多個參照）
const refsOf = el => el.dataset.ref.split(' ');
function mark(el, on) {{
  const sec = el.closest('section');
  for (const ref of refsOf(el))
    $$('.box[data-ref], .item[data-ref]', sec).forEach(x => {{ if (refsOf(x).includes(ref)) x.classList.toggle('on', on); }});
}}
$$('.box, .item').forEach(el => {{
  el.addEventListener('mouseenter', () => mark(el, true));
  el.addEventListener('mouseleave', () => mark(el, false));
}});
$$('.box').forEach(b => b.addEventListener('click', () => {{
  const it = b.closest('section').querySelector(`.item[data-ref="${{b.dataset.ref}}"]`);
  it && it.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
}}));

// 編輯模式
const canSave = location.protocol.startsWith('http');
let editing = false, dirty = false;
const toggle = document.getElementById('toggle'), save = document.getElementById('save');
toggle.onclick = () => {{
  editing = !editing;
  document.body.classList.toggle('editing', editing);
  $$('.ed, .ed-cell').forEach(el => el.contentEditable = editing);
  toggle.textContent = '編輯模式：' + (editing ? '開' : '關');
  if (editing && !canSave) status('直接開檔無法儲存，請執行 uv run python serve.py 後從網址開啟');
}};
document.addEventListener('input', e => {{
  if (!e.target.closest('.items')) return;
  dirty = true; save.disabled = !canSave; status('有未儲存的修改');
  e.target.closest('.item')?.classList.add('dirty');
}});
addEventListener('beforeunload', e => {{ if (dirty) e.preventDefault(); }});
const clean = s => s.replace(/\\u00a0/g, ' ').trim();

function collect() {{
  const items = structuredClone(DATA.keep);  // 尚未套用（stale）的舊修正保留，不因這次儲存而遺失
  const get = ref => items[ref] ??= {{}};
  $$('.ed').forEach(el => {{
    const t = clean(el.innerText);
    if (t !== el.dataset.orig) Object.assign(get(el.dataset.ref), {{ text: t, orig: el.dataset.orig }});
  }});
  $$('table[data-ref]').forEach(tb => $$('.ed-cell', tb).forEach(td => {{
    const t = clean(td.innerText);
    if (t !== td.dataset.orig) (get(tb.dataset.ref).cells ??= {{}})[td.dataset.rc] = {{ text: t, orig: td.dataset.orig }};
  }}));
  $$('textarea.ed-desc').forEach(ta => {{
    if (ta.value.trim() !== ta.dataset.orig.trim())
      Object.assign(get(ta.dataset.ref), {{ description: ta.value.trim(), orig_description: ta.dataset.orig }});
  }});
  $$('select.ed-type').forEach(s => {{ if (s.value !== s.dataset.orig) get(s.dataset.ref).type = s.value; }});
  $$('input.ver:checked').forEach(c => get(c.dataset.ref).verified = true);
  return items;
}}
save.onclick = async () => {{
  save.disabled = true; status('儲存中…');
  try {{
    const r = await fetch('/api/review/' + encodeURIComponent(DATA.stem), {{ method: 'POST',
      headers: {{ 'Content-Type': 'application/json' }}, body: JSON.stringify({{ items: collect(), base: DATA.base }}) }});
    if (r.status === 409) throw new Error('別人已經存了新版本。你的修改還在畫面上，請先另外記下，重新整理後再改');
    if (!r.ok) throw new Error(await r.text());
    dirty = false; status('已儲存'); location.reload();
  }} catch (err) {{ save.disabled = false; status('儲存失敗：' + err.message); }}
}};
if (!canSave) $$('.served').forEach(el => el.style.display = 'none');
document.getElementById('publish').onclick = async () => {{
  if (dirty) return status('請先儲存修改再定稿');
  if (!confirm('把目前的校正結果定稿成新版本？定稿後內容不會再改，之後修改會成為下一個版本。')) return;
  status('定稿中…');
  try {{
    const r = await fetch('/api/publish/' + encodeURIComponent(DATA.stem), {{ method: 'POST' }});
    if (!r.ok) throw new Error(await r.text());
    const m = await r.json();
    status(`已定稿 v${{m.version}}`); location.reload();
  }} catch (err) {{ status('定稿失敗：' + err.message); }}
}};
$$('input.ver').forEach(c => c.addEventListener('change', () => {{ dirty = true; save.disabled = !canSave; status('有未儲存的修改'); }}));
$$('select.ed-type').forEach(s => s.addEventListener('change', () => {{ dirty = true; save.disabled = !canSave; status('有未儲存的修改'); }}));
</script>
</body></html>
"""


def rebuild(out_dir: Path, types=()) -> None:
    """從 out_dir 裡的 L0_* 重新產生 view.md 與 view.html（parse.py 與 serve.py 共用）。"""
    def load(name):
        p = out_dir / name
        return json.loads(p.read_text()) if p.exists() else None

    doc = DoclingDocument.load_from_json(out_dir / "L0_document.json")
    l0_blocks, l0_pages, vlm, review = load("L0_blocks.json"), load("L0_pages.json"), load("L0_images.json"), load("L0_review.json")
    slides = (out_dir / "slides" / "p1.png").exists()
    (out_dir / "view.md").write_text(render_markdown(doc, l0_blocks, vlm, out_dir, slides, review))
    (out_dir / "view.html").write_text(render_html(doc, l0_blocks, l0_pages, vlm, out_dir, slides, review, types))


if __name__ == "__main__":  # 自我檢查：sample.pptx（不打 VLM、不轉投影片圖）
    from docling.datamodel.base_models import DocumentStream
    from docling.document_converter import DocumentConverter

    from blocks import deck_manifest, extract_blocks, materialize_cell_backgrounds

    buf = materialize_cell_backgrounds("sample.pptx")
    d = DocumentConverter().convert(DocumentStream(name="sample.pptx", stream=buf)).document
    buf.seek(0)
    l0_blocks = extract_blocks(d, buf)
    l0_pages = deck_manifest(d, l0_blocks)
    out = Path(tempfile.mkdtemp())
    md = render_markdown(d, l0_blocks, out_dir=out)
    assert md.count("## 第 ") == 9 and "slides/p1.png" not in md
    assert "流程：光阻塗佈 → 曝光；曝光 → 顯影；顯影 → 蝕刻" in md
    assert "> 講者備註：講者備註：良率數據來自 FAB18 內部報表。" in md
    assert md.count("](images/pic-") >= 6 and (out / "images" / "pic-0.png").exists()
    assert md.count("[圖片](images/") == 2  # 表格儲存格裡的兩張圖連到原圖
    assert md.count("缺陷密度 (defects/cm²)") == 2  # 兩張原生圖表的標題各一次，沒有重複
    assert "<!-- L0:#/texts/0 p1 -->" in md
    assert d.export_to_markdown().count("[圖片") == 0  # L0 本身沒被改

    page = render_html(d, l0_blocks, l0_pages, None, out, slides=False)
    assert page.count("<section id=") == 9 and page.count("class=box") > 30
    assert '<table data-ref="#/tables/2">' in page and "位於表格 #/tables/2 第 2 列第 1 欄（cell_background）" in page
    assert "流程：光阻塗佈 → 曝光" in page and "講者備註：講者備註：良率數據" in page
    assert "<details class=\"docling-meta\" open>" in page  # 原生圖表資料預設展開
    table_item = page.split('<div class=item data-ref="#/tables/2">')[1].split("<div class=item")[0]
    assert "<img" not in table_item, "表格不該顯示同編號圖片（#/tables/2 ≠ #/pictures/2）"

    # 人工校驗層：文字、儲存格（含原本空白格）、圖片描述；orig 不符的標 stale 不套用
    t0 = d.texts[0].text
    review = {"items": {
        "#/texts/0": {"text": "N3 良率檢討（已校正）", "orig": t0, "verified": True},
        "#/texts/1": {"text": "不該套用", "orig": "這不是原文"},
        "#/tables/2": {"cells": {"1,2": {"text": "E1 外觀為藍色方形", "orig": "藍色方形為 E1 外觀"},
                                 "1,1": {"text": "見照片", "orig": ""}}},
        "#/pictures/0": {"type": "wafer_map", "description": "4 個缺陷點", "orig_description": ""}}}
    rd, rv, st = apply_review(d, None, review)
    assert rd.texts[0].text == "N3 良率檢討（已校正）" and d.texts[0].text == t0  # 原 doc 不動
    assert st["#/texts/0"] == {"verified": True, "edited": True, "stale": False}
    assert st["#/texts/1"]["stale"] and rd.texts[1].text == d.texts[1].text
    assert [_cell(rd.tables[2], 1, c).text for c in (1, 2)] == ["見照片", "E1 外觀為藍色方形"]
    assert rv["pictures"]["#/pictures/0"]["output"] == "4 個缺陷點"
    md2 = render_markdown(d, l0_blocks, out_dir=out, review=review)
    assert "N3 良率檢討（已校正）" in md2 and "E1 外觀為藍色方形" in md2 and "[wafer_map] 4 個缺陷點" in md2
    page2 = render_html(d, l0_blocks, l0_pages, None, out, slides=False, review=review)
    assert "已確認 1 / " in page2 and "⚠ 原始內容已變動" in page2
    assert f'data-orig="{escape(t0)}">N3 良率檢討（已校正）' in page2  # 顯示改後、diff 基準仍是原文
    assert '"#/texts/1"' in page2.split("const DATA = ")[1].split(";")[0]  # stale 修正會隨下次儲存保留
    first = page2.split('<section id="p1">')[1].split("</section>")[0]
    assert "主要改善：CMP 均勻度" in first and "下季目標 94%" in first  # 巢狀清單的子項目沒被漏掉
    assert first.index("主要改善") < first.index("下季目標")
    print("ok")
