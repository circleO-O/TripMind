# TripMind 系統架構

## LangGraph 流程圖（由程式自動產生）

下圖由 `tripmind.pipeline.mermaid()` 從實際編譯的 LangGraph 輸出，虛線是條件邊。重新產生：
`python -c "from tripmind.pipeline import mermaid; print(mermaid())"`

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	parse(parse)
	weather(weather)
	places(places)
	validate(validate)
	schedule(schedule)
	budget(budget)
	critic(critic)
	feedback(feedback)
	finalize(finalize)
	__end__([<p>__end__</p>]):::last
	__start__ -.-> parse;
	__start__ -.-> schedule;
	budget --> critic;
	critic -.-> feedback;
	critic -.-> finalize;
	feedback -.-> finalize;
	feedback -.-> schedule;
	parse -.-> __end__;
	parse -.-> places;
	parse -.-> weather;
	places --> validate;
	schedule --> budget;
	validate -.-> __end__;
	validate -.-> schedule;
	weather --> validate;
	finalize --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

| 節點 | 對應 Agent（`tripmind/agents/`） | 工具（`tripmind/tools/`） | 如何呼叫工具 |
| --- | --- | --- | --- |
| parse | 協調者 Planner | 無 | LLM JSON 結構化輸出 → 規則式補強；缺城市時追問 |
| weather | 天氣 Agent | `get_weather(city, date)`：氣象署 | **LLM Tool Calling**（失敗/無 LLM 時直接呼叫） |
| places | 景點美食 Agent | `search_places(query, area)`：Google Places | **LLM Tool Calling**，區域固定為目的地、模型無法改 |
| schedule | 交通排程 Agent | `get_travel_time(a, b, mode)`：Google Routes | 演算法決定順序（最近鄰 + 營業時間） |
| budget | 預算 Agent | `calc_budget(items)` | 純 Python，不讓 LLM 做算術 |
| critic | 審核 Agent | `check_rules(itinerary)` | 確定性規則，通過與否不交給 LLM 判斷 |
| feedback | 協調者 Planner | 無 | 把退回原因轉成限制條件（見下表） |
| finalize | 協調者 Planner | 無 | 摘要（LLM）、雨天備案 |

**與提案示意圖的差異**：提案圖畫「協調者平行分派給四個 Agent」。實作中只有天氣與景點可以平行（互不依賴）；
排程需要景點結果、預算需要排程結果，所以是循序。這是資料相依造成的，不是省略。

## 共用 State（`tripmind/state.py`）
`req`（結構化需求）→ `weather` → `candidates` → `itinerary` → `budget` → `review`，
加上 `constraints`（Planner 依審核回饋調整：住宿等級、景點上限、避開清單、雨天室內日、餐費上限、使用者覆寫）與 `trace`（執行紀錄）。
LangGraph 的 graph state 只放控制資訊（輪次、只重排哪幾天），行程資料就地寫在同一份 TripState。

## 審核退回迴圈
| 審核代碼 | 觸發條件 | Planner 的調整 |
| --- | --- | --- |
| OVER_BUDGET | 每人預估 > 預算 | 住宿降一級 → 避開收費景點 → 每餐上限 250 → 200 |
| CLOSED | 排程時段不在營業時間內 | 把該地點加入避開清單 |
| RAIN_OUTDOOR | 降雨機率 ≥ 60% 卻排 2 個以上戶外景點 | 該天只排室內景點 |
| TOO_PACKED | 景點數超過節奏上限或行程跨度 > 11 小時 | 每天景點上限 −1 |
| LATE_RETURN | 抵達高鐵站時間晚於 17:15 | 縮減景點 |
| OVERLAP | 時間衝突（含移動時間） | （排程器本身避免，作為保險） |

最多退回 3 輪；仍未通過就輸出最佳版本並附警告與替代方案。

## 前端設計系統（`tripmind/ui.py`、`.streamlit/config.toml`）
「旅行手帳」風格：暖紙色底 `#F7F2E9`、墨色文字 `#23211D`、赤陶紅 `#C2512F`（主色）、深青綠 `#1F5C5A`（輔色）；
標題 Noto Serif TC、內文 Noto Sans TC。每一天有固定代表色（紅／青／芥黃／紫），地圖標記與時間軸共用。
元件：Agent 流程列、審核迴圈標籤、行程票卡、時間軸、預算堆疊條（含預算刻度）、雨天備案、Agent 執行紀錄。
同一套元件也輸出單檔的「分享用 HTML」。
