"""VLM 圖片描述：先分類，再用該類型的提示詞描述。設定見 image_prompts.yaml，連線見 .env。

輸入 L0 文件樹（圖片）+ 區塊（表格位置）+ 頁索引（頁標題）當上下文，輸出 L0_images.json：
    {"model": ..., "pictures": {"#/pictures/0": {"type": "wafer_map", "output": ..., ...}}}

快取：傳入上一次的 L0_images.json，圖片和提示詞（含帶入的上下文）都沒變的就沿用，不重打 API。
"""
import base64
import hashlib
import io
import json
import re
import os
import string
import sys
from concurrent.futures import ThreadPoolExecutor

import httpx
import yaml
from docling_core.types.doc import ContentLayer, DoclingDocument, RefItem

CONTEXT_VARS = {"context", "slide_title", "nearby_text", "row_header", "col_header"}
_LABELS = {"slide_title": "投影片標題", "nearby_text": "附近文字", "row_header": "所在表格列", "col_header": "所在表格欄"}


def _vars(template):
    return {f for _, f, _, _ in string.Formatter().parse(template) if f is not None}


def load_config(path="image_prompts.yaml") -> dict:
    cfg = yaml.safe_load(open(path, encoding="utf-8"))
    names = [t["name"] for t in cfg["types"]]
    errors = []
    if "other" not in names:
        errors.append("types 裡一定要有 other")
    if len(set(names)) != len(names):
        errors.append(f"類型名稱重複：{names}")
    checks = [("classifier", cfg["classifier"]["prompt"], CONTEXT_VARS | {"types"})]
    for t in cfg["types"]:
        if not t.get("description"):
            errors.append(f"{t['name']}：缺 description")
        if t.get("skip"):
            continue
        if not t.get("prompt"):
            errors.append(f"{t['name']}：缺 prompt（不描述的類型請設 skip: true）")
        else:
            checks.append((t["name"], t["prompt"], CONTEXT_VARS))
    for name, tpl, allowed in checks:
        try:
            bad = _vars(tpl) - allowed
        except ValueError as e:  # 例如單獨的 { 沒有成對
            errors.append(f"{name}：提示詞格式錯誤（{e}）；字面上的大括號要寫成 {{{{ }}}}")
            continue
        if bad:
            errors.append(f"{name}：不認得的變數 {sorted(bad)}，可用 {sorted(allowed)}")
    if errors:
        raise ValueError(f"{path} 設定有誤：\n  " + "\n  ".join(errors))
    cfg["by_name"] = {t["name"]: t for t in cfg["types"]}
    return cfg


def _center(b):
    return (b.l + b.r) / 2, (b.t + b.b) / 2


def contexts(doc: DoclingDocument, l0_blocks: dict, l0_pages: dict, n_nearby=3) -> dict:
    """picture ref -> 上下文變數。"""
    titles = {s["page_no"]: s["title"] or "" for s in l0_pages["slides"]}
    texts = [t for t in doc.texts if t.prov and t.content_layer == ContentLayer.BODY and t.text.strip()]
    headers = {}
    for s in l0_blocks["slides"]:
        for b in s["blocks"]:
            if b["type"] == "table":
                grid = RefItem(cref=b["table"]).resolve(doc).data.grid
                for ci in b["cell_images"]:
                    headers[ci["picture"]] = (grid[ci["row"]][0].text, grid[0][ci["col"]].text)
    out = {}
    for pic in doc.pictures:
        if not pic.prov:
            continue
        page, (px, py) = pic.prov[0].page_no, _center(pic.prov[0].bbox)
        title = titles.get(page, "")
        near = sorted((t for t in texts if t.prov[0].page_no == page and t.text != title),
                      key=lambda t: (_center(t.prov[0].bbox)[0] - px) ** 2 + (_center(t.prov[0].bbox)[1] - py) ** 2)
        row, col = headers.get(pic.self_ref, ("", ""))
        ctx = {"slide_title": title, "nearby_text": "；".join(t.text for t in near[:n_nearby]),
               "row_header": row, "col_header": col}
        lines = [f"{_LABELS[k]}：{v}" for k, v in ctx.items() if v]
        # 不標明的話，VLM 會把投影片標題當成圖片標題寫進描述
        ctx["context"] = "\n".join(["（背景資訊：圖片在投影片上的位置。這不是圖片內容，請勿寫進回答）", *lines]) if lines else ""
        out[pic.self_ref] = ctx
    return out


def _hash(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


class Client:
    """LiteLLM（OpenAI 相容）。model 不給時用 .env 的 VLM_MODEL；densify.py 用 DENSIFY_MODEL。"""
    def __init__(self, model=None, max_tokens=None, timeout=None):
        base = os.environ["LITELLM_BASE_URL"].rstrip("/").removesuffix("/v1")
        key = os.getenv("LITELLM_API_KEY")
        self.url = base + "/v1/chat/completions"
        self.headers = {"Authorization": f"Bearer {key}"} if key else {}
        self.model = model or os.environ["VLM_MODEL"]
        self.max_tokens = max_tokens or int(os.getenv("VLM_MAX_TOKENS", 1024))
        self.timeout = timeout or float(os.getenv("VLM_TIMEOUT", 120))
        self.temperature = float(os.getenv("VLM_TEMPERATURE", 0))

    def chat(self, prompt, image_b64=None, schema=None, max_tokens=None):
        content = [{"type": "text", "text": prompt}]
        if image_b64:
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}})
        body = {"model": self.model, "max_tokens": max_tokens or self.max_tokens,
                "temperature": self.temperature, "messages": [{"role": "user", "content": content}]}
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "output", "schema": schema}}
        r = httpx.post(self.url, json=body, headers=self.headers, timeout=self.timeout)
        r.raise_for_status()
        choice = r.json()["choices"][0]
        if choice.get("finish_reason") == "length":
            raise RuntimeError(f"輸出被 max_tokens（{body['max_tokens']}）截斷，請調高")
        text = choice["message"]["content"]
        if schema:
            return json.loads(text)
        return _unfence(text)


def describe_pictures(doc, l0_blocks, l0_pages, cfg, prev=None, client=None, refresh=()) -> dict:
    """refresh：強制重跑的 picture ref（例如 {"#/pictures/2"}），不用快取。"""
    client = client or Client()
    prev = {r: e for r, e in (prev or {}).get("pictures", {}).items() if r not in refresh}
    ctxs = contexts(doc, l0_blocks, l0_pages)
    in_table = {ci["picture"] for s in l0_blocks["slides"] for b in s["blocks"] if b["type"] == "table"
                for ci in b["cell_images"]}
    min_area = float(os.getenv("VLM_MIN_AREA", 0.005))
    type_list = "\n".join(f"- {t['name']}：{t['description']}" for t in cfg["types"])
    schema = {"type": "object", "properties": {"type": {"type": "string", "enum": list(cfg["by_name"])}},
              "required": ["type"]}

    def one(pic):
        ref, ctx = pic.self_ref, ctxs.get(pic.self_ref, {})
        img = pic.get_image(doc)
        if img is None:  # 例如原生圖表：已有精確資料表，沒有圖檔
            return ref, {"skipped": "no_image"}
        page = doc.pages[pic.prov[0].page_no].size
        if ref not in in_table and pic.prov[0].bbox.area() / (page.width * page.height) < min_area:
            return ref, {"skipped": "too_small"}
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()
        image_sha = hashlib.sha256(buf.getvalue()).hexdigest()[:16]
        old = prev.get(ref, {})
        if old.get("image_sha") != image_sha:
            old = {}
        entry = {"image_sha": image_sha, "context": ctx}
        try:
            cls_prompt = cfg["classifier"]["prompt"].format(types=type_list, **ctx)
            entry["classifier_hash"] = _hash(client.model, cls_prompt, list(cfg["by_name"]))
            if old.get("classifier_hash") == entry["classifier_hash"] and old.get("type"):
                entry["type"] = old["type"]
            else:
                entry["type"] = client.chat(cls_prompt, b64, schema=schema, max_tokens=50)["type"]
                old = {}  # 類型重判了，描述也不能沿用
            t = cfg["by_name"][entry["type"]]
            if t.get("skip"):
                return ref, entry | {"skipped": "type_skip"}
            prompt = t["prompt"].format(**ctx)
            entry["prompt_hash"] = _hash(client.model, prompt, t.get("schema"), t.get("max_tokens"))
            if old.get("prompt_hash") == entry["prompt_hash"] and "output" in old:
                entry["output"] = old["output"]
            else:
                # ponytail: 用關鍵字判斷「看不到圖片」，換模型時要更新 retry_if_contains
                for _ in range(cfg.get("retries", 2) + 1):
                    out = client.chat(prompt, b64, schema=t.get("schema"), max_tokens=t.get("max_tokens"))
                    bad = isinstance(out, str) and any(p in out for p in cfg.get("retry_if_contains", []))
                    if not bad:
                        break
                if bad:
                    raise RuntimeError(f"VLM 回答看不到圖片（重試 {cfg.get('retries', 2)} 次）：{out[:40]}")
                entry["output"] = out
        except Exception as e:  # 單張失敗不中斷整份；錯誤寫進結果，下次重跑會再試
            entry["error"] = f"{type(e).__name__}: {e}"
        return ref, entry

    with ThreadPoolExecutor(int(os.getenv("VLM_CONCURRENCY", 4))) as pool:
        results = dict(pool.map(one, doc.pictures))
    errors = {r: e["error"] for r, e in results.items() if "error" in e}
    if errors:
        print(f"WARNING: {len(errors)} 張圖片 VLM 失敗：{errors}", file=sys.stderr)
    return {"model": client.model, "pictures": results}


def _unfence(text: str) -> str:
    """模型偶爾把整段答案包在 ```markdown … ``` 裡，網頁會顯示成程式碼而不是表格。"""
    m = re.fullmatch(r"```[\w-]*\n(.*?)\n?```", text.strip(), re.S)
    return (m[1] if m else text).strip()


def output_text(entry) -> str:
    """給 Markdown 用的單一字串；JSON 輸出轉成精簡文字。"""
    out = entry.get("output")
    if out is None:
        return ""
    if isinstance(out, dict) and "edges" in out:
        return "流程：" + "；".join(
            f"{e['from']} {'→' if e.get('directed') else '—'} {e['to']}" + (f"（{e['label']}）" if e.get("label") else "")
            for e in out["edges"])
    return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)


if __name__ == "__main__":  # 自我檢查：設定檔驗證、快取（用假 client，不打 API）
    assert _unfence("```markdown\n| a |\n| - |\n```") == "| a |\n| - |"
    assert _unfence("前言\n```py\nx\n```") == "前言\n```py\nx\n```"  # 只拆整段包住的
    import tempfile

    cfg = load_config()
    bad = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8")
    yaml.safe_dump({"classifier": {"prompt": "{types} {oops}"},
                    "types": [{"name": "x", "description": "d", "prompt": "{slide_title}"}]}, bad)
    bad.close()
    try:
        load_config(bad.name)
        raise AssertionError("應該要報錯")
    except ValueError as e:
        assert "oops" in str(e) and "other" in str(e), e

    from docling.document_converter import DocumentConverter

    from blocks import deck_manifest, extract_blocks, materialize_cell_backgrounds
    from docling.datamodel.base_models import DocumentStream

    class Fake:
        model, calls = "fake", 0

        def chat(self, prompt, b64, schema=None, max_tokens=None):
            self.calls += 1
            if schema and "enum" in json.dumps(schema):
                return {"type": "photo"}
            return f"desc:{prompt[-10:]}"

    buf = materialize_cell_backgrounds("sample.pptx")
    d = DocumentConverter().convert(DocumentStream(name="sample.pptx", stream=buf)).document
    buf.seek(0)
    l0_blocks = extract_blocks(d, buf)
    l0_pages = deck_manifest(d, l0_blocks)
    ctx = contexts(d, l0_blocks, l0_pages)
    e1 = next(r for s in l0_blocks["slides"] for b in s["blocks"] if b["type"] == "table" for r in
              [ci["picture"] for ci in b["cell_images"] if ci["row"] == 1])
    assert ctx[e1]["row_header"] == "蝕刻機 E1" and ctx[e1]["col_header"] == "照片", ctx[e1]
    f = Fake()
    r1 = describe_pictures(d, l0_blocks, l0_pages, cfg, client=f)
    n = f.calls
    assert n > 0 and all("error" not in e for e in r1["pictures"].values()), r1
    r2 = describe_pictures(d, l0_blocks, l0_pages, cfg, prev=r1, client=f)
    assert f.calls == n and r2["pictures"] == r1["pictures"], "沒變的不該重打 API"
    cfg["by_name"]["photo"] = cfg["by_name"]["photo"] | {"prompt": "新的 {context}"}
    describe_pictures(d, l0_blocks, l0_pages, cfg, prev=r1, client=f)
    n_photo = sum(1 for e in r1["pictures"].values() if e.get("type") == "photo")
    assert f.calls == n + n_photo, "改 photo 提示詞只該重描述 photo，不重新分類"

    class Blind(Fake):  # 一直說看不到圖片：要重試、最後記錯誤、不進快取
        def chat(self, prompt, b64, schema=None, max_tokens=None):
            self.calls += 1
            return {"type": "photo"} if schema and "enum" in json.dumps(schema) else "我無法看到圖片"

    b = Blind()
    r3 = describe_pictures(d, l0_blocks, l0_pages, cfg, client=b)
    failed = [e for e in r3["pictures"].values() if "error" in e]
    assert failed and all("output" not in e for e in failed)
    assert b.calls == len(failed) * (1 + cfg["retries"] + 1)  # 分類 1 次 + 描述 (1 + retries) 次
    print("ok")
