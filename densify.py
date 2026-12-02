"""L1 Densify：以頁為單位，把 L0（套用人工校正後）改寫成主題區塊（block）與可獨立成立的原子事實（fact）。

輸入 out_dir 裡的 L0_*，輸出：
    L1_facts.json  {"model", "pages": [{page_no, input_hash, blocks: [{id, summary, facts: [{id, kind, fact, data, refs}]}],
                                        dropped: [{ref, reason}], issues: [{facts, note}], warnings: [...]}]}
    L1_facts.md    閱讀版
每頁輸出都經程式驗證（不靠提示詞）：
    refs 必須存在；本頁每個元素都要被某條 fact 引用或列入 dropped；fact 裡的數字要能在它引用的元素中找到。
    沒通過就把問題附在提示詞後重試一次，仍有問題記在 warnings。
快取：同一頁的提示詞（含內容）、模型與 CHECK_VERSION 都沒變就沿用上次結果。
模型：.env 的 DENSIFY_MODEL（純文字模型，例如 gpt-oss-120b）；提示詞在 densify.yaml。

    uv run python densify.py out/sample [--refresh 6 7 | all] [--config densify.yaml]
    uv run python densify.py            自我檢查（假模型，不打 API）
"""
import argparse
import json
import os
import re
import string
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from docling_core.transforms.serializer.markdown import MarkdownDocSerializer, MarkdownParams
from docling_core.types.doc import ContentLayer, DoclingDocument

from view import _descendants, _pages, prepare
from vlm import Client, _hash

VARS = {"doc_context", "prev_page", "page_no", "elements", "kinds"}
STR = {"type": "string"}
FIELDS = {"subject": STR, "attribute": STR, "value": STR, "unit": STR, "time": STR, "predicate": STR,
          "object": STR, "steps": {"type": "array", "items": STR}, "term": STR, "definition": STR}
NUM = re.compile(r"\d+(?:\.\d+)?")
CHECK_VERSION = 7  # 驗證或輸出後處理的邏輯改了就加一，讓快取失效


def load_config(path="densify.yaml") -> dict:
    cfg = yaml.safe_load(Path(path).read_text())
    names = [k["name"] for k in cfg["kinds"]]
    if "statement" not in names or len(set(names)) != len(names):
        raise ValueError(f"{path}：kinds 必須有 statement，且名稱不可重複")
    for k in cfg["kinds"]:
        if bad := set(k.get("fields", [])) - FIELDS.keys():
            raise ValueError(f"{path}：{k['name']} 的欄位 {sorted(bad)} 不支援，可用：{sorted(FIELDS)}")
    try:
        used = {f for _, f, _, _ in string.Formatter().parse(cfg["prompt"]) if f is not None}
    except ValueError as e:
        raise ValueError(f"{path}：prompt 的大括號有誤（字面上的大括號要寫兩個）：{e}") from None
    if bad := used - VARS:
        raise ValueError(f"{path}：prompt 用了不存在的變數 {sorted(bad)}，可用：{sorted(VARS)}")
    return cfg


# 不用 response_format=json_schema：vLLM 的格式約束搭配 gpt-oss 會無限輸出空白直到 max_tokens。
# 改成提示詞附格式、程式解析與檢查結構（錯了就跟其他問題一起重試）。
FORMAT = """

# 輸出格式
只輸出一個 JSON 物件，不要有其他文字：
{"blocks": [{"summary": "…", "facts": [{"id": "f1", "kind": "metric", "fact": "…", "data": {"subject": "…"}, "refs": ["#/texts/1"]}]}],
 "dropped": [{"ref": "#/texts/2", "reason": "…"}],
 "issues": [{"facts": ["f1", "f2"], "note": "…"}]}"""


def parse(text: str, kinds: set) -> dict:
    """模型輸出 → dict；結構不對丟 ValueError。kind 不在清單裡的改成 statement。"""
    try:
        out = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except ValueError as e:
        raise ValueError(f"不是合法的 JSON：{e}") from None
    ok = isinstance(out, dict) and all(isinstance(out.get(k), list) for k in ("blocks", "dropped", "issues"))
    for b in out.get("blocks", []) if ok else []:
        ok = ok and isinstance(b, dict) and isinstance(b.get("summary"), str) and isinstance(b.get("facts"), list)
        for f in b.get("facts", []) if ok else []:
            ok = ok and isinstance(f, dict) and all(isinstance(f.get(k), str) for k in ("id", "fact")) \
                and isinstance(f.get("refs"), list) and all(isinstance(r, str) for r in f["refs"])
            if ok:
                f["kind"] = f.get("kind") if f.get("kind") in kinds else "statement"
                f["data"] = f.get("data") if isinstance(f.get("data"), dict) else {}
    ok = ok and all(isinstance(d, dict) and isinstance(d.get("ref"), str) for d in out["dropped"]) \
        and all(isinstance(i, dict) and isinstance(i.get("facts"), list) and isinstance(i.get("note"), str)
                for i in out["issues"])
    if not ok:
        raise ValueError("JSON 結構不符合輸出格式")
    for d in out["dropped"]:
        d.setdefault("reason", "")
    return out


def page_inputs(doc, l0_blocks, vlm, review) -> list[dict]:
    """[{page_no, elements: [{ref, label, text, covers}], flows}]；covers 是這個元素涵蓋的所有 ref（子項目、圖說）。"""
    v, flows = prepare(doc, l0_blocks, vlm, review)
    visited: set[str] = set()
    ser = MarkdownDocSerializer(doc=v, params=MarkdownParams(image_placeholder=""))
    pages = []
    for page_no, children in _pages(v):
        els = []
        for child in children:
            if child.self_ref in visited or child.content_layer not in (ContentLayer.BODY, ContentLayer.NOTES):
                continue
            notes = child.content_layer == ContentLayer.NOTES
            text = (child.text if notes else ser.serialize(item=child, visited=visited).text).strip()
            if not text:  # 跳過的圖片（logo）、空元素
                continue
            label = getattr(getattr(child, "label", None), "value", "")
            caps = [c.cref for c in getattr(child, "captions", [])]
            els.append({"ref": child.self_ref, "label": "講者備註" if notes else label, "text": text,
                        "covers": [child.self_ref, *_descendants(v, child), *caps]})
        pages.append({"page_no": page_no, "elements": els, "flows": flows.get(page_no, [])})
    return pages


def _els_text(page, limit=None) -> str:
    text = "\n\n".join(f"[{e['ref']} · {e['label']}]\n{e['text']}" for e in page["elements"])
    text += "".join(f"\n\n（由箭頭還原的流程）{f}" for f in page["flows"])
    return text if limit is None or len(text) <= limit else text[:limit] + "…（截斷）"


def render_prompt(cfg, page, pages, doc_name, titles) -> str:
    i = next(k for k, p in enumerate(pages) if p is page)
    cover = _els_text(pages[0], 800) if pages and pages[0] is not page else "（本頁即封面）"
    ctx = "\n".join([f"檔名：{doc_name}",
                     "各頁標題：" + "；".join(f"p{n} {t}" for n, t in titles.items() if t),
                     f"封面內容：\n{cover}"])
    kinds = "\n".join(f"  - {k['name']}：{k['description']}" + (f"（data 欄位：{', '.join(k['fields'])}）" if k.get("fields") else "")
                      for k in cfg["kinds"])
    return cfg["prompt"].format(doc_context=ctx, prev_page=_els_text(pages[i - 1], 1500) if i else "（無）",
                                page_no=page["page_no"], elements=_els_text(page), kinds=kinds) + FORMAT


# 千分位：「1,000」「1 000」→ 1000。前面緊接英數字時不算（「Q1 120」是 Q1 與 120，不是 1120）
_THOUSANDS = re.compile(r"(?<![A-Za-z0-9.])\d{1,3}(?:[, \u00a0\u2009\u202f]\d{3})+(?:\.\d+)?(?!\d)")
REF_IN_TEXT = re.compile(r"#/[a-z_]+/\d+")
_SCALE = {"萬": 1e4, "万": 1e4, "億": 1e8, "亿": 1e8, "thousand": 1e3, "million": 1e6, "billion": 1e9}
_TOKEN = re.compile(r"(\d+(?:\.\d+)?)(?:\s*(萬|万|億|亿|thousand|million|billion))?", re.I)


def _key(x: float) -> float:
    return float(f"{x:.12g}")  # 0.3 * 1e8 這類浮點誤差


def _tokens(text: str) -> list[tuple[str, set]]:
    """[(原文數字, 可接受的值)]。先移除內部編號（#/pictures/2）、合併千分位；「2000 萬」同時是 2000 與 20000000。"""
    text = _THOUSANDS.sub(lambda m: re.sub(r"[, \u00a0\u2009\u202f]", "", m.group()), REF_IN_TEXT.sub("", text))
    return [(n, {_key(float(n))} | ({_key(float(n) * _SCALE[u.lower()])} if u else set()))
            for n, u in _TOKEN.findall(text)]


def _values(text: str) -> set:
    return set().union(*(v for _, v in _tokens(text)))


def _nums(text: str) -> list[str]:
    return [n for n, _ in _tokens(text)]


def check(page, out, owner, texts) -> list[dict]:
    """驗證模型輸出（會就地修正 refs、加上 auto_refs）。owner：任何 ref → 所屬頂層元素 ref（全文件）；
    texts：頂層元素 ref → 文字；page["title_ref"]：本頁標題元素。
    事實裡找不到的數字：在本頁標題 → 補標題 ref；全部在本頁某元素、且只有這一個元素符合 → 補該元素（多個符合就分不清出處，不補）。"""
    problems, cited = [], set()
    title = page.get("title_ref")
    for b in out["blocks"]:
        for f in b["facts"]:
            if bad := [r for r in f["refs"] if r not in owner]:
                problems.append({"type": "bad_ref", "fact": f["id"], "refs": bad})
            f["refs"] = [r for r in f["refs"] if r in owner]
            src = set().union(*(_values(texts[t]) for t in {owner[r] for r in f["refs"]}))
            missing = [(n, v) for n, v in _tokens(f["fact"]) if not v & src]
            auto = []
            if missing and title and title not in f["refs"] and any(v & _values(texts[title]) for _, v in missing):
                auto.append(title)  # 模型用頁標題補全卻沒列出處
                missing = [(n, v) for n, v in missing if not v & _values(texts[title])]
            if missing and not any(v & {_key(page.get("page_no", -1))} for _, v in missing):  # 頁碼不補
                hits = [e["ref"] for e in page["elements"] if e["ref"] not in f["refs"] + auto
                        and all(v & _values(e["text"]) for _, v in missing)]
                if len(hits) == 1:  # 例如引用了圖表標題，數字其實在圖表裡
                    auto.append(hits[0])
                    missing = []
            if auto:
                f["refs"] += auto
                f["auto_refs"] = auto
            if missing:
                problems.append({"type": "number_not_in_source", "fact": f["id"], "numbers": [n for n, _ in missing]})
            if REF_IN_TEXT.search(f["fact"]):
                problems.append({"type": "ref_in_text", "fact": f["id"]})
            cited |= {owner[r] for r in f["refs"]}
        page_vals = set().union(*(_values(e["text"]) for e in page["elements"]))
        if missing := [n for n, v in _tokens(b["summary"]) if not v & page_vals]:
            problems.append({"type": "summary_number_not_in_source", "summary": b["summary"], "numbers": missing})
        if REF_IN_TEXT.search(b["summary"]):
            problems.append({"type": "ref_in_text", "summary": b["summary"]})
    dropped = {owner[d["ref"]] for d in out["dropped"] if d["ref"] in owner}
    if uncovered := [e["ref"] for e in page["elements"] if e["ref"] not in cited | dropped]:
        problems.append({"type": "uncovered", "refs": uncovered})
    return problems


_EXPLAIN = {"bad_json": "輸出格式錯誤", "bad_ref": "引用了不存在的 ref", "number_not_in_source": "數字在引用的元素中找不到（請照原文寫並列出正確的 refs）",
            "summary_number_not_in_source": "summary 裡的數字在本頁找不到",
            "ref_in_text": "fact 或 summary 的文字裡出現了元素編號（#/…），請改用「圖」「表」或標題稱呼",
            "uncovered": "這些元素沒有被任何 fact 引用，也沒有列入 dropped"}


def _retry_prompt(prompt, problems) -> str:
    lines = [f"- {_EXPLAIN[p['type']]}：{json.dumps({k: v for k, v in p.items() if k != 'type'}, ensure_ascii=False)}"
             for p in problems]
    return prompt + "\n\n# 你上一次的輸出有以下問題，請修正後完整重新輸出\n" + "\n".join(lines)


def _renumber(page_no, out, problems) -> dict:
    idmap, blocks, n = {}, [], 0
    for i, b in enumerate(out["blocks"], start=1):
        facts = []
        for f in b["facts"]:
            n += 1
            idmap[f["id"]] = f"p{page_no}-f{n}"
            facts.append({"id": idmap[f["id"]], "kind": f["kind"], "fact": f["fact"],
                          "data": f.get("data") or {}, "refs": f["refs"],
                          **({"auto_refs": f["auto_refs"]} if f.get("auto_refs") else {})})
        blocks.append({"id": f"p{page_no}-k{i}", "summary": b["summary"], "facts": facts})
    issues = [{"facts": [idmap[x] for x in it["facts"] if x in idmap], "note": it["note"]} for it in out["issues"]]
    warnings = [{**p, "fact": idmap.get(p["fact"], p["fact"])} if "fact" in p else p for p in problems]
    return {"blocks": blocks, "dropped": out["dropped"], "issues": issues, "warnings": warnings}


def _inputs(out_dir: Path, cfg: dict) -> dict:
    """讀 L0（套用校正）→ 每頁輸入與提示詞。densify 與 stale_pages 共用。"""
    def load(name):
        p = out_dir / name
        return json.loads(p.read_text()) if p.exists() else None

    doc = DoclingDocument.load_from_json(out_dir / "L0_document.json")
    l0_blocks, l0_pages = load("L0_blocks.json") or {"slides": []}, load("L0_pages.json") or {"slides": []}
    pages = page_inputs(doc, l0_blocks, load("L0_images.json"), load("L0_review.json"))
    titles = {s["page_no"]: s["title"] for s in l0_pages["slides"]}
    for p in pages:  # 頁標題元素：L0_pages 的標題文字對到的第一個元素
        p["title_ref"] = next((e["ref"] for e in p["elements"] if titles.get(p["page_no"]) and
                               e["text"].strip() == titles[p["page_no"]].strip()), None)
        p["prompt"] = render_prompt(cfg, p, pages, doc.name, titles)
    return {"pages": pages,
            "owner": {r: e["ref"] for p in pages for e in p["elements"] for r in e["covers"]},
            "texts": {e["ref"]: e["text"] for p in pages for e in p["elements"]}}


def _input_hash(model, prompt, cfg) -> str:
    return _hash(model, prompt, cfg.get("max_tokens"), CHECK_VERSION)


def stale_pages(out_dir: Path, cfg: dict, l1: dict) -> list[int]:
    """L1 產生後輸入已變（例如人工校正）的頁碼。前後頁內容也是輸入，所以改一頁可能讓下一頁也過期。"""
    done = {p["page_no"]: p.get("input_hash") for p in l1["pages"] if "error" not in p}
    return [p["page_no"] for p in _inputs(out_dir, cfg)["pages"]
            if done.get(p["page_no"]) != _input_hash(l1["model"], p["prompt"], cfg)]


def densify(out_dir: Path, cfg: dict, prev: dict | None = None, client=None, refresh=()) -> dict:
    """refresh：強制重跑的頁碼（int），或含 "all"。"""
    client = client or Client(os.environ["DENSIFY_MODEL"], cfg.get("max_tokens"), float(os.getenv("DENSIFY_TIMEOUT", 600)))
    inp = _inputs(out_dir, cfg)
    owner, texts = inp["owner"], inp["texts"]
    kinds = {k["name"] for k in cfg["kinds"]}
    old = {} if "all" in refresh else {p["page_no"]: p for p in (prev or {}).get("pages", [])
                                       if p["page_no"] not in refresh and "error" not in p}

    def one(page):
        prompt = page["prompt"]
        h = _input_hash(client.model, prompt, cfg)
        if old.get(page["page_no"], {}).get("input_hash") == h:
            return old[page["page_no"]]
        base = {"page_no": page["page_no"], "input_hash": h}
        if not page["elements"]:
            return {**base, "blocks": [], "dropped": [], "issues": [], "warnings": []}

        def ask(p):
            try:
                out = parse(client.chat(p), kinds)
            except ValueError as e:
                return None, [{"type": "bad_json", "detail": str(e)}]
            return out, check(page, out, owner, texts)

        try:
            out, problems = ask(prompt)
            if problems:
                out, problems = ask(_retry_prompt(prompt, problems))
            if out is None:
                raise ValueError(problems[0]["detail"])
            return {**base, **_renumber(page["page_no"], out, problems)}
        except Exception as e:  # 單頁失敗不中斷；不進快取，下次會再試
            return {**base, "error": f"{type(e).__name__}: {e}"}

    with ThreadPoolExecutor(int(os.getenv("DENSIFY_CONCURRENCY", 4))) as ex:
        result = list(ex.map(one, inp["pages"]))
    if errs := {p["page_no"]: p["error"] for p in result if "error" in p}:
        print(f"WARNING: {len(errs)} 頁 densify 失敗：{errs}", file=sys.stderr)
    return {"model": client.model, "pages": result}


def summary(l1: dict) -> dict:
    """給 manifest / 首頁用的統計。"""
    ok = [p for p in l1["pages"] if "error" not in p]
    return {"model": l1["model"], "pages": len(l1["pages"]), "errors": len(l1["pages"]) - len(ok),
            "facts": sum(len(b["facts"]) for p in ok for b in p["blocks"]),
            "warnings": sum(len(p["warnings"]) for p in ok)}


def _refs_md(f) -> str:
    return " ".join(r + ("*" if r in f.get("auto_refs", []) else "") for r in f["refs"])


def render_md(l1: dict, doc_name: str, titles: dict) -> str:
    parts = [f"# L1 事實 · {doc_name}", "出處後面的 * 表示由程式依數字比對自動補上（模型沒有列出）。"]
    for p in l1["pages"]:
        parts.append(f"## 第 {p['page_no']} 頁 · {titles.get(p['page_no']) or ''}".rstrip(" ·"))
        if "error" in p:
            parts.append(f"> 失敗：{p['error']}")
            continue
        for b in p["blocks"]:
            parts.append(f"### {b['id']} · {b['summary']}")
            parts.append("\n".join(f"- [{f['kind']}] {f['fact']}  `{_refs_md(f)}`" for f in b["facts"]))
        parts += [f"> ⚠ 矛盾／不明（{'、'.join(i['facts'])}）：{i['note']}" for i in p["issues"]]
        parts += [f"> 檢查未通過：{json.dumps(w, ensure_ascii=False)}" for w in p["warnings"]]
        if p["dropped"]:
            parts.append("捨棄：" + "；".join(f"`{d['ref']}` {d['reason']}" for d in p["dropped"]))
    return "\n\n".join(parts) + "\n"


def render_page(md: str, title: str) -> str:
    """L1_facts.md → 唯讀網頁（抽查用）。"""
    from html import escape

    from markdown_it import MarkdownIt

    body = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable("table").render(md)
    return f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} · L1 事實</title>
<style>
:root {{ --bg:#F6F5F1; --card:#FFFFFF; --ink:#1B2433; --muted:#667085; --line:#DEDBD2; --accent:#D9692B; --warn:#B45309; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#141922; --card:#1D2430; --ink:#E6EAF0; --muted:#98A2B3; --line:#2E3746;
         --accent:#F0904F; --warn:#F2B35A; }} }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.7 "PingFang TC","Noto Sans TC","Microsoft JhengHei",sans-serif; }}
main {{ max-width:960px; margin:0 auto; padding:16px 16px 64px; }}
nav {{ font-size:14px; margin:8px 0 16px; }} a {{ color:var(--accent); }}
h1 {{ font-size:22px; }} h2 {{ font-size:19px; margin-top:36px; padding-top:12px; border-top:1px solid var(--line); }}
h3 {{ font-size:16px; margin:18px 0 6px; }}
ul {{ background:var(--card); border:1px solid var(--line); border-radius:8px; padding:10px 14px 10px 32px; }}
code {{ font:12px "SF Mono",Menlo,Consolas,monospace; color:var(--muted); overflow-wrap:anywhere; }}
blockquote {{ margin:8px 0; padding:6px 12px; border-left:4px solid var(--warn); color:var(--warn); }}
p {{ overflow-wrap:anywhere; }}
</style></head><body><main>
<nav><a href="view.html">← 回校正頁</a></nav>
{body}
</main></body></html>"""


def run(out_dir: Path, cfg: dict, refresh=(), client=None) -> dict:
    """densify 並寫出 L1_facts.json / L1_facts.md。"""
    prev_p = out_dir / "L1_facts.json"
    l1 = densify(out_dir, cfg, json.loads(prev_p.read_text()) if prev_p.exists() else None, client, refresh)
    prev_p.write_text(json.dumps(l1, ensure_ascii=False, indent=2))
    pages = json.loads((out_dir / "L0_pages.json").read_text())["slides"]
    name = DoclingDocument.load_from_json(out_dir / "L0_document.json").name
    md = render_md(l1, name, {s["page_no"]: s["title"] for s in pages})
    (out_dir / "L1_facts.md").write_text(md)
    (out_dir / "l1.html").write_text(render_page(md, name))
    return l1


class _Fake:
    """自我檢查用：每個元素寫成一條 fact。bad=True 的第一次呼叫故意漏一個元素、編一個數字、引用不存在的 ref。"""
    model = "fake"

    def __init__(self, bad=True):
        self.bad, self.calls = bad, 0

    def chat(self, prompt):
        self.calls += 1
        body = prompt.split("# 規則")[0].split("的元素\n", 1)[1]
        els = re.findall(r"^\[(#/\S+) · [^\]]*\]\n(.*)$", body, re.M)
        first = self.bad and "上一次的輸出有以下問題" not in prompt
        facts = [{"id": f"f{i}", "kind": "statement", "fact": t[:40], "refs": [r]}
                 for i, (r, t) in enumerate(els[:-1] if first else els, start=1)]
        if first and facts:
            facts[0]["fact"] += " 99.9%"
            facts[0]["refs"].append("#/texts/9999")
        return "說明文字\n```json\n" + json.dumps({"blocks": [{"summary": "s", "facts": facts}], "dropped": [],
                "issues": [{"facts": ["f1", "f2"], "note": "n"}] if len(facts) > 1 else []}, ensure_ascii=False) + "\n```"


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from dotenv import load_dotenv

        load_dotenv()
        ap = argparse.ArgumentParser()
        ap.add_argument("out_dir", type=Path)
        ap.add_argument("--config", default="densify.yaml")
        ap.add_argument("--refresh", nargs="*", default=[])
        a = ap.parse_args()
        l1 = run(a.out_dir, load_config(a.config), [x if x == "all" else int(x) for x in a.refresh])
        n = sum(len(b["facts"]) for p in l1["pages"] for b in p.get("blocks", []))
        w = sum(len(p.get("warnings", [])) for p in l1["pages"])
        print(f"wrote {a.out_dir}/L1_facts.json  {len(l1['pages'])} 頁、{n} 條事實、{w} 個檢查警告")
        sys.exit()

    # 自我檢查：sample.pptx（不打 VLM / LLM）
    import shutil
    import tempfile

    from pipeline import process

    cfg = load_config()
    assert parse('x {"blocks": [{"summary": "s", "facts": [{"id": "f1", "fact": "a", "kind": "bogus", "refs": []}]}], '
                 '"dropped": [{"ref": "#/texts/1"}], "issues": []} y', {"statement"})["blocks"][0]["facts"][0]["kind"] == "statement"
    for bad in ("沒有 JSON", '{"blocks": "x", "dropped": [], "issues": []}'):
        try:
            parse(bad, {"statement"})
            raise AssertionError(bad)
        except ValueError:
            pass
    out = Path(tempfile.mkdtemp())
    process(Path("sample.pptx"), out)
    fake = _Fake()
    l1 = run(out, cfg, client=fake)
    p6 = next(p for p in l1["pages"] if p["page_no"] == 6)
    refs6 = {r for b in p6["blocks"] for f in b["facts"] for r in f["refs"]}
    assert {"#/texts/16", "#/groups/8", "#/tables/1"} <= refs6 and "#/texts/9999" not in refs6  # 重試後補齊、壞 ref 移除
    assert p6["blocks"][0]["id"] == "p6-k1" and p6["blocks"][0]["facts"][0]["id"] == "p6-f1"
    assert p6["issues"][0]["facts"] == ["p6-f1", "p6-f2"] and p6["warnings"] == []
    assert fake.calls == 2 * len(l1["pages"])  # 每頁第一次都有問題 → 各重試一次
    pages = page_inputs(DoclingDocument.load_from_json(out / "L0_document.json"),
                        json.loads((out / "L0_blocks.json").read_text()), None, None)
    prompt6 = render_prompt(cfg, pages[5], pages, "sample.pptx", {1: "N3 製程良率檢討"})
    assert "[#/texts/16 · paragraph]" in prompt6 and "· 講者備註]" in prompt6  # 元素標 ref 與類型；備註也送
    assert "光阻塗佈 → 曝光" in prompt6 and "p1 N3 製程良率檢討" in prompt6  # 流程與文件資訊
    assert "# 前一頁" in prompt6 and "微影製程流程" in prompt6.split("# 第 6 頁")[0]  # 前一頁（第 5 頁）內容也帶入
    # 數字檢查：照抄通過、編造的抓得到
    page = {"elements": [{"ref": "#/texts/1", "text": "良率 92.5%（+1.8%）"}]}
    ok = {"blocks": [{"summary": "", "facts": [{"id": "f1", "fact": "良率 92.5%，+1.8 pt", "refs": ["#/texts/1"]}]}],
          "dropped": [], "issues": []}
    assert check(page, ok, {"#/texts/1": "#/texts/1"}, {"#/texts/1": "良率 92.5%（+1.8%）"}) == []
    ok["blocks"][0]["facts"][0]["fact"] = "良率 93%"
    assert check(page, ok, {"#/texts/1": "#/texts/1"}, {"#/texts/1": "良率 92.5%"})[0]["numbers"] == ["93"]
    assert _nums("1 000 million、10,000、3.5") == ["1000", "10000", "3.5"] and _nums("Q1 2026 年") == ["1", "2026"]
    assert _nums("Q1 120、Q2 150") == ["1", "120", "2", "150"] and _nums("約1,234.5 與 $50,000,000") == ["1234.5", "50000000"]
    # 頁標題為隱含出處；前一頁的數字仍是警告；summary 數字要在本頁
    owner = {r: r for r in ("#/texts/1", "#/groups/8", "#/texts/50")}
    texts = {"#/texts/1": "N3 季度總覽", "#/groups/8": "良率 92.5%", "#/texts/50": "異常通報 #2026-118"}
    page = {"title_ref": "#/texts/1", "elements": [{"ref": r, "text": texts[r]} for r in ("#/texts/1", "#/groups/8")]}
    def out_(fact, summary="s"):
        return {"blocks": [{"summary": summary, "facts": [{"id": "f1", "fact": fact, "refs": ["#/groups/8"]}]}],
                "dropped": [], "issues": []}
    o = out_("N3 本季良率 92.5%")
    assert check(page, o, owner, texts) == [] and o["blocks"][0]["facts"][0]["refs"] == ["#/groups/8", "#/texts/1"]
    assert o["blocks"][0]["facts"][0]["auto_refs"] == ["#/texts/1"]
    o = out_("N3 2026 年良率 92.5%")
    assert check(page, o, owner, texts) == [{"type": "number_not_in_source", "fact": "f1", "numbers": ["2026"]}]
    assert check(page, out_("N3 良率 92.5%", summary="良率 99%"), owner, texts)[0]["type"] == "summary_number_not_in_source"

    # 引用了圖表標題而非圖表 → 自動補圖表；只有一位數 → 不補；內部編號 → ref_in_text 且不當成數字；量詞換算
    texts = {"#/texts/1": "Start-Up Cost", "#/texts/2": "## Start-Up Cost of Wafer Fabs",
             "#/pictures/37": "| 1975 | $50,000,000 |\n成本約從 $50 million 增加", "#/pictures/2": "圖 2：電晶體",
             "#/pictures/25": "2001 年每 10 美元可買 2000 萬個電晶體", "#/texts/3": "共 2 種，見圖 5"}
    owner = {r: r for r in texts}
    page = {"title_ref": "#/texts/1", "elements": [{"ref": r, "text": t} for r, t in texts.items()]}
    def out2(fact, refs):
        return {"blocks": [{"summary": "s", "facts": [{"id": "f1", "fact": fact, "refs": refs}]}],
                "dropped": [{"ref": r, "reason": ""} for r in texts], "issues": []}
    o = out2("1975 年建廠成本 $50,000,000", ["#/texts/2"])
    assert check(page, o, owner, texts) == [] and o["blocks"][0]["facts"][0]["auto_refs"] == ["#/pictures/37"]
    assert check(page, out2("第 2 種裝置", ["#/texts/2"]), owner, texts)[0] == \
        {"type": "number_not_in_source", "fact": "f1", "numbers": ["2"]}  # 2 在兩個元素裡 → 不補
    page["page_no"] = 5
    assert check(page, out2("第 5 頁的圖", ["#/texts/2"]), owner, texts)[0]["numbers"] == ["5"]  # 頁碼不補
    page["page_no"] = 9
    o = out2("圖 5 的裝置", ["#/texts/2"])  # 一位數但只在 #/texts/3 → 補
    assert check(page, o, owner, texts) == [] and o["blocks"][0]["facts"][0]["auto_refs"] == ["#/texts/3"]
    assert check(page, out2("圖 #/pictures/2 顯示電晶體", ["#/pictures/2"]), owner, texts) == [{"type": "ref_in_text", "fact": "f1"}]
    assert check(page, out2("2001 年每 10 美元可買 20000000 個電晶體", ["#/pictures/25"]), owner, texts) == []
    assert check(page, out2("1975 年約 50000000 美元", ["#/pictures/37"]), owner, texts) == []  # 「$50 million」也通過
    assert _key(0.3 * 1e8) == 30000000.0

    # 快取：內容沒變不重打；指定頁重跑
    calls = fake.calls
    run(out, cfg, client=fake)
    assert fake.calls == calls
    run(out, cfg, refresh=[6], client=_Fake(bad=False))
    assert "### p6-k1" in (out / "L1_facts.md").read_text() and "自動補上" in (out / "L1_facts.md").read_text()
    assert "<h3>p6-k1" in (out / "l1.html").read_text() and 'href="view.html"' in (out / "l1.html").read_text()
    from view import rebuild
    rebuild(out)
    assert 'href="l1.html"' in (out / "view.html").read_text()  # 有 L1 時校正頁有連結
    shutil.rmtree(out)
    print("ok")
