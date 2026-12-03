"""L3 Synthesize：以 L2 主題為單位，把歸到同一主題的 L1 事實綜整成洞見（insight），經程式驗證與人工審核（必審）。

語料庫根目錄 root（服務為 $KE_DATA）。輸入：L2_topics.json、L2_assign.json、各文件定稿 releases/v<n>/L1_facts.json。輸出：
    L3_insights.json  {model, topics: {tid: {name, input_hash, insights: [{id, kind, statement, support, note?}],
                       unused: [{fact, reason}], warnings}}, retired_topics: {...}}
    L3_review.json    {updated_at, items: {insight_id: {status: approved|rejected|edited, statement?, at}}, orphaned}
    l3.html           審核頁
事實的全域 id：<doc>:<fact_id>（例如 paper:p6-f3）。洞見 id：<topic>-<kind＋statement＋support 的雜湊>，內容不變 id 就不變，審核結果才保得住。
驗證（程式）：support 存在且屬本主題、statement 的數字在 support 事實中、rule ≥2 支持、conflict ≥2 支持且出處不同、
summary 最多一條、文字無內部編號、每條事實被引用或列入 unused。未通過重試一次，仍不合法記 warnings（洞見保留給人審）。
下游只用 approved_insights(root)。

    uv run python synthesize.py <root> [--refresh] [--approve ID ...] [--reject ID ...]
    uv run python synthesize.py        自我檢查（假模型，不打 API）
"""
import argparse
import hashlib
import json
import os
import re
import string
import sys
from concurrent.futures import ThreadPoolExecutor
from html import escape
from pathlib import Path

import yaml

from cluster import _json, _read, _write, active, now
from densify import _tokens, _values
from vlm import Client, _hash

CHECK_VERSION = 2
KINDS = ("summary", "rule", "trend", "conflict")
VARS = {"synthesize": {"topic", "kinds", "facts"}, "merge": {"topic", "kinds", "facts", "partial"}}
FORMAT = ('{"insights": [{"kind": "rule", "statement": "…", "support": ["paper:p6-f3", "sample:p2-f1"]},\n'
          '  {"kind": "conflict", "statement": "…", "note": "A 文件寫…；B 文件寫…", "support": ["…", "…"]}],\n'
          ' "unused": [{"fact": "paper:p1-f2", "reason": "…"}]}')
GID = re.compile(r"[\w.-]+:p\d+-f\d+")
INTERNAL = re.compile(r"#/[a-z_]+/\d+|[\w.-]+:p\d+-f\d+")


def load_config(path="synthesize.yaml") -> dict:
    cfg = yaml.safe_load(Path(path).read_text())
    if bad := {k["name"] for k in cfg["kinds"]} ^ set(KINDS):
        raise ValueError(f"{path}：kinds 必須剛好是 {list(KINDS)}（差異：{sorted(bad)}）")
    for key, allowed in VARS.items():
        try:
            used = {f for _, f, _, _ in string.Formatter().parse(cfg[key]) if f is not None}
        except ValueError as e:
            raise ValueError(f"{path}：{key} 的大括號有誤（字面上的大括號要寫兩個）：{e}") from None
        if bad := used - allowed:
            raise ValueError(f"{path}：{key} 用了不存在的變數 {sorted(bad)}，可用：{sorted(allowed)}")
    return cfg


def prompt(cfg, key, **kw) -> str:
    kinds = "\n".join(f"- {k['name']}：{k['description']}" for k in cfg["kinds"])
    return cfg[key].format(kinds=kinds, **kw) + f"\n\n# 輸出格式\n只輸出一個 JSON 物件，不要有其他文字：\n{FORMAT}"


# ---------- 輸入 ----------

def topic_inputs(root: Path) -> tuple[dict, dict]:
    """→ (主題清單, {tid: [事實]})。事實：{gid, doc, name, release, page_no, block, summary, secondary, fact, refs}。
    事實內容取自定稿的 L1（不是 L2_assign 裡的副本）。"""
    t = _read(root / "L2_topics.json") or {"topics": []}
    l2 = _read(root / "L2_assign.json") or {"docs": {}}
    out = {tid: [] for tid in active(t)}
    for doc, x in l2["docs"].items():
        l1 = _read(root / doc / "releases" / x["release"] / "L1_facts.json") or {"pages": []}
        full = {f["id"]: f for p in l1["pages"] for b in p.get("blocks", []) for f in b["facts"]}
        for p in x["pages"]:
            for b in p.get("blocks", []):
                for tp in b["topics"]:
                    if tp["id"] not in out:
                        continue
                    for f in b["facts"]:
                        g = full.get(f["id"], f)
                        out[tp["id"]].append({"gid": f"{doc}:{f['id']}", "doc": doc, "name": x["name"], "release": x["release"],
                                              "page_no": p["page_no"], "block": b["block"], "summary": b["summary"],
                                              "secondary": tp["role"] == "secondary", "fact": g["fact"], "refs": g.get("refs", [])})
    return t, out


def _topic_text(x) -> str:
    return f"{x['name']}：{x['description']}"


def _facts_text(facts) -> str:
    parts, key = [], None
    for f in facts:
        k = (f["doc"], f["block"])
        if k != key:
            key = k
            parts.append(f"\n## {f['name']} 第 {f['page_no']} 頁 · 區塊：{f['summary']}" + ("（次要）" if f["secondary"] else ""))
        parts.append(f"- [{f['gid']}] {f['fact']}")
    return "\n".join(parts).strip()


def _batches(facts, limit) -> list[list[dict]]:
    """依文件（再依區塊）分批；同一區塊不拆開。主要歸類在前。"""
    facts = sorted(facts, key=lambda f: (f["secondary"], f["doc"], f["page_no"], f["block"]))
    blocks, cur = {}, []
    for f in facts:
        blocks.setdefault((f["secondary"], f["doc"], f["block"]), []).append(f)
    out = []
    for grp in blocks.values():
        if cur and len(_facts_text(cur + grp)) > limit:
            out.append(cur)
            cur = []
        cur += grp
    return out + ([cur] if cur else [])


# ---------- 驗證 ----------

def _label(text: str, by: dict) -> str:
    """文字裡已知的事實 id 換成「文件名 第 N 頁」（模型常在 conflict 的 note 標出處）；不認得的留著，由 ref_in_text 抓。"""
    return GID.sub(lambda m: f"{by[m[0]]['name']} 第 {by[m[0]]['page_no']} 頁" if m[0] in by else m[0], text)


def check(facts, out) -> list[dict]:
    """驗證並就地清理（移除不存在的 support、不合法的 kind）；回傳問題。insight 以序號標示。"""
    by = {f["gid"]: f for f in facts}
    if not isinstance(out.get("insights"), list) or not isinstance(out.get("unused", []), list):
        raise ValueError("JSON 結構不符合輸出格式")
    problems, ins = [], []
    for i, x in enumerate(out["insights"]):
        if not isinstance(x, dict) or x.get("kind") not in KINDS or not isinstance(x.get("statement"), str) \
                or not isinstance(x.get("support"), list):
            problems.append({"type": "bad_insight", "insight": i})
            continue
        x = {"kind": x["kind"], "statement": _label(x["statement"].strip(), by), "support": list(dict.fromkeys(map(str, x["support"]))),
             **({"note": _label(x["note"], by)} if isinstance(x.get("note"), str) and x["note"] else {})}
        if bad := [g for g in x["support"] if g not in by]:
            problems.append({"type": "bad_support", "insight": len(ins), "facts": bad})
            x["support"] = [g for g in x["support"] if g in by]
        src = set().union(*(_values(by[g]["fact"]) for g in x["support"]))
        if miss := [n for n, v in _tokens(GID.sub("", x["statement"])) if not v & src]:
            problems.append({"type": "number_not_in_support", "insight": len(ins), "numbers": miss})
        if x["kind"] in ("rule", "conflict") and len(x["support"]) < 2:
            problems.append({"type": f"{x['kind']}_needs_two", "insight": len(ins)})
        if x["kind"] == "conflict" and len({(by[g]["doc"], by[g]["page_no"]) for g in x["support"]}) < 2:
            problems.append({"type": "conflict_same_source", "insight": len(ins)})
        if INTERNAL.search(x["statement"] + x.get("note", "")):
            problems.append({"type": "ref_in_text", "insight": len(ins)})
        ins.append(x)
    if sum(x["kind"] == "summary" for x in ins) > 1:
        problems.append({"type": "too_many_summaries"})
    unused = [{"fact": str(u.get("fact")), "reason": str(u.get("reason", ""))} for u in out.get("unused", [])
              if isinstance(u, dict) and u.get("fact") in by]
    covered = {g for x in ins for g in x["support"]} | {u["fact"] for u in unused}
    if miss := [f["gid"] for f in facts if f["gid"] not in covered]:
        problems.append({"type": "uncovered", "facts": miss})
    out["insights"], out["unused"] = ins, unused
    return problems


_EXPLAIN = {"bad_json": "輸出格式錯誤", "bad_insight": "洞見格式錯誤（kind 必須是 summary/rule/trend/conflict，要有 statement 與 support）",
            "bad_support": "support 用了不存在或不屬於本主題的事實 id", "number_not_in_support": "statement 的數字在 support 事實中找不到（數字請照事實原文，不要自行計算）",
            "rule_needs_two": "rule 至少要 2 條事實支持", "conflict_needs_two": "conflict 至少要引用 2 條事實",
            "conflict_same_source": "conflict 的事實必須來自不同文件或不同頁", "ref_in_text": "文字裡出現了事實 id 或「#/」編號",
            "too_many_summaries": "summary 最多一條", "uncovered": "這些事實沒有被任何洞見引用，也沒有列入 unused"}


def _retry(p, problems) -> str:
    lines = [f"- {_EXPLAIN[x['type']]}：{json.dumps({k: v for k, v in x.items() if k != 'type'}, ensure_ascii=False)}"
             for x in problems]
    return p + "\n\n# 你上一次的輸出有以下問題，請修正後完整重新輸出\n" + "\n".join(lines)


def insight_id(tid, x) -> str:
    h = hashlib.sha256(json.dumps([x["kind"], x["statement"], sorted(x["support"])], ensure_ascii=False).encode()).hexdigest()
    return f"{tid}-{h[:8]}"


def _finalize(tid, out, problems) -> dict:
    ids = [insight_id(tid, x) for x in out["insights"]]
    seen, ins = set(), []
    for i, x in zip(ids, out["insights"]):
        if i not in seen:  # 完全相同的洞見只留一條
            seen.add(i)
            ins.append({"id": i, **x})
    warnings = [{**p, "insight": ids[p["insight"]]} if "insight" in p else p for p in problems]
    return {"insights": ins, "unused": out["unused"], "warnings": warnings}


# ---------- 綜整 ----------

def _ask(client, p, facts):
    """一次呼叫＋驗證，有問題重試一次。回傳 (out, problems)；格式錯兩次丟 ValueError。"""
    for attempt in (p, None):
        try:
            out = _json(client.chat(attempt or _retry(p, problems)))
            problems = check(facts, out)
        except ValueError as e:
            out, problems = None, [{"type": "bad_json", "detail": str(e)}]
        if out is not None and not problems:
            return out, []
        if attempt is None:
            break
    if out is None:
        raise ValueError(problems[0]["detail"])
    return out, problems


def synthesize(root: Path, cfg: dict, prev: dict | None = None, client=None, refresh=False) -> dict:
    client = client or client_from_env(cfg)
    t, inputs = topic_inputs(root)
    topics = active(t)
    old = {} if refresh else (prev or {}).get("topics", {})

    def one(tid):
        x, facts = topics[tid], inputs[tid]
        batches = _batches(facts, cfg.get("batch_chars", 12000))
        prompts = [prompt(cfg, "synthesize", topic=_topic_text(x), facts=_facts_text(b)) for b in batches]
        h = _hash(client.model, *prompts, cfg.get("max_tokens"), CHECK_VERSION)
        base = {"name": x["name"], "input_hash": h, "facts": len(facts), "batches": len(batches)}
        if (o := old.get(tid)) and o.get("input_hash") == h and "error" not in o:
            return tid, {**o, "name": x["name"]}
        if not facts:
            return tid, {**base, "insights": [], "unused": [], "warnings": []}
        try:
            if len(batches) == 1:
                out, problems = _ask(client, prompts[0], facts)
            else:  # 分批 → 合併；合併結果對全部事實驗證
                parts = [_ask(client, p, b)[0] for p, b in zip(prompts, batches)]
                partial = "\n\n".join(f"## 第 {i} 批\n" + json.dumps(o, ensure_ascii=False, indent=1) for i, o in enumerate(parts, 1))
                out, problems = _ask(client, prompt(cfg, "merge", topic=_topic_text(x), facts=_facts_text(facts), partial=partial), facts)
            return tid, {**base, **_finalize(tid, out, problems)}
        except Exception as e:  # 單一主題失敗不中斷、不進快取
            return tid, {**base, "error": f"{type(e).__name__}: {e}"}

    with ThreadPoolExecutor(int(os.getenv("DENSIFY_CONCURRENCY", 4))) as ex:
        result = dict(ex.map(one, topics))
    retired = dict((prev or {}).get("retired_topics", {}))
    for tid, v in (prev or {}).get("topics", {}).items():
        if tid not in topics:  # 主題被停用：洞見與審核紀錄保留，不再列為待審
            retired[tid] = v
    if errs := {tid: v["error"] for tid, v in result.items() if "error" in v}:
        print(f"WARNING: {len(errs)} 個主題綜整失敗：{errs}", file=sys.stderr)
    return {"model": client.model, "l2_version": t.get("version"), "topics": result, "retired_topics": retired}


def client_from_env(cfg):
    model = os.getenv("SYNTH_MODEL") or os.getenv("DENSIFY_MODEL")
    if not model:
        raise RuntimeError("沒有設定 SYNTH_MODEL 或 DENSIFY_MODEL")
    return Client(model, cfg.get("max_tokens"), float(os.getenv("DENSIFY_TIMEOUT", 600)))


# ---------- 審核 ----------

def _all_insights(l3) -> dict:
    return {i["id"]: i for v in (l3 or {}).get("topics", {}).values() for i in v.get("insights", [])} | \
        {i["id"]: i for v in (l3 or {}).get("retired_topics", {}).values() for i in v.get("insights", [])}


def reconcile(review: dict, prev: dict | None, l3: dict) -> dict:
    """重跑後：id 還在的保留審核；消失的移入 orphaned（附當時的洞見內容）。"""
    review = {"updated_at": review.get("updated_at", ""), "items": dict(review.get("items", {})),
              "orphaned": dict(review.get("orphaned", {}))}
    now_ids, old = _all_insights(l3), _all_insights(prev)
    for iid in [i for i in review["items"] if i not in now_ids]:
        review["orphaned"][iid] = {**review["items"].pop(iid), "insight": old.get(iid)}
    return review


def apply_review(review: dict, l3: dict, iid: str, action: str, statement: str | None = None) -> dict:
    if iid not in _all_insights(l3):
        raise KeyError(f"沒有洞見 {iid}")
    if action == "approve":
        item = {"status": "approved"}
    elif action == "reject":
        item = {"status": "rejected"}
    elif action == "edit":
        if not (statement or "").strip():
            raise ValueError("修改後的文字不可空白")
        item = {"status": "edited", "statement": statement.strip()}
    else:
        raise ValueError("action 必須是 approve、reject 或 edit")
    review["items"][iid] = {**item, "at": now()}
    review["updated_at"] = now()
    return review


def approved_insights(root: Path) -> list[dict]:
    """下游（Compose）唯一入口：已核准或修改過的洞見，附出處鏈（事實 → 文件定稿 → 頁 → L0 refs）。"""
    l3, review = _read(root / "L3_insights.json") or {"topics": {}}, _read(root / "L3_review.json") or {"items": {}}
    _, inputs = topic_inputs(root)
    facts = {f["gid"]: f for fs in inputs.values() for f in fs}
    out = []
    for tid, v in l3["topics"].items():
        for i in v.get("insights", []):
            r = review["items"].get(i["id"], {})
            if r.get("status") not in ("approved", "edited"):
                continue
            out.append({"id": i["id"], "topic": tid, "topic_name": v["name"], "kind": i["kind"],
                        "statement": r.get("statement") or i["statement"], **({"note": i["note"]} if i.get("note") else {}),
                        "status": r["status"],
                        "support": [{k: facts[g][k] for k in ("gid", "fact", "name", "release", "page_no", "refs")}
                                    for g in i["support"] if g in facts]})
    return out


def summary(l3, review) -> dict:
    ins = [i for v in l3["topics"].values() for i in v.get("insights", [])]
    st = [review["items"].get(i["id"], {}).get("status", "pending") for i in ins]
    return {"topics": len(l3["topics"]), "insights": len(ins), "pending": st.count("pending"),
            "approved": st.count("approved") + st.count("edited"), "rejected": st.count("rejected"),
            "conflicts": sum(i["kind"] == "conflict" for i in ins),
            "warnings": sum(len(v.get("warnings", [])) for v in l3["topics"].values()),
            "errors": sum("error" in v for v in l3["topics"].values())}


# ---------- 審核頁 ----------

KIND_LABEL = {"summary": "綜述", "rule": "規則", "trend": "趨勢", "conflict": "矛盾"}
STATUS_LABEL = {"pending": "待審", "approved": "已核准", "edited": "已修改", "rejected": "已駁回"}


def render_html(l3, review, facts) -> str:
    s = summary(l3, review)
    parts = [f"<h1>L3 洞見審核</h1><p class='muted'>{s['topics']} 個主題 · {s['insights']} 條洞見 · 待審 {s['pending']} · "
             f"已核准 {s['approved']} · 駁回 {s['rejected']} · 矛盾 {s['conflicts']} · 警告 {s['warnings']} · 失敗 {s['errors']}</p>"
             "<p class='muted'>下游只使用「已核准」與「已修改」的洞見。重新綜整後內容改變的洞見會回到待審。</p>"]
    for tid, v in l3["topics"].items():
        parts.append(f"<h2>{escape(v['name'])} <small>{tid} · {v.get('facts', 0)} 條事實</small></h2>")
        if "error" in v:
            parts.append(f"<p class='warn'>綜整失敗：{escape(v['error'])}</p>")
            continue
        warn = {}
        for w in v.get("warnings", []):
            warn.setdefault(w.get("insight"), []).append(w)
        for i in v["insights"]:
            r = review["items"].get(i["id"], {})
            st = r.get("status", "pending")
            sup = "".join(f"<li>{escape(facts[g]['fact']) if g in facts else escape(g)} <small>· "
                          + (f"<a href='{escape(facts[g]['doc'])}/l1.html'>{escape(facts[g]['name'])}</a> 第 {facts[g]['page_no']} 頁"
                             if g in facts else "") + "</small></li>" for g in i["support"])
            ws = "".join(f"<div class='warn'>⚠ {escape(_EXPLAIN.get(w['type'], w['type']))}"
                         f"{escape(' ' + ', '.join(map(str, w.get('numbers', []))) if w.get('numbers') else '')}</div>"
                         for w in warn.get(i["id"], []))
            edited = f"<div class='edited'>修改後：{escape(r['statement'])}</div>" if st == "edited" else ""
            parts.append(
                f"<div class='ins {i['kind']} {st}' data-id='{i['id']}'><div class='head'><span class='kind'>{KIND_LABEL[i['kind']]}</span>"
                f"<span class='st'>{STATUS_LABEL[st]}</span><small>{i['id']}</small></div>"
                f"<div class='stmt'>{escape(i['statement'])}</div>{edited}"
                + (f"<div class='note'>{escape(i['note'])}</div>" if i.get("note") else "") + ws
                + f"<details><summary>{len(i['support'])} 條事實</summary><ul>{sup}</ul></details>"
                f"<div class='btns'><button data-act='approve'>核准</button> <button data-act='edit'>修改</button> "
                f"<button data-act='reject'>駁回</button></div></div>")
        if v.get("unused"):
            parts.append(f"<details class='unused'><summary>未使用的事實（{len(v['unused'])}）</summary><ul>"
                         + "".join(f"<li>{escape(facts[u['fact']]['fact']) if u['fact'] in facts else escape(u['fact'])} — "
                                   f"<small>{escape(u['reason'])}</small></li>" for u in v["unused"]) + "</ul></details>")
        if tw := [w for w in v.get("warnings", []) if "insight" not in w]:
            parts.append("".join(f"<div class='warn'>⚠ {escape(_EXPLAIN.get(w['type'], w['type']))}"
                                 f"{escape(' ' + ', '.join(w.get('facts', []))) if w.get('facts') else ''}</div>" for w in tw))
    if l3.get("retired_topics"):
        parts.append(f"<p class='muted'>已停用主題的洞見保留在 L3_insights.json 的 retired_topics（{len(l3['retired_topics'])} 個主題），不列入審核。</p>")
    return f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>L3 洞見審核</title>
<style>
:root {{ --bg:#F6F5F1; --card:#FFFFFF; --ink:#1B2433; --muted:#667085; --line:#DEDBD2; --accent:#D9692B; --warn:#B45309;
        --ok:#2E7D4F; --bad:#B42318; --blue:#2F5D9E; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#141922; --card:#1D2430; --ink:#E6EAF0; --muted:#98A2B3; --line:#2E3746;
         --accent:#F0904F; --warn:#F2B35A; --ok:#5CC98A; --bad:#F97066; --blue:#84ADEA; }} }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.7 "PingFang TC","Noto Sans TC","Microsoft JhengHei",sans-serif; }}
main {{ max-width:960px; margin:0 auto; padding:16px 16px 64px; }} a {{ color:var(--accent); }}
h1 {{ font-size:22px; }} h2 {{ font-size:19px; margin-top:32px; padding-top:12px; border-top:1px solid var(--line); }}
h2 small, .muted, small {{ color:var(--muted); font-size:13px; font-weight:normal; }} .warn {{ color:var(--warn); font-size:14px; }}
.ins {{ background:var(--card); border:1px solid var(--line); border-left:4px solid var(--line); border-radius:8px; padding:8px 12px; margin:10px 0; overflow-wrap:anywhere; }}
.ins.approved, .ins.edited {{ border-left-color:var(--ok); }} .ins.rejected {{ border-left-color:var(--bad); opacity:.65; }}
.head {{ display:flex; gap:8px; align-items:center; flex-wrap:wrap; }}
.kind {{ font-size:12px; padding:0 8px; border-radius:10px; background:var(--line); }}
.conflict .kind {{ background:var(--warn); color:#fff; }} .rule .kind {{ background:var(--blue); color:#fff; }}
.st {{ font-size:12px; color:var(--muted); }} .approved .st, .edited .st {{ color:var(--ok); }} .rejected .st {{ color:var(--bad); }}
.stmt {{ margin:4px 0; }} .edited {{ color:var(--ok); }} .note {{ font-size:14px; color:var(--muted); }}
details ul {{ margin:4px 0; padding-left:20px; font-size:14px; }} summary {{ cursor:pointer; font-size:13px; color:var(--muted); }}
button {{ font:inherit; font-size:13px; padding:2px 10px; margin-top:4px; cursor:pointer; }}
</style></head><body><main>
<nav><a href="/">← 回首頁</a> · <a href="l2.html">L2 主題</a></nav>
{''.join(parts)}
</main>
<script>
const BASE = {json.dumps(review.get('updated_at', ''))};
document.addEventListener('click', async e => {{
  const b = e.target.closest('button[data-act]');
  if (!b) return;
  const card = b.closest('.ins'), act = b.dataset.act;
  let statement;
  if (act === 'edit') {{
    statement = prompt('修改洞見文字：', card.querySelector('.edited')?.textContent.replace(/^修改後：/, '') || card.querySelector('.stmt').textContent);
    if (statement === null) return;
  }}
  b.disabled = true;
  const r = await fetch('/api/insights', {{method: 'POST', headers: {{'Content-Type': 'application/json'}},
    body: JSON.stringify({{base: BASE, id: card.dataset.id, action: act, statement}})}}).catch(() => null);
  if (r && r.ok) location.reload();
  else {{ alert(r && r.status === 409 ? '審核紀錄已被其他人更新，請重新整理' : '失敗：' + (r ? await r.text() : '連不到服務（CLI 產生的頁面請改用 synthesize.py --approve）')); b.disabled = false; }}
}});
</script></body></html>"""


def save(root: Path, l3: dict, review: dict):
    _write(root / "L3_insights.json", l3)
    _write(root / "L3_review.json", review)
    _, inputs = topic_inputs(root)
    (root / "l3.html").write_text(render_html(l3, review, {f["gid"]: f for fs in inputs.values() for f in fs}))


def run(root: Path, cfg: dict, client=None, refresh=False) -> tuple[dict, dict]:
    prev = _read(root / "L3_insights.json")
    l3 = synthesize(root, cfg, prev, client, refresh)
    review = reconcile(_read(root / "L3_review.json") or {}, prev, l3)
    save(root, l3, review)
    return l3, review


# ---------- 自我檢查 ----------

class _Fake:
    """每個主題：一條 summary 引用全部事實；有 2 條以上時加一條 rule。
    事實含「良率」且出現兩個不同數字時加一條 conflict。bad=True 時第一次漏一條事實、寫一個編造的數字。"""
    model = "fake"

    def __init__(self, bad=False):
        self.bad, self.calls = bad, 0

    def chat(self, p):
        self.calls += 1
        body = p.split("# 各批的洞見")[0] if "# 各批的洞見" in p else p
        facts = re.findall(r"^- \[(\S+)\] (.*)$", p.split("# 規則")[0].split("# 全部事實")[-1] if "# 全部事實" in p else body, re.M)
        gids = [g for g, _ in facts]
        first = self.bad and "上一次的輸出" not in p
        ins = [{"kind": "summary", "statement": "主題綜述" + (" 99.9%" if first else ""), "support": gids[:-1] if first else gids}]
        if len(gids) >= 2:
            ins.append({"kind": "rule", "statement": "規則", "support": gids[:2]})
        ys = [(g, t) for g, t in facts if "良率" in t]
        if len(ys) >= 2 and _values(ys[0][1]) != _values(ys[1][1]):
            ins.append({"kind": "conflict", "statement": "良率說法不一致", "note": "兩份文件數字不同", "support": [ys[0][0], ys[1][0]]})
        return "```json\n" + json.dumps({"insights": ins, "unused": []}, ensure_ascii=False) + "\n```"


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from dotenv import load_dotenv

        load_dotenv()
        ap = argparse.ArgumentParser()
        ap.add_argument("root", type=Path)
        ap.add_argument("--config", default="synthesize.yaml")
        ap.add_argument("--refresh", action="store_true")
        ap.add_argument("--approve", nargs="*", default=[])
        ap.add_argument("--reject", nargs="*", default=[])
        a = ap.parse_args()
        if a.approve or a.reject:  # 只審核，不重新綜整
            l3, review = _read(a.root / "L3_insights.json"), _read(a.root / "L3_review.json") or {"items": {}}
            for iid in a.approve:
                apply_review(review, l3, iid, "approve")
            for iid in a.reject:
                apply_review(review, l3, iid, "reject")
            save(a.root, l3, review)
        else:
            l3, review = run(a.root, load_config(a.config), refresh=a.refresh)
        print(f"wrote {a.root}/L3_insights.json、L3_review.json、l3.html  {summary(l3, review)}")
        sys.exit()

    import shutil
    import tempfile

    from cluster import _l1, _mkdoc

    cfg = load_config()
    root = Path(tempfile.mkdtemp())
    _mkdoc(root, "a", [(1, _l1((1, ["N3 良率 92.3%", "缺陷密度 0.06"]), (2, ["建廠成本上升"])))])
    _mkdoc(root, "b", [(1, _l1((1, ["N3 良率 91.0%"])))])
    for d in ("a", "b"):  # L1 補上 refs，測出處鏈
        p = root / d / "releases" / "v1" / "L1_facts.json"
        l1 = _read(p)
        for pg in l1["pages"]:
            for b in pg["blocks"]:
                for f in b["facts"]:
                    f["refs"] = ["#/texts/1"]
        _write(p, l1)

    def blk(bid, s, f, topics):
        return {"block": bid, "summary": s, "facts": [{"id": f, "fact": s}], "topics": topics}
    _write(root / "L2_topics.json", {"version": 3, "topics": [
        {"id": "t1", "name": "良率", "description": "y", "status": "active"},
        {"id": "t2", "name": "成本", "description": "c", "status": "active"}], "proposals": [], "history": []})
    _write(root / "L2_assign.json", {"topics_version": 3, "skipped": [], "docs": {
        "a": {"name": "a.pptx", "release": "v1", "pages": [
            {"page_no": 1, "blocks": [blk("p1-k1", "N3 良率 92.3%", "p1-f1", [{"id": "t1", "role": "primary"}]),
                                      blk("p1-k2", "缺陷密度 0.06", "p1-f2", [{"id": "t1", "role": "primary"}, {"id": "t2", "role": "secondary"}])]},
            {"page_no": 2, "blocks": [blk("p2-k1", "建廠成本上升", "p2-f1", [{"id": "t2", "role": "primary"}])]}]},
        "b": {"name": "b.pptx", "release": "v1", "pages": [
            {"page_no": 1, "blocks": [blk("p1-k1", "N3 良率 91.0%", "p1-f1", [{"id": "t1", "role": "primary"}])]}]}}})
    t, inp = topic_inputs(root)
    assert [f["gid"] for f in inp["t1"]] == ["a:p1-f1", "a:p1-f2", "b:p1-f1"] and inp["t2"][0]["secondary"]
    assert inp["t1"][0]["refs"] == ["#/texts/1"] and "（次要）" in _facts_text(inp["t2"])

    # 綜整：t1 有跨文件矛盾；重試修正漏引用與編造數字
    fake = _Fake(bad=True)
    l3, review = run(root, cfg, fake)
    t1 = l3["topics"]["t1"]
    assert fake.calls == 4 and t1["warnings"] == [] and l3["topics"]["t2"]["warnings"] == []
    kinds = [i["kind"] for i in t1["insights"]]
    assert kinds == ["summary", "rule", "conflict"] and all(i["id"].startswith("t1-") for i in t1["insights"])
    conflict = t1["insights"][2]
    assert set(conflict["support"]) == {"a:p1-f1", "b:p1-f1"}
    html = (root / "l3.html").read_text()
    assert "矛盾" in html and "待審 5" in html and "a/l1.html" in html

    # 快取：沒變不重打；id 穩定
    calls = fake.calls
    l3b, _ = run(root, cfg, fake)
    assert fake.calls == calls and [i["id"] for i in l3b["topics"]["t1"]["insights"]] == [i["id"] for i in t1["insights"]]

    # 審核：核准 / 修改 / 駁回；approved_insights 只回傳核准與修改，附出處鏈
    ids = [i["id"] for i in t1["insights"]]
    apply_review(review, l3, ids[0], "approve")
    apply_review(review, l3, ids[1], "edit", "修改後的規則")
    apply_review(review, l3, ids[2], "reject")
    save(root, l3, review)
    ap = approved_insights(root)
    assert [(x["id"], x["status"]) for x in ap] == [(ids[0], "approved"), (ids[1], "edited")]
    assert ap[1]["statement"] == "修改後的規則" and ap[0]["support"][0]["refs"] == ["#/texts/1"] and ap[0]["support"][0]["release"] == "v1"
    for bad in (("nope", "approve"), (ids[0], "edit")):
        try:
            apply_review(review, l3, *bad)
            raise AssertionError(bad)
        except (KeyError, ValueError):
            pass

    # 輸入變動：只有 t1 重跑；summary 的 support 變了 → 新 id 待審，舊審核移入 orphaned
    l2 = _read(root / "L2_assign.json")
    l2["docs"]["b"]["pages"][0]["blocks"].append(blk("p1-k2", "N3 良率改善", "p1-f2", [{"id": "t1", "role": "primary"}]))
    _write(root / "L2_assign.json", l2)
    l1 = _read(root / "b" / "releases" / "v1" / "L1_facts.json")
    l1["pages"][0]["blocks"].append({"id": "p1-k2", "summary": "N3 良率改善", "facts": [{"id": "p1-f2", "fact": "N3 良率改善", "refs": []}]})
    _write(root / "b" / "releases" / "v1" / "L1_facts.json", l1)
    fake2 = _Fake()
    l3c, review = run(root, cfg, fake2)
    assert fake2.calls == 1  # 只有 t1
    assert ids[0] in review["orphaned"] and review["orphaned"][ids[0]]["insight"]["kind"] == "summary"
    assert review["items"].get(ids[1], {}).get("status") == "edited"  # rule 的內容沒變 → 審核保留
    assert summary(l3c, review)["pending"] >= 1

    # 驗證：直接測 check
    facts = inp["t1"]
    out = {"insights": [{"kind": "rule", "statement": "良率 95%", "support": ["a:p1-f1", "zz:p9-f9"]},
                        {"kind": "conflict", "statement": "見 zz:p9-f9", "support": ["a:p1-f1", "a:p1-f1"]},
                        {"kind": "summary", "statement": "s", "support": []}, {"kind": "summary", "statement": "s2", "support": []},
                        {"kind": "bogus", "statement": "x", "support": []}], "unused": [{"fact": "a:p1-f2", "reason": "r"}]}
    types = {p["type"] for p in check(facts, out)}
    assert types == {"bad_support", "number_not_in_support", "rule_needs_two", "conflict_needs_two", "conflict_same_source",
                     "ref_in_text", "too_many_summaries", "bad_insight", "uncovered"}, types
    assert out["insights"][0]["support"] == ["a:p1-f1"] and len(out["insights"]) == 4
    o = {"insights": [{"kind": "conflict", "statement": "良率不一致", "note": "a:p1-f1 寫 92.3%，b:p1-f1 寫 91.0%",
                       "support": ["a:p1-f1", "b:p1-f1"]}], "unused": [{"fact": "a:p1-f2", "reason": ""}]}
    assert check(facts, o) == [] and o["insights"][0]["note"] == "a.pptx 第 1 頁 寫 92.3%，b.pptx 第 1 頁 寫 91.0%"  # 事實 id 換成可讀出處
    assert {p["type"] for p in check(facts, {"insights": [{"kind": "trend", "statement": "92.3% → 91.0%", "support": ["a:p1-f1", "b:p1-f1"]}],
                                             "unused": [{"fact": "a:p1-f2", "reason": ""}]})} == set()  # 數字在 support 中

    # 分批：超過 batch_chars → 分批＋合併，結果涵蓋全部事實
    small = {**cfg, "batch_chars": 60}
    assert len(_batches(inp["t1"], 60)) > 1
    fake3 = _Fake()
    l3d = synthesize(root, small, None, fake3, refresh=True)
    assert l3d["topics"]["t1"]["batches"] > 1 and l3d["topics"]["t1"]["warnings"] == []
    assert fake3.calls == sum(v["batches"] + (v["batches"] > 1) for v in l3d["topics"].values())  # 每批一次＋多批時合併一次

    # 主題停用 → 洞見移到 retired_topics，審核紀錄不變成 orphaned
    t = _read(root / "L2_topics.json")
    t["topics"][1]["status"] = "retired"
    _write(root / "L2_topics.json", t)
    t2_ids = [i["id"] for i in l3c["topics"]["t2"]["insights"]]
    apply_review(review, l3c, t2_ids[0], "approve")
    _write(root / "L3_review.json", review)
    l3e, review = run(root, cfg, _Fake())
    assert "t2" in l3e["retired_topics"] and "t2" not in l3e["topics"] and t2_ids[0] in review["items"]
    assert all(x["topic"] != "t2" for x in approved_insights(root))

    # 設定錯誤
    bad_cfg = root / "bad.yaml"
    bad_cfg.write_text(Path("synthesize.yaml").read_text().replace("  {facts}", "  {slide_title}", 1))
    try:
        load_config(bad_cfg)
        raise AssertionError
    except ValueError as e:
        assert "slide_title" in str(e)
    shutil.rmtree(root)
    print("ok")
