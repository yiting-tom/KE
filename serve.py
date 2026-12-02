"""開發用服務：上傳 pptx/pdf → 背景處理 → 校正頁面 → 定稿。只用標準函式庫，沒有登入。

    uv run python serve.py [--port 8000] [--host 127.0.0.1]
    開 http://<host>:<port>/

資料在 $KE_DATA（預設 ./data）底下，每份文件一個資料夾（id = 檔案內容雜湊前 12 碼，同檔重傳不重跑）：
    data/<id>/source.pptx|pdf   原檔
    data/<id>/status.json       queued → parsing → vlm → rendering → ready / error
    data/<id>/L0…L0_images.json、view.html/md、slides/、images/   見 pipeline.py
    data/<id>/L0_review.json       校正草稿；review_log.jsonl 每次儲存一行
    data/<id>/L1_facts.json、l1.html   L1（設了 DENSIFY_MODEL 時，L0 處理完與每次儲存校正後在背景更新）
    data/<id>/releases/v<n>/    定稿（下游只讀這裡）
PDF 版面與表格模型只在設了 DOCLING_ARTIFACTS 的機器（81.x）上跑。
"""
import argparse
import hashlib
import json
import os
import queue
import re
import threading
import traceback
from datetime import datetime
from functools import partial
from html import escape
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dotenv import load_dotenv

from pipeline import KINDS, process, publish
from view import rebuild
from vlm import load_config

load_dotenv()
DATA = Path(os.getenv("KE_DATA", "data")).resolve()
MAX_UPLOAD = 200 * 1024 * 1024
MAX_JSON = 5 * 1024 * 1024
jobs: "queue.Queue[tuple[str, str]]" = queue.Queue()  # ("process" | "densify", doc_id)
lock = threading.Lock()  # 儲存 / 定稿 / 背景處理同一份文件時不互相踩到
pending: set[str] = set()  # 已排入但還沒開始的 densify，避免連續儲存重複排隊


def now():
    return datetime.now().isoformat(timespec="seconds")


def read_json(p: Path, default=None):
    return json.loads(p.read_text()) if p.exists() else default


def write_json(p: Path, data):
    tmp = p.with_suffix(p.suffix + ".tmp")  # 先寫暫存再換名，中斷也不會弄壞舊檔
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    os.replace(tmp, p)


def set_status(d: Path, **kw):
    st = read_json(d / "status.json", {}) | kw | {"updated_at": now()}
    write_json(d / "status.json", st)


def config():
    return load_config() if os.getenv("LITELLM_BASE_URL") else None


def types():
    return [t["name"] for t in (config() or {}).get("types", [])]


def queue_densify(doc_id: str):
    """L1 只在設了 DENSIFY_MODEL 時跑。文件狀態維持 ready（校正頁照常可用），進度記在 status.json 的 l1。"""
    if os.getenv("DENSIFY_MODEL") and doc_id not in pending:
        pending.add(doc_id)
        set_status(DATA / doc_id, l1={"state": "queued"})
        jobs.put(("densify", doc_id))


def run_densify(doc_id: str):
    import densify

    d = DATA / doc_id
    pending.discard(doc_id)  # 執行期間又有人儲存 → 會再排一次，用最新的校正重跑
    set_status(d, l1={"state": "running"})
    try:
        l1 = densify.run(d, densify.load_config())  # 只有內容有變的頁會打 API
        with lock:
            rebuild(d, types())  # 校正頁加上 L1 連結
        set_status(d, l1={"state": "done", **densify.summary(l1)})
    except Exception as e:  # L1 失敗不影響 L0 的校正
        traceback.print_exc()
        set_status(d, l1={"state": "error", "message": f"{type(e).__name__}: {e}"})


def worker():
    # ponytail: 單一背景執行緒依序處理（densify 也排在同一條佇列）；量大時改成多 worker 或接 Dagster
    while True:
        kind, doc_id = jobs.get()
        d = DATA / doc_id
        try:
            if kind == "densify":
                run_densify(doc_id)
                continue
            src = next(d.glob("source.*"))
            process(src, d, config(), on_stage=lambda s: set_status(d, state=s))
            set_status(d, state="ready", message="")
            queue_densify(doc_id)
        except Exception as e:
            traceback.print_exc()
            set_status(d, state="error", message=f"{type(e).__name__}: {e}")
        finally:
            jobs.task_done()


def doc_dir(doc_id: str) -> Path | None:
    d = (DATA / doc_id).resolve()
    return d if re.fullmatch(r"[0-9a-f]{12}", doc_id) and d.parent == DATA and d.is_dir() else None


def l1_cell(st: dict) -> str:
    l1 = st.get("l1") or {}
    if l1.get("state") == "done":
        warn = f"、{l1['warnings']} 警告" if l1.get("warnings") else ""
        err = f"、{l1['errors']} 頁失敗" if l1.get("errors") else ""
        return f'<a href="{st["id"]}/l1.html">{l1["facts"]} 條事實</a><small>{warn}{err}</small>'
    if l1.get("state") == "error":
        return f'<span class="st error">失敗</span><br><small>{escape(l1.get("message", ""))}</small>'
    return {"queued": "排隊中", "running": "處理中"}.get(l1.get("state"), "—")


def index_html() -> str:
    rows, busy = [], False
    for st in sorted((read_json(p, {}) for p in DATA.glob("*/status.json")),
                     key=lambda s: s.get("created_at", ""), reverse=True):
        d = DATA / st["id"]
        rel = sorted(int(p.name[1:]) for p in (d / "releases").glob("v*") if p.name[1:].isdigit())
        review = read_json(d / "L0_review.json", {}).get("items", {})
        link = (f'<a href="{st["id"]}/view.html">{escape(st["name"])}</a>' if st["state"] == "ready"
                else escape(st["name"]))
        rows.append(f'<tr><td>{link}</td><td class="st {st["state"]}">{st["state"]}'
                    f'{f"<br><small>{escape(st.get("message", ""))}</small>" if st.get("message") else ""}</td>'
                    f'<td>{sum(bool(r.get("verified")) for r in review.values())}</td><td>{l1_cell(st)}</td>'
                    f'<td>{f"v{rel[-1]}" if rel else "—"}</td><td>{escape(st["created_at"].replace("T", " "))}</td></tr>')
        busy = busy or st["state"] not in ("ready", "error") or st.get("l1", {}).get("state") in ("queued", "running")
    return f"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>文件校正</title>
{'<meta http-equiv="refresh" content="3">' if busy else ''}
<style>
:root {{ --bg:#F6F5F1; --card:#fff; --ink:#1B2433; --muted:#667085; --line:#DEDBD2; --accent:#D9692B; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#141922; --card:#1D2430; --ink:#E6EAF0; --muted:#98A2B3; --line:#2E3746; --accent:#F0904F; }} }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.6 "PingFang TC","Noto Sans TC","Microsoft JhengHei",sans-serif; }}
main {{ max-width:960px; margin:0 auto; padding:24px 16px; }}
h1 {{ font-size:22px; margin:0 0 16px; }}
.upload {{ background:var(--card); border:2px dashed var(--line); border-radius:10px; padding:20px; margin-bottom:20px; }}
.upload.over {{ border-color:var(--accent); }}
table {{ width:100%; border-collapse:collapse; background:var(--card); border-radius:8px; overflow:hidden; }}
th, td {{ padding:8px 12px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }}
th {{ font-size:13px; color:var(--muted); font-weight:600; }}
a {{ color:var(--accent); }}
.st.error {{ color:#C2410C; }} .st.ready {{ color:#2E7D4F; }}
#msg {{ color:var(--muted); font-size:14px; margin-left:8px; }}
</style></head><body><main>
<h1>文件校正</h1>
<div class=upload id=drop>
  <input type=file id=file accept="{','.join(KINDS)}" multiple>
  <span id=msg>選擇或拖曳 pptx / pdf 上傳，處理完成後點檔名進入校正</span>
</div>
<table><tr><th>文件</th><th>狀態</th><th>已確認</th><th>L1</th><th>最新定稿</th><th>上傳時間</th></tr>
{"".join(rows) or '<tr><td colspan=6>還沒有文件</td></tr>'}</table>
</main>
<script>
const msg = t => document.getElementById('msg').textContent = t;
async function upload(files) {{
  for (const f of files) {{
    msg(`上傳 ${{f.name}}…`);
    const r = await fetch('/api/upload?name=' + encodeURIComponent(f.name), {{ method: 'POST', body: f }});
    if (!r.ok) return msg(`上傳失敗：${{await r.text()}}`);
  }}
  location.reload();
}}
document.getElementById('file').onchange = e => upload(e.target.files);
const drop = document.getElementById('drop');
drop.ondragover = e => {{ e.preventDefault(); drop.classList.add('over'); }};
drop.ondragleave = () => drop.classList.remove('over');
drop.ondrop = e => {{ e.preventDefault(); drop.classList.remove('over'); upload(e.dataTransfer.files); }};
</script></body></html>"""


class Handler(SimpleHTTPRequestHandler):
    def reply(self, code: int, body: str | dict = "", ctype="text/plain; charset=utf-8"):
        if isinstance(body, dict):
            body, ctype = json.dumps(body, ensure_ascii=False), "application/json"
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self, limit: int) -> bytes | None:
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= limit:
            self.reply(413 if n else 400, "檔案太大" if n else "沒有內容")
            return None
        return self.rfile.read(n)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self.reply(200, index_html(), "text/html; charset=utf-8")
        return super().do_GET()

    def do_POST(self):
        path, _, qs = self.path.partition("?")
        if path == "/api/upload":
            return self.upload(qs)
        m = re.fullmatch(r"/api/(review|publish)/([^/]+)", path)
        d = doc_dir(m[2]) if m else None
        if not d or not (d / "L0_document.json").is_file():
            return self.reply(404, "找不到這份文件，或還沒處理完")
        return self.save_review(d) if m[1] == "review" else self.publish(d)

    def upload(self, qs: str):
        from urllib.parse import parse_qs
        name = Path(parse_qs(qs).get("name", [""])[0]).name
        if Path(name).suffix.lower() not in KINDS:
            return self.reply(400, f"只支援 {'、'.join(KINDS)}")
        data = self.body(MAX_UPLOAD)
        if data is None:
            return
        doc_id = hashlib.sha256(data).hexdigest()[:12]
        d = DATA / doc_id
        with lock:
            if (d / "status.json").exists() and read_json(d / "status.json")["state"] != "error":
                return self.reply(200, {"id": doc_id, "duplicate": True})  # 同一個檔案已在處理或處理好了
            d.mkdir(parents=True, exist_ok=True)
            (d / f"source{Path(name).suffix.lower()}").write_bytes(data)
            write_json(d / "status.json", {"id": doc_id, "name": name, "state": "queued", "created_at": now()})
        jobs.put(("process", doc_id))
        self.reply(200, {"id": doc_id})

    def save_review(self, d: Path):
        raw = self.body(MAX_JSON)
        if raw is None:
            return
        try:
            req = json.loads(raw)
            if not isinstance(req.get("items"), dict):
                raise ValueError("items 必須是物件")
        except ValueError as e:
            return self.reply(400, str(e))
        with lock:
            current = read_json(d / "L0_review.json", {}).get("updated_at", "")
            if req.get("base", "") != current:  # 頁面載入後別人已經存過
                return self.reply(409, "conflict")
            review = {"updated_at": now(), "items": req["items"]}
            write_json(d / "L0_review.json", review)
            with open(d / "review_log.jsonl", "a") as f:
                f.write(json.dumps(review, ensure_ascii=False) + "\n")
            try:
                rebuild(d, types())
            except Exception as e:  # L0_review.json 已存好；只是頁面重新產生失敗
                return self.reply(500, f"已儲存，但重新產生頁面失敗：{e}")
        queue_densify(d.name)  # 校正改了 L0 → L1 跟著更新（只重跑變動的頁）
        self.reply(204)

    def publish(self, d: Path):
        with lock:
            try:
                manifest = publish(d, next(d.glob("source.*"), None))
                rebuild(d, types())  # 頁首顯示最新定稿
            except Exception as e:
                traceback.print_exc()
                return self.reply(500, f"{type(e).__name__}: {e}")
        self.reply(200, manifest)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")  # 儲存或定稿後重新整理要看到新頁面
        super().end_headers()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1", help="開給內網其他人用時設 0.0.0.0")
    args = ap.parse_args()
    DATA.mkdir(parents=True, exist_ok=True)
    for st in (read_json(p, {}) for p in DATA.glob("*/status.json")):  # 上次沒處理完的重新排隊
        if st.get("state") not in ("ready", "error"):
            jobs.put(("process", st["id"]))
        elif st.get("state") == "ready" and st.get("l1", {}).get("state") in ("queued", "running"):
            pending.discard(st["id"])
            queue_densify(st["id"])
    threading.Thread(target=worker, daemon=True).start()
    print(f"http://{args.host}:{args.port}/   data: {DATA}")
    ThreadingHTTPServer((args.host, args.port), partial(Handler, directory=str(DATA))).serve_forever()
