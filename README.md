# TripMind：多代理人旅遊規劃助手

> 繳交標題：**（學號）（系級）（姓名） 多代理人旅遊規劃助手 TripMind**
> 提案原文：[`期末專案發想：多代理人旅遊規劃助手.md`](期末專案發想：多代理人旅遊規劃助手.md)　架構圖與設計系統：[`docs/architecture.md`](docs/architecture.md)

使用者用一句話描述需求，6 個專職 Agent 分工：查天氣、找真實地點、排路線、算預算，最後由「審核 Agent」檢查，不合理就帶著原因退回重排（最多 3 輪），通過後才輸出逐日行程。

## 與提案的對應

| 提案要求 | 實作 | 位置 |
| --- | --- | --- |
| Python | ✓ | — |
| LLM + Function / Tool Calling + JSON 結構化輸出 | 天氣、景點兩個 Agent 由 LLM 透過 **Tool Calling** 決定如何呼叫工具；需求解析用原生 **JSON mode**。支援 Gemini（已實測）、Claude、OpenAI（後兩者依官方格式撰寫，**未實測**） | `llm.py`、`agents/weather_agent.py`、`agents/places_agent.py` |
| LangGraph（節點、平行、條件分支、退回迴圈） | ✓ `parse → (weather ‖ places) → schedule → budget → critic ⟲ feedback`，多輪修改從 `schedule` 進入 | `pipeline.py` |
| 6 個 Agent、各自專屬工具 | ✓ | `agents/`、`tools/` |
| 氣象署 API / Google Places / Google 路線 API | ✓ 皆已用真實 key 實測 | `tools/` |
| Streamlit + Folium：聊天框、行程卡片、地圖標記、Agent 執行紀錄 | ✓ | `app.py`、`tripmind/ui.py` |
| 行程匯出、下載、分享 | Markdown + 可分享的單檔 HTML | `export.py` |
| 多輪修改只重排受影響部分 | ✓ | `pipeline.revise_trip` |
| FastAPI（可選） | 未做 | — |
| GitHub | 尚未 `git init`（見待辦） | — |

## 預算怎麼算（請知道哪些是估的）

| 項目 | 來源 | 可信度 |
| --- | --- | --- |
| 城際交通 | 依你說的**交通方式**：高鐵／火車／客運有票價；自駕、騎車不計票價（油資過路費停車費**未計入**，備註會寫）；人在當地沒有這項。**沒說怎麼去、或搭大眾運輸卻沒說出發地，系統會先追問** | 票價為估算值：高鐵以內建表（台北→台南 1,350）或距離粗估；火車約高鐵 55%、客運約 35%，皆未計折扣 |
| 住宿 | 有 Google＋LLM：從真實飯店中由 LLM 挑一間並估平日雙人房價；否則依等級估價（舒適 3200／標準 2000／平價 1200 每間每晚） | LLM 估價，非訂房價 |
| 餐飲 | Google 價位等級；沒有時粗估（小吃/咖啡 160、其他 200） | 粗估 |
| 景點門票 | 離線資料有概略票價；Google 查不到票價時，**請 Gemini（或其他 LLM）估成人票價**，免費回 0、沒把握回 null（不猜） | LLM 估算；畫面只顯示價格，預算卡有一行「部分價格為估算」備註；null 的景點標「票價未知」並在備註列出，不當成 0 |
| 市區交通 | 計程車費公式（85＋26/km）分攤；自駕不計 | 粗估 |

## 快速開始

```bash
cd TripMind
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py                 # 網頁介面：首頁右側表單填條件，或用一句話描述（網址加 ?demo=1 會自動載入範例）
python main.py "12 月中想跟朋友去台南兩天一夜，從台北搭高鐵，預算一人 5000，喜歡小吃跟古蹟，不想太趕。" -i
python -m unittest discover -s tests # 17 個測試（一律走離線模式，不打任何 API）
```

**不設任何 key 也能跑完整流程**（離線示範模式：模擬天氣、內建台南資料、規則式解析）。複製 `.env.example` 成 `.env` 填入即可啟用真實服務：

| 變數 | 效果 |
| --- | --- |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY`（依序擇一） | Tool Calling、需求解析、行程摘要；失敗或沒設時自動退回規則式 |
| `CWA_API_KEY` | 中央氣象署未來一週預報（每個城市取市中心一個行政區） |
| `GOOGLE_MAPS_API_KEY` | Places API (New) 找景點餐廳、Routes API 算移動時間，並**解鎖任意城市** |

畫面左側欄會即時標示各資料來源是「真實」還是「模擬」。

## 專案結構

```
TripMind/
├── app.py                  Streamlit 前端
├── main.py                 CLI（含多輪修改 -i）
├── .streamlit/config.toml  主題色
├── tripmind/
│   ├── pipeline.py         LangGraph 流程
│   ├── state.py            共用行程狀態
│   ├── ui.py               前端設計系統（CSS + HTML 元件，也用於分享頁）
│   ├── llm.py              Anthropic / OpenAI / Gemini：文字、JSON、Tool Calling
│   ├── agents/             planner / weather / places / scheduler / budget / critic
│   ├── tools/              get_weather / search_places / get_travel_time / calc_budget / check_rules
│   ├── data/tainan.json    離線示範資料
│   └── export.py           Markdown / HTML 匯出
├── tests/test_tripmind.py
└── docs/architecture.md
```

## 設計取捨與已知限制

- **哪些地方用 LLM、哪些不用**：天氣與景點查詢由 LLM 決定怎麼呼叫工具（可從 Agent 紀錄看到每次 `🔧 tool call`）；排程順序、預算加總、規則審核刻意用確定性程式，因為算術與「是否營業」不該交給會幻覺的模型。工具的 `area` 參數固定為使用者目的地，模型改不了。
- **平行**：提案圖畫四個 Agent 平行，實作只有天氣與景點平行，排程與預算因資料相依必須循序。
- **LLM 工具呼叫偶爾失敗**：曾在一次執行中遇到間歇性 HTTP 錯誤，已加入退避重試（429/5xx），並在失敗時退回直接呼叫工具，行程不受影響；連跑 4 次未再失敗，但樣本小，不保證。
- **Google Routes API 配額**：曾遇到每日配額用完（429 per day）。現在會立刻改用距離估算，並在 Agent 紀錄標明「Routes API 0 次、估算 N 次」；估算的移動時間比實際略粗。
- **氣象署只涵蓋未來一週**，超出範圍的日期用模擬資料並在紀錄標明；每個城市只取一個代表行政區。
- **離線資料只有台南**，座標／營業時間／價格為概略值。有 Google key 時任何城市皆可嘗試：車站、高鐵站用搜尋取得（距離城市車站 > 35 km 視為沒有高鐵）；**住宿由住宿 Agent 從 Google 查到的真實飯店挑一間、房價為 LLM 估算（超支時降級到較便宜的備選飯店）；沒有 LLM 或查不到飯店時，退回車站周邊的等級估價**（舒適 3200／標準 2000／平價 1200 每間每晚）；高鐵票價用直線距離粗估。
- **Google 資料品質**：已過濾歇業、住宿、評論數 < 20、店名含「營業時間」雜訊者；沒有營業時間資料的店家用預設時段。備註欄多為地址（Google 沒提供簡介時）。
- **對話式修改與問答**（`agents/revision_agent.py`）：有 LLM 時，把「目前行程＋天氣＋預算＋尚未使用的候選地點＋最近對話」交給 LLM 理解，所以能回答問題（「第二天早餐幾點？」「一個人大概多少錢？」）、聽懂口語與指代（「那改成火鍋好了」）。LLM **只回結構化指令**（改哪天哪餐、想要什麼關鍵字），不能直接寫行程；搜尋真實地點、營業時間檢查、重排、審核仍由程式做，避免它編造店家。沒有 LLM 時退回規則式解析（支援「第一天晚餐想吃牛排」「第二天下午換成咖啡廳」這類句型）。
- **修改的副作用**：重排是以「整天」為單位，且路線用最近鄰排序，所以改一個時段時，同一天其他停留點偶爾會跟著變動；回覆會明說「另外連動調整了…」。其他天不會動。
- **使用者明確指定的優先於省錢手段**：指定要吃牛排就不會被「每餐上限」排擠；若因此超支，回覆會直接提醒超出多少。
- **表單 vs 一句話**：首頁表單（目的地、起訖日期、人數、預算、交通、偏好）直接產生結構化需求，不經過文字解析；排好後可在側欄「調整行程條件」改條件重排，或用對話框說「第二天下午換咖啡廳」做局部修改。表單沒有「節奏」欄位。
- **天數與地點數量**：離線資料只有台南約 20 個地點，排超過 3 天會排不滿，審核會標示「候選地點不足」並把警告列在行程上方；有 Google key 就沒有這個限制。
- 預設日期：只說「12 月中」取該段的第一個週六；日期已過則排明年（皆列在畫面的「假設」）。
- 前端已用無頭 Chrome 截圖檢查桌機與手機寬度，但**未在真實手機或 Safari／Firefox 驗證**。字型從 Google Fonts 載入，離線時退回系統字型。

## 繳交前待辦
- [ ] 標題填入學號／系級／姓名
- [ ] `git init` 並確認 `.env` 沒被加入（`.gitignore` 已排除）
- [ ] 展示前確認各 API key 額度；課程結束後刪除 key
- [ ] 錄 demo：一句話 → 審核退回（超支→降級住宿）→ 通過 → 「第二天下午換咖啡廳」

- **PDF 匯出**：`tripmind/pdf.py`（reportlab）。完整行程一份、每天各一份；內附並嵌入 Noto Sans TC（SIL OFL，`tripmind/assets/fonts/`，約 12 MB）確保中文在任何裝置正常顯示。
