# 示範語料庫

`examples/` 本身就是一個 L2 的語料庫根目錄：底下每個資料夾是一份文件，L2 讀各自最新定稿（`releases/v<n>/L1_facts.json`）。

| 路徑 | 內容 |
|---|---|
| `paper/` | paper.pdf（28 頁公開講義）：L0、L1、定稿 v1（無 L1）與 v2（含 L1）。見 `paper/README.md` |
| `sample/` | sample.pptx（`make_sample.py` 產生的 9 頁測試簡報）：L0、L1、定稿 v1 |
| `L2_topics.json` | 主題清單（v11）：LLM 擬的 9 個草案主題全部核准，加上歸類時提議的「文獻書目與來源資訊」；駁回一筆「文件與版面資訊」 |
| `L2_assign.json` | 109 個區塊的歸類（主要＋最多一個次要），1 個未歸類、0 個警告 |
| `l2.html` | 主題頁（瀏覽器直接開；按鈕要在 `serve.py` 底下才能用）。上方留著 5 筆待核准提議（1 筆新增、4 筆 LLM 的整理建議）作為示範 |

重現（需要 LiteLLM）：

```bash
uv run python cluster.py examples                       # 沒有主題清單 → 擬草案
uv run python cluster.py examples --approve p1 p2 ...   # 核准 → 歸類
uv run python cluster.py examples --reorganize          # 整理建議
```

模型輸出每次略有不同，主題名稱與數量僅供參考。
