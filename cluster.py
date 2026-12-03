"""L2 Cluster：把語料庫中各文件最新定稿的 L1 區塊，用 LLM 歸到一份全域主題清單（不用 embedding）。

語料庫根目錄 root（服務為 $KE_DATA）底下每個資料夾是一份文件，只讀 <doc>/releases/v<最新>/L1_facts.json。
輸出在 root：
    L2_topics.json  主題清單 {version, topics: [{id, name, description, status, merged_into?}], proposals, history}
                    只能經核准改變；LLM 只產生提議（add / merge / split / rename / retire）。核准或駁回都讓 version 加一。
    L2_assign.json  {model, topics_version, skipped, docs: {doc: {name, release, pages: [{page_no, title, input_hash,
                    topics_version, blocks: [{block, summary, facts, topics: [{id, role}]}], warnings}]}}}
    l2.html         主題頁（提議的核准／駁回、依主題列出區塊）
流程：清單空 → 有 topics.yaml 就當 version 1，否則 LLM 擬草案（只產生提議、不歸類）→ 人核准 → 以頁為單位歸類。
驗證（程式）：區塊恰好一次、主題存在且 active、≤2 且恰好一個 primary、空的要在 add 提議中、提議不與現有名稱重複。
未通過重試一次，仍不合法的部分移除並記 warnings。快取：模型＋提示詞（含主題清單）＋max_tokens＋CHECK_VERSION。

    uv run python cluster.py <root> [--approve p1 p2] [--reject p3] [--reorganize] [--refresh]
    uv run python cluster.py        自我檢查（假模型，不打 API）
"""
import argparse
import json
import os
import string
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html import escape
from pathlib import Path

import yaml

from vlm import Client, _hash

CHECK_VERSION = 1
MAX_TOPICS = 2
VARS = {"assign": {"topics", "rejected", "doc", "page_title", "blocks"},
        "draft": {"blocks", "rejected"}, "reorganize": {"topics", "rejected"}, "consolidate": {"topics", "proposals"}}
FORMAT = {
    "assign": '{"assign": [{"block": "p3-k1", "topics": [{"id": "t1", "role": "primary"}, {"id": "t4", "role": "secondary"}]}],\n'
              ' "proposals": [{"name": "…", "description": "…", "reason": "…", "blocks": ["p3-k2"]}]}',
    "draft": '{"proposals": [{"name": "…", "description": "…", "reason": "…"}]}',
    "consolidate": '{"groups": [{"name": "…", "description": "…", "members": ["p10", "p12"]}]}',
    "reorganize": '{"proposals": [{"action": "merge", "from": ["t3"], "into": "t1", "reason": "…"},\n'
                  '  {"action": "split", "topic": "t2", "into": [{"name": "…", "description": "…"}], "reason": "…"},\n'
                  '  {"action": "rename", "topic": "t5", "name": "…", "description": "…", "reason": "…"},\n'
                  '  {"action": "retire", "topic": "t6", "reason": "…"}]}',
}


def now():
    return datetime.now().isoformat(timespec="seconds")


def load_config(path="cluster.yaml") -> dict:
    cfg = yaml.safe_load(Path(path).read_text())
    for key, allowed in VARS.items():
        try:
            used = {f for _, f, _, _ in string.Formatter().parse(cfg[key]) if f is not None}
        except ValueError as e:
            raise ValueError(f"{path}：{key} 的大括號有誤（字面上的大括號要寫兩個）：{e}") from None
        if bad := used - allowed:
            raise ValueError(f"{path}：{key} 用了不存在的變數 {sorted(bad)}，可用：{sorted(allowed)}")
    return cfg


def prompt(cfg, key, **kw) -> str:
    return cfg[key].format(**kw) + f"\n\n# 輸出格式\n只輸出一個 JSON 物件，不要有其他文字：\n{FORMAT[key]}"


def _json(text: str) -> dict:
    try:
        out = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except ValueError as e:
        raise ValueError(f"不是合法的 JSON：{e}") from None
    if not isinstance(out, dict) or not isinstance(out.get("proposals", []), list):
        raise ValueError("JSON 結構不符合輸出格式")
    return out


def _read(p: Path, default=None):
    return json.loads(p.read_text()) if p.exists() else default


def _write(p: Path, data):
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    os.replace(tmp, p)


# ---------- 主題清單 ----------

def load_topics(root: Path, seed: Path = Path("topics.yaml")) -> dict:
    """L2_topics.json；不存在時有種子清單就建 version 1（人寫的不用再核准），否則空清單（version 0）。"""
    if (t := _read(root / "L2_topics.json")) is not None:
        return t
    t = {"version": 0, "topics": [], "proposals": [], "history": [], "next_topic": 1, "next_proposal": 1}
    if seed.exists():
        for s in yaml.safe_load(seed.read_text()) or []:
            _new_topic(t, s["name"], s.get("description", ""))
        t["version"] = 1
        t["history"].append({"version": 1, "at": now(), "action": "seed", "source": str(seed)})
    return t


def active(t) -> dict:
    return {x["id"]: x for x in t["topics"] if x["status"] == "active"}


def rejected_names(t) -> list[str]:
    return sorted({h["proposal"]["name"] for h in t["history"] if h["action"] == "reject" and h["proposal"].get("name")})


def _new_topic(t, name, description) -> str:
    tid = f"t{t['next_topic']}"
    t["next_topic"] += 1
    t["topics"].append({"id": tid, "name": name, "description": description, "status": "active"})
    return tid


def add_proposals(t, props: list[dict]):
    """新的提議併入清單；add 同名（不分大小寫）合併 blocks，不另開一筆。"""
    names = {p["name"].casefold(): p for p in t["proposals"] if p["action"] == "add"}
    for p in props:
        if p["action"] == "add" and (old := names.get(p["name"].casefold())):
            old["blocks"] += [b for b in p.get("blocks", []) if b not in old["blocks"]]
            continue
        p = {"id": f"p{t['next_proposal']}", **p}
        t["next_proposal"] += 1
        t["proposals"].append(p)
        if p["action"] == "add":
            names[p["name"].casefold()] = p


def apply_proposal(t, pid: str, approve: bool):
    """核准或駁回一筆提議；兩者都讓 version 加一（駁回的名稱會寫進提示詞，結果因此會變）。"""
    p = next((p for p in t["proposals"] if p["id"] == pid), None)
    if p is None:
        raise KeyError(f"沒有提議 {pid}")
    topics = {x["id"]: x for x in t["topics"]}
    if approve:
        a = p["action"]
        if a == "add":
            _new_topic(t, p["name"], p.get("description", ""))
        elif a == "merge":
            for f in p["from"]:
                topics[f].update(status="retired", merged_into=p["into"])
        elif a == "split":
            topics[p["topic"]]["status"] = "retired"
            topics[p["topic"]]["split_into"] = [_new_topic(t, s["name"], s.get("description", "")) for s in p["into"]]
        elif a == "rename":
            topics[p["topic"]].update(name=p["name"], description=p.get("description", topics[p["topic"]]["description"]))
        elif a == "retire":
            topics[p["topic"]]["status"] = "retired"
    t["proposals"].remove(p)
    t["version"] += 1
    t["history"].append({"version": t["version"], "at": now(), "action": "approve" if approve else "reject", "proposal": p})


def _valid_reorg(t, p) -> bool:
    ids = active(t)
    a = p.get("action")
    return (a == "merge" and p.get("into") in ids and isinstance(p.get("from"), list) and p["from"]
            and all(f in ids and f != p["into"] for f in p["from"])) \
        or (a == "split" and p.get("topic") in ids and isinstance(p.get("into"), list) and len(p["into"]) >= 2
            and all(isinstance(s, dict) and s.get("name") for s in p["into"])) \
        or (a == "rename" and p.get("topic") in ids and bool(p.get("name"))) \
        or (a == "retire" and p.get("topic") in ids)


# ---------- 輸入 ----------

def corpus_inputs(root: Path) -> tuple[list[dict], list[str]]:
    """每份文件最新定稿的 L1 → 每頁 {doc, name, release, page_no, title, blocks}；最新定稿沒有 L1 的列入 skipped。"""
    pages, skipped = [], []
    for d in sorted(p for p in root.iterdir() if (p / "releases").is_dir()):
        rels = sorted((p for p in (d / "releases").glob("v*") if p.name[1:].isdigit()), key=lambda p: int(p.name[1:]))
        if not rels or not (rels[-1] / "L1_facts.json").exists():
            skipped.append(d.name)
            continue
        rel = rels[-1]
        l1 = _read(rel / "L1_facts.json")
        name = (_read(rel / "manifest.json", {}).get("source") or {}).get("name", d.name)
        titles = {s["page_no"]: s["title"] for s in (_read(rel / "L0_pages.json") or {"slides": []})["slides"]}
        for p in l1["pages"]:
            blocks = [{"block": b["id"], "summary": b["summary"], "facts": [{"id": f["id"], "fact": f["fact"]} for f in b["facts"]]}
                      for b in p.get("blocks", [])]
            if blocks:
                pages.append({"doc": d.name, "name": name, "release": rel.name, "page_no": p["page_no"],
                              "title": titles.get(p["page_no"]) or "", "blocks": blocks})
    return pages, skipped


def _topics_text(t) -> str:
    return "\n".join(f"{x['id']} · {x['name']}：{x['description']}" for x in active(t).values()) or "（無）"


def _blocks_text(blocks) -> str:
    return "\n\n".join(f"[{b['block']}] {b['summary']}\n" + "\n".join(f"  - {f['fact']}" for f in b["facts"]) for b in blocks)


# ---------- 歸類 ----------

def check(page, out, t) -> list[dict]:
    """驗證並就地修正 assign 輸出；回傳問題清單。"""
    problems, ids, names = [], active(t), {x["name"].casefold() for x in t["topics"]} | {n.casefold() for n in rejected_names(t)}
    want = [b["block"] for b in page["blocks"]]
    props = [p for p in out.get("proposals", []) if isinstance(p, dict) and p.get("name")]
    if dup := [p["name"] for p in props if p["name"].casefold() in names]:
        problems.append({"type": "duplicate_topic_name", "names": dup})
    props = [{"action": "add", "name": p["name"], "description": p.get("description", ""), "reason": p.get("reason", ""),
              "blocks": [b for b in p.get("blocks", []) if b in want]} for p in props if p["name"].casefold() not in names]
    proposed = {b for p in props for b in p["blocks"]}
    seen, assign = set(), []
    for a in out.get("assign", []) if isinstance(out.get("assign"), list) else []:
        if not isinstance(a, dict) or a.get("block") not in want or a["block"] in seen:
            continue
        seen.add(a["block"])
        tl = [x for x in a.get("topics", []) if isinstance(x, dict)] if isinstance(a.get("topics"), list) else []
        if bad := [x.get("id") for x in tl if x.get("id") not in ids]:
            problems.append({"type": "unknown_topic", "block": a["block"], "topics": bad})
        tl = list({x["id"]: x for x in tl if x.get("id") in ids}.values())  # 同一主題重複只留一個
        if len(tl) > MAX_TOPICS:
            problems.append({"type": "too_many_topics", "block": a["block"]})
            tl = tl[:MAX_TOPICS]
        if tl and sum(x.get("role") == "primary" for x in tl) != 1:
            problems.append({"type": "bad_primary", "block": a["block"]})
            tl.sort(key=lambda x: x.get("role") != "primary")
        tl = [{"id": x["id"], "role": "primary" if i == 0 else "secondary"} for i, x in enumerate(tl)]
        if not tl and a["block"] not in proposed:
            problems.append({"type": "unassigned_without_proposal", "block": a["block"]})
        assign.append({"block": a["block"], "topics": tl})
    if missing := [b for b in want if b not in seen]:
        problems.append({"type": "missing_block", "blocks": missing})
        assign += [{"block": b, "topics": []} for b in missing]
    out["assign"] = sorted(assign, key=lambda a: want.index(a["block"]))
    out["proposals"] = props
    return problems


_EXPLAIN = {"bad_json": "輸出格式錯誤", "duplicate_topic_name": "提議的主題名稱與現有或已駁回的主題相同，請改用現有主題",
            "unknown_topic": "用了不存在的主題 id", "too_many_topics": f"一個區塊最多 {MAX_TOPICS} 個主題",
            "bad_primary": "每個區塊要恰好一個 primary", "missing_block": "這些區塊沒有出現在 assign 中",
            "unassigned_without_proposal": "區塊沒有任何主題，卻也沒有列在新主題提議的 blocks 中"}


def _retry(p, problems) -> str:
    lines = [f"- {_EXPLAIN[x['type']]}：{json.dumps({k: v for k, v in x.items() if k != 'type'}, ensure_ascii=False)}"
             for x in problems]
    return p + "\n\n# 你上一次的輸出有以下問題，請修正後完整重新輸出\n" + "\n".join(lines)


def assign(pages, t, cfg, prev, client) -> list[dict]:
    """每頁一次呼叫；輸入沒變沿用 prev。回傳每頁結果（含 proposals，寫檔前會移出）。"""
    old = {(d, p["page_no"]): p for d, x in (prev or {}).get("docs", {}).items() for p in x["pages"] if "error" not in p}
    topics, rejected = _topics_text(t), "、".join(rejected_names(t)) or "（無）"

    def one(page):
        pr = prompt(cfg, "assign", topics=topics, rejected=rejected, doc=page["name"], page_title=page["title"],
                    blocks=_blocks_text(page["blocks"]))
        h = _hash(client.model, pr, cfg.get("max_tokens"), CHECK_VERSION)
        base = {"doc": page["doc"], "page_no": page["page_no"], "title": page["title"], "input_hash": h,
                "topics_version": t["version"]}
        if (o := old.get((page["doc"], page["page_no"]))) and o["input_hash"] == h:
            return {**o, "doc": page["doc"]}

        def ask(p):
            try:
                out = _json(client.chat(p))
            except ValueError as e:
                return None, [{"type": "bad_json", "detail": str(e)}]
            return out, check(page, out, t)

        try:
            out, problems = ask(pr)
            if problems:
                out, problems = ask(_retry(pr, problems))
            if out is None:
                raise ValueError(problems[0]["detail"])
        except Exception as e:  # 單頁失敗不中斷、不進快取
            return {**base, "error": f"{type(e).__name__}: {e}"}
        by = {b["block"]: b for b in page["blocks"]}
        return {**base, "blocks": [{**by[a["block"]], "topics": a["topics"]} for a in out["assign"]],
                "proposals": [{**p, "blocks": [{"doc": page["doc"], "block": b} for b in p["blocks"]]} for p in out["proposals"]],
                "warnings": problems}

    with ThreadPoolExecutor(int(os.getenv("DENSIFY_CONCURRENCY", 4))) as ex:
        return list(ex.map(one, pages))


def draft(pages, t, cfg, client) -> list[dict]:
    """清單空、也沒有種子清單：讀全部摘要（分批）擬主題草案，只產生 add 提議。"""
    lines = [f"- {p['name']} 第 {p['page_no']} 頁 [{b['block']}] {b['summary']}" for p in pages for b in p["blocks"]]
    batches, cur = [], []
    for ln in lines:
        if cur and sum(map(len, cur)) + len(ln) > cfg.get("draft_batch_chars", 12000):
            batches.append(cur)
            cur = []
        cur.append(ln)
    batches += [cur] if cur else []
    rejected, props = "、".join(rejected_names(t)) or "（無）", []
    for b in batches:
        out = _json(client.chat(prompt(cfg, "draft", blocks="\n".join(b), rejected=rejected)))
        props += [{"action": "add", "name": p["name"], "description": p.get("description", ""), "reason": p.get("reason", ""),
                   "blocks": []} for p in out["proposals"] if isinstance(p, dict) and p.get("name")]
    return props


def reorganize(t, l2, cfg, client) -> list[dict]:
    """每個主題的區塊數與部分摘要 → merge / split / rename / retire 提議（不合法的丟掉）。"""
    members = {tid: [] for tid in active(t)}
    for x in (l2 or {}).get("docs", {}).values():
        for p in x["pages"]:
            for b in p.get("blocks", []):
                for tp in b["topics"]:
                    members.setdefault(tp["id"], []).append(b["summary"])
    n = cfg.get("reorganize_samples", 5)
    text = "\n\n".join(f"{tid} · {x['name']}：{x['description']}（{len(members[tid])} 個區塊）\n"
                       + "\n".join(f"  - {s}" for s in members[tid][:n]) for tid, x in active(t).items())
    out = _json(client.chat(prompt(cfg, "reorganize", topics=text or "（無）", rejected="、".join(rejected_names(t)) or "（無）")))
    return [{k: v for k, v in p.items()} for p in out["proposals"] if isinstance(p, dict) and _valid_reorg(t, p)]


def consolidate(t, cfg, client) -> bool:
    """各頁平行歸類會產生同義的 add 提議（例如「文獻資訊」「文件來源」）→ 一次呼叫分組合併。
    每個提議要恰好在一組；不符合就不合併（保留原提議）。回傳是否有合併。"""
    adds = [p for p in t["proposals"] if p["action"] == "add"]
    if len(adds) < 2:
        return False
    text = "\n".join(f"{p['id']} · {p['name']}：{p.get('description', '')}" for p in adds)
    try:
        groups = _json(client.chat(prompt(cfg, "consolidate", topics=_topics_text(t), proposals=text)))["groups"]
        members = [m for g in groups for m in g["members"]]
        if sorted(members) != sorted(p["id"] for p in adds) or not all(g.get("name") for g in groups):
            raise ValueError("分組沒有恰好涵蓋每個提議")
    except (ValueError, KeyError, TypeError) as e:
        print(f"WARNING: 提議合併失敗，保留原提議：{e}", file=sys.stderr)
        return False
    by = {p["id"]: p for p in adds}
    changed = False
    for g in groups:
        if len(g["members"]) < 2:
            continue
        ms = [by[m] for m in g["members"]]
        for m in ms:
            t["proposals"].remove(m)
        t["proposals"].append({"id": f"p{t['next_proposal']}", "action": "add", "name": g["name"],
                               "description": g.get("description", ""), "merged_from": [m["id"] for m in ms],
                               "reason": next((m["reason"] for m in ms if m.get("reason")), ""),
                               "blocks": [b for m in ms for b in m.get("blocks", [])]})
        t["next_proposal"] += 1
        changed = True
    return changed


def client_from_env(cfg):
    model = os.getenv("CLUSTER_MODEL") or os.getenv("DENSIFY_MODEL")
    if not model:
        raise RuntimeError("沒有設定 CLUSTER_MODEL 或 DENSIFY_MODEL")
    return Client(model, cfg.get("max_tokens"), float(os.getenv("DENSIFY_TIMEOUT", 600)))


def run(root: Path, cfg: dict, client=None, refresh=False, seed: Path = Path("topics.yaml")) -> tuple[dict, dict]:
    """compute + save。"""
    t, l2 = compute(root, cfg, client, refresh, seed)
    save(root, t, l2)
    return t, l2


def save(root: Path, t: dict, l2: dict):
    _write(root / "L2_topics.json", t)
    _write(root / "L2_assign.json", l2)
    (root / "l2.html").write_text(render_html(t, l2))


def compute(root: Path, cfg: dict, client=None, refresh=False, seed: Path = Path("topics.yaml")) -> tuple[dict, dict]:
    """清單空 → 擬草案（只產生提議）；有清單 → 歸類。不寫檔（服務要先確認期間清單沒被改版）。"""
    client = client or client_from_env(cfg)
    t = load_topics(root, seed)
    pages, skipped = corpus_inputs(root)
    prev = None if refresh else _read(root / "L2_assign.json")
    l2 = {"model": client.model, "topics_version": t["version"], "skipped": skipped, "docs": {}}
    if not active(t):
        if not t["proposals"]:
            add_proposals(t, draft(pages, t, cfg, client))
    else:
        before = {p["id"] for p in t["proposals"]}
        for r in assign(pages, t, cfg, prev, client):
            add_proposals(t, r.pop("proposals", []))
            src = next(p for p in pages if p["doc"] == r["doc"])
            l2["docs"].setdefault(r.pop("doc"), {"name": src["name"], "release": src["release"], "pages": []})["pages"].append(r)
        if {p["id"] for p in t["proposals"]} - before:  # 這次有新提議才合併
            consolidate(t, cfg, client)
        if errs := [(d, p["page_no"]) for d, x in l2["docs"].items() for p in x["pages"] if "error" in p]:
            print(f"WARNING: {len(errs)} 頁歸類失敗：{errs}", file=sys.stderr)
    return t, l2


def summary(t, l2) -> dict:
    blocks = [b for x in l2["docs"].values() for p in x["pages"] for b in p.get("blocks", [])]
    pages = [p for x in l2["docs"].values() for p in x["pages"]]
    return {"version": t["version"], "topics": len(active(t)), "proposals": len(t["proposals"]), "docs": len(l2["docs"]),
            "skipped": len(l2["skipped"]), "blocks": len(blocks), "unassigned": sum(not b["topics"] for b in blocks),
            "warnings": sum(len(p.get("warnings", [])) for p in pages), "errors": sum("error" in p for p in pages)}


# ---------- 主題頁 ----------

def _prop_html(p, t) -> str:
    names = {x["id"]: x["name"] for x in t["topics"]}
    a = p["action"]
    what = {"add": lambda: f"新增主題「{escape(p['name'])}」：{escape(p.get('description', ''))}"
                           + (f"（{len(p['blocks'])} 個區塊待歸入）" if p.get("blocks") else ""),
            "merge": lambda: "合併：" + "、".join(escape(names.get(f, f)) for f in p["from"]) + f" → {escape(names.get(p['into'], p['into']))}",
            "split": lambda: f"拆分「{escape(names.get(p['topic'], p['topic']))}」→ " + "、".join(escape(s["name"]) for s in p["into"]),
            "rename": lambda: f"改名「{escape(names.get(p['topic'], p['topic']))}」→「{escape(p['name'])}」",
            "retire": lambda: f"停用「{escape(names.get(p['topic'], p['topic']))}」"}[a]()
    return (f'<li><b>{p["id"]}</b> {what}<br><small>{escape(p.get("reason", ""))}</small><br>'
            + (f'<small>（合併自 {"、".join(p["merged_from"])}）</small><br>' if p.get("merged_from") else "")
            + f'<button data-act="approve" data-id="{p["id"]}">核准</button> <button data-act="reject" data-id="{p["id"]}">駁回</button></li>')


def _block_html(doc, x, page, b) -> str:
    facts = "".join(f"<li>{escape(f['fact'])}</li>" for f in b["facts"])
    return (f'<div class="blk"><div class="src"><a href="{escape(doc)}/l1.html">{escape(x["name"])}</a> · 第 {page["page_no"]} 頁 · '
            f'{escape(b["block"])}</div><div>{escape(b["summary"])}</div><ul>{facts}</ul></div>')


def render_html(t, l2) -> str:
    rows = [(d, x, p, b) for d, x in l2["docs"].items() for p in x["pages"] for b in p.get("blocks", [])]
    s = summary(t, l2)
    parts = [f"<h1>L2 主題</h1><p class='muted'>主題清單 v{t['version']} · {s['topics']} 個主題 · {s['docs']} 份文件、"
             f"{s['blocks']} 個區塊 · 未歸類 {s['unassigned']} · 警告 {s['warnings']} · 失敗頁 {s['errors']}"
             + (f" · 略過 {s['skipped']} 份（最新定稿沒有 L1）" if s["skipped"] else "") + "</p>"]
    if any(p.get("topics_version") != t["version"] for _, _, p, _ in rows):
        parts.append("<p class='warn'>主題清單已改版，部分歸類尚未更新（背景重新歸類中，或請重新執行 cluster.py）。</p>")
    parts.append(f"<h2>待核准的提議（{len(t['proposals'])}）</h2><ul class='props'>"
                 + "".join(_prop_html(p, t) for p in t["proposals"]) + "</ul>"
                 + "<button data-act='reorganize'>請 LLM 提出整理建議</button>")
    for tid, x in active(t).items():
        prim = [_block_html(*r) for r in rows if any(tp["id"] == tid and tp["role"] == "primary" for tp in r[3]["topics"])]
        sec = [_block_html(*r) for r in rows if any(tp["id"] == tid and tp["role"] == "secondary" for tp in r[3]["topics"])]
        parts.append(f"<h2>{escape(x['name'])} <small>{tid} · 主要 {len(prim)} · 次要 {len(sec)}</small></h2>"
                     f"<p class='muted'>{escape(x['description'])}</p>" + "".join(prim)
                     + (f"<h3>次要歸類</h3>{''.join(sec)}" if sec else ""))
    if un := [_block_html(*r) for r in rows if not r[3]["topics"]]:
        parts.append(f"<h2>未歸類（{len(un)}）</h2>" + "".join(un))
    return f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>L2 主題</title>
<style>
:root {{ --bg:#F6F5F1; --card:#FFFFFF; --ink:#1B2433; --muted:#667085; --line:#DEDBD2; --accent:#D9692B; --warn:#B45309; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#141922; --card:#1D2430; --ink:#E6EAF0; --muted:#98A2B3; --line:#2E3746;
         --accent:#F0904F; --warn:#F2B35A; }} }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.7 "PingFang TC","Noto Sans TC","Microsoft JhengHei",sans-serif; }}
main {{ max-width:960px; margin:0 auto; padding:16px 16px 64px; }} a {{ color:var(--accent); }}
h1 {{ font-size:22px; }} h2 {{ font-size:19px; margin-top:32px; padding-top:12px; border-top:1px solid var(--line); }}
h2 small, .muted, .src {{ color:var(--muted); font-size:13px; font-weight:normal; }} .warn {{ color:var(--warn); }}
.blk, .props li {{ background:var(--card); border:1px solid var(--line); border-radius:8px; padding:8px 12px; margin:8px 0; overflow-wrap:anywhere; }}
.props {{ list-style:none; padding:0; }} .blk ul {{ margin:4px 0; padding-left:20px; font-size:14px; }}
button {{ font:inherit; font-size:13px; padding:2px 10px; margin-top:4px; cursor:pointer; }}
</style></head><body><main>
<nav><a href="/">← 回首頁</a></nav>
{''.join(parts)}
</main>
<script>
const VERSION = {t['version']};
document.addEventListener('click', async e => {{
  const b = e.target.closest('button[data-act]');
  if (!b) return;
  b.disabled = true;
  const r = await fetch('/api/topics', {{method: 'POST', headers: {{'Content-Type': 'application/json'}},
    body: JSON.stringify({{version: VERSION, action: b.dataset.act, id: b.dataset.id}})}}).catch(() => null);
  if (r && r.ok) {{ alert(b.dataset.act === 'reorganize' ? '已排入，完成後重新整理頁面' : '已更新，背景重新歸類中'); location.reload(); }}
  else {{ alert(r && r.status === 409 ? '主題清單已被其他人改過，請重新整理' : '失敗：' + (r ? await r.text() : '連不到服務（CLI 產生的頁面請改用 cluster.py --approve）')); b.disabled = false; }}
}});
</script></body></html>"""


# ---------- 自我檢查 ----------

class _Fake:
    """assign：每個區塊歸到第一個主題；摘要含「成本」且沒有成本主題時提議新主題。bad=True 時第一次漏一個區塊並用 t99。"""
    model = "fake"

    def __init__(self, bad=False):
        self.bad, self.calls = bad, 0

    def chat(self, p):
        self.calls += 1
        if "請擬一份主題清單" in p:
            return json.dumps({"proposals": [{"name": "良率", "description": "y", "reason": "r"}]})
        if "分頁各自產生" in p:
            ids = [ln.split(" · ")[0] for ln in p.split("# 新增主題提議")[1].split("# 規則")[0].splitlines()[1:] if " · " in ln]
            return json.dumps({"groups": [{"name": "合併後", "description": "d", "members": ids}]})
        if "主題整理員" in p:
            return json.dumps({"proposals": [{"action": "merge", "from": ["t2"], "into": "t1", "reason": "r"},
                                             {"action": "merge", "from": ["t99"], "into": "t1", "reason": "壞的"}]})
        tl = [ln for ln in p.split("# 現有主題\n")[1].split("\n\n")[0].splitlines() if " · " in ln]
        topics = [ln.split(" · ")[0] for ln in tl]
        cost = next((ln.split(" · ")[0] for ln in tl if "成本" in ln), None)
        has_cost = cost is not None
        blocks = [(ln[1:ln.index("]")], ln) for ln in p.split("# 規則")[0].splitlines() if ln.startswith("[p")]
        out, props = [], []
        for bid, ln in blocks:
            if "成本" in ln and not has_cost:
                out.append({"block": bid, "topics": []})
                props.append(bid)
            elif "成本" in ln:
                out.append({"block": bid, "topics": [{"id": cost, "role": "primary"}]})
            else:
                out.append({"block": bid, "topics": [{"id": topics[0], "role": "primary"}]})
        first = self.bad and "上一次的輸出" not in p
        if first:
            out = out[:-1]
            out[0]["topics"].append({"id": "t99", "role": "secondary"}) if out else None
        return "```json\n" + json.dumps({"assign": out, "proposals": [{"name": "建廠成本", "description": "c", "blocks": props}] if props else []},
                                        ensure_ascii=False) + "\n```"


def _mkdoc(root, doc, rels):
    """rels：[(版本, L1 或 None)]"""
    for v, l1 in rels:
        r = root / doc / "releases" / f"v{v}"
        r.mkdir(parents=True)
        _write(r / "manifest.json", {"version": v, "source": {"name": f"{doc}.pptx"}})
        _write(r / "L0_pages.json", {"slides": [{"page_no": 1, "title": "總覽"}, {"page_no": 2, "title": "成本"}]})
        if l1:
            _write(r / "L1_facts.json", l1)


def _l1(*pages):
    return {"model": "fake", "pages": [{"page_no": n, "blocks": [{"id": f"p{n}-k{i}", "summary": s, "facts": [{"id": f"p{n}-f{i}", "fact": s}]}
                                                                 for i, s in enumerate(ss, start=1)]} for n, ss in pages]}


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from dotenv import load_dotenv

        load_dotenv()
        ap = argparse.ArgumentParser()
        ap.add_argument("root", type=Path)
        ap.add_argument("--config", default="cluster.yaml")
        ap.add_argument("--approve", nargs="*", default=[])
        ap.add_argument("--reject", nargs="*", default=[])
        ap.add_argument("--reorganize", action="store_true")
        ap.add_argument("--refresh", action="store_true", help="忽略快取全部重新歸類")
        a = ap.parse_args()
        cfg = load_config(a.config)
        if a.approve or a.reject or a.reorganize:
            t = load_topics(a.root)
            for pid in a.approve:
                apply_proposal(t, pid, True)
            for pid in a.reject:
                apply_proposal(t, pid, False)
            if a.reorganize:
                add_proposals(t, reorganize(t, _read(a.root / "L2_assign.json"), cfg, client_from_env(cfg)))
            _write(a.root / "L2_topics.json", t)
        t, l2 = run(a.root, cfg, refresh=a.refresh)
        print(f"wrote {a.root}/L2_topics.json、L2_assign.json、l2.html  {summary(t, l2)}")
        for p in t["proposals"]:
            print(f"  提議 {p['id']} {p['action']} {p.get('name') or p.get('topic') or p.get('from')}：{p.get('reason', '')}")
        sys.exit()

    import shutil
    import tempfile

    cfg = load_config()
    root, none = Path(tempfile.mkdtemp()), Path("/nonexistent/topics.yaml")
    _mkdoc(root, "a", [(1, None), (2, _l1((1, ["N3 良率 92.5%", "缺陷密度下降"]), (2, ["建廠成本逐年上升"])))])
    _mkdoc(root, "b", [(1, _l1((1, ["x"]))), (2, None)])  # 最新定稿沒有 L1 → 略過
    pages, skipped = corpus_inputs(root)
    assert skipped == ["b"] and {p["release"] for p in pages} == {"v2"} and pages[0]["title"] == "總覽"

    # 沒有種子清單 → 擬草案、不歸類；核准後歸類
    fake = _Fake()
    t, l2 = run(root, cfg, fake, seed=none)
    assert t["version"] == 0 and [p["name"] for p in t["proposals"]] == ["良率"] and l2["docs"] == {}
    run(root, cfg, fake, seed=none)
    assert len(load_topics(root)["proposals"]) == 1  # 草案還沒核准不重擬
    t = load_topics(root)
    apply_proposal(t, "p1", True)
    assert t["version"] == 1 and active(t)["t1"]["name"] == "良率" and t["history"][-1]["action"] == "approve"
    _write(root / "L2_topics.json", t)
    t, l2 = run(root, cfg, fake, seed=none)
    a = l2["docs"]["a"]
    assert a["release"] == "v2" and a["pages"][0]["blocks"][0]["topics"] == [{"id": "t1", "role": "primary"}]
    cost = a["pages"][1]["blocks"][0]
    assert cost["topics"] == [] and t["proposals"][0]["name"] == "建廠成本"  # 找不到主題 → add 提議
    assert t["proposals"][0]["blocks"] == [{"doc": "a", "block": "p2-k1"}] and summary(t, l2)["unassigned"] == 1
    assert "建廠成本" in (root / "l2.html").read_text() and 'data-act="approve"' in (root / "l2.html").read_text()

    # 快取：沒變不重打；新文件只跑新頁
    calls = fake.calls
    run(root, cfg, fake, seed=none)
    assert fake.calls == calls and len(load_topics(root)["proposals"]) == 1  # 同名提議不重複
    _mkdoc(root, "c", [(1, _l1((1, ["良率改善"])))])
    run(root, cfg, fake, seed=none)
    assert fake.calls == calls + 1

    # 核准 → 改版 → 全部重跑，原本未歸類的區塊歸入新主題
    t = load_topics(root)
    apply_proposal(t, t["proposals"][0]["id"], True)
    _write(root / "L2_topics.json", t)
    calls = fake.calls
    t, l2 = run(root, cfg, fake, seed=none)
    assert fake.calls == calls + 3 and l2["docs"]["a"]["pages"][1]["blocks"][0]["topics"] == [{"id": "t2", "role": "primary"}]
    assert all(p["topics_version"] == t["version"] for x in l2["docs"].values() for p in x["pages"])

    # 同義提議合併：分組恰好涵蓋才合併，blocks 合在一起
    t = load_topics(root)
    add_proposals(t, [{"action": "add", "name": "文獻資訊", "reason": "r1", "blocks": [{"doc": "a", "block": "x"}]},
                      {"action": "add", "name": "文件來源", "reason": "r2", "blocks": [{"doc": "b", "block": "y"}]}])
    assert consolidate(t, cfg, fake) and [p["name"] for p in t["proposals"]] == ["合併後"]
    assert len(t["proposals"][0]["blocks"]) == 2 and len(t["proposals"][0]["merged_from"]) == 2
    class _Bad:
        model = "bad"
        def chat(self, p):
            return '{"groups": [{"name": "x", "members": ["p1"]}]}'
    add_proposals(t, [{"action": "add", "name": "封裝", "blocks": []}])
    assert not consolidate(t, cfg, _Bad()) and len(t["proposals"]) == 2  # 分組不完整 → 不合併

    # 驗證：漏區塊 + 不存在的主題 → 重試後通過
    bad = _Fake(bad=True)
    t, l2 = run(root, cfg, bad, refresh=True, seed=none)
    assert bad.calls == 6 and all(p["warnings"] == [] for x in l2["docs"].values() for p in x["pages"])
    # 直接測 check：移除不合法的部分
    page = {"blocks": [{"block": "p1-k1"}, {"block": "p1-k2"}, {"block": "p1-k3"}]}
    out = {"assign": [{"block": "p1-k1", "topics": [{"id": "t1", "role": "secondary"}, {"id": "t99"}, {"id": "t2"}, {"id": "t1"}]},
                      {"block": "p1-k1", "topics": []}, {"block": "p1-k2", "topics": []}],
           "proposals": [{"name": "良率", "blocks": ["p1-k2"]}]}
    probs = {p["type"] for p in check(page, out, t)}
    assert probs == {"unknown_topic", "bad_primary", "duplicate_topic_name", "unassigned_without_proposal", "missing_block"}
    assert out["assign"][0]["topics"] == [{"id": "t1", "role": "primary"}, {"id": "t2", "role": "secondary"}]
    assert [a["block"] for a in out["assign"]] == ["p1-k1", "p1-k2", "p1-k3"] and out["proposals"] == []

    # 提議：駁回也改版且名稱寫進提示詞；merge / split / rename / retire；id 不重用；整理只產生合法提議
    v = t["version"]
    add_proposals(t, [{"action": "add", "name": "封裝", "description": "", "reason": "", "blocks": []}])
    apply_proposal(t, t["proposals"][-1]["id"], False)
    assert t["version"] == v + 1 and rejected_names(t) == ["封裝"] and not t["proposals"]
    assert "封裝" in prompt(cfg, "assign", topics="", rejected="、".join(rejected_names(t)), doc="", page_title="", blocks="")
    props = reorganize(t, l2, cfg, fake)
    assert [p["from"] for p in props] == [["t2"]]  # t99 的被丟掉
    add_proposals(t, props)
    apply_proposal(t, t["proposals"][-1]["id"], True)
    assert active(t).keys() == {"t1"} and next(x for x in t["topics"] if x["id"] == "t2")["merged_into"] == "t1"
    add_proposals(t, [{"action": "split", "topic": "t1", "into": [{"name": "良率"}, {"name": "缺陷"}], "reason": ""}])
    apply_proposal(t, t["proposals"][-1]["id"], True)
    assert set(active(t)) == {"t3", "t4"} and next(x for x in t["topics"] if x["id"] == "t1")["split_into"] == ["t3", "t4"]
    add_proposals(t, [{"action": "rename", "topic": "t4", "name": "缺陷密度", "reason": ""}])
    apply_proposal(t, t["proposals"][-1]["id"], True)
    add_proposals(t, [{"action": "retire", "topic": "t3", "reason": ""}])
    apply_proposal(t, t["proposals"][-1]["id"], True)
    assert {x["id"]: x["name"] for x in active(t).values()} == {"t4": "缺陷密度"}

    # 種子清單 → version 1、不產生提議
    seed = root / "seed.yaml"
    seed.write_text("- name: 良率\n  description: y\n- name: 成本\n")
    root2 = root / "corpus2"
    root2.mkdir()
    t2 = load_topics(root2, seed)
    assert t2["version"] == 1 and [x["id"] for x in t2["topics"]] == ["t1", "t2"] and not t2["proposals"]
    try:
        bad_cfg = root / "bad.yaml"
        bad_cfg.write_text(Path("cluster.yaml").read_text().replace("{page_title}", "{slide_title}"))
        load_config(bad_cfg)
        raise AssertionError("應該報錯")
    except ValueError as e:
        assert "slide_title" in str(e)
    shutil.rmtree(root)
    print("ok")
