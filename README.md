# TripMind：多代理人旅遊規劃助手

## 簡介

TripMind 是一個由多個 LLM Agent 分工合作的旅遊規劃系統。使用者只要用一句話或填一張表單，說明想去哪裡、幾天、幾個人、預算多少、怎麼去、喜歡什麼，系統就會自動查天氣、找真實存在的景點餐廳與飯店、排出每天的路線、算出每人預算，最後產出一份可以直接照著走的逐日行程。

行程排好後，系統不會直接交差：**審核 Agent** 會檢查有沒有排進公休的店、雨天是否排了太多戶外景點、回程會不會來不及、有沒有超出預算，有問題就帶著原因退回，由協調者調整限制後重新排程（最多 3 輪）。使用者也可以像聊天一樣修改行程（「第一天晚餐想吃牛肉麵」）或提問（「第二天早餐幾點？」）。

**使用情境範例**

> 輸入：「12 月中想跟朋友去台南兩天一夜，從台北搭高鐵，預算一人 5000，喜歡小吃跟古蹟，不想太趕。」
>
> 輸出：逐日時間軸（每站的營業時間、停留時間、費用、與上一站的移動時間）、標好編號的地圖、每人預算明細（高鐵、住宿、餐飲、門票、市區交通）、當天天氣、雨天備案，以及完整的 Agent 執行紀錄。

**運作流程**

1. **解析需求**：從表單或文字取得目的地、日期、人數、預算、交通方式與偏好，缺資訊會追問。
2. **查資料**：天氣（中央氣象署）與地點、飯店（Google Places）並行查詢，只收錄工具查得到的真實地點。
3. **排程**：依距離排序、檢查營業時間，並用 Google Routes 計算移動時間。
4. **算預算**：依交通方式分項計算，估算值會標示，查不到的標「未知」。
5. **審核**：通過才輸出；不通過就退回調整後重排。
6. **多輪對話**：行程排好後可繼續修改與提問，只重排受影響的那一天。

### 解決什麼問題
單純問聊天機器人，行程容易有編造的店家、排進沒營業的時段、忽略預算。TripMind 的作法是：**LLM 只負責理解與判斷，事實一律來自工具**（Google Maps、中央氣象署），再由審核 Agent 把關。

### 主要功能
| 功能 | 說明 |
| --- | --- |
| 條件表單／一句話輸入 | 目的地、日期、人數、每人預算（滑桿）、交通方式、偏好；缺資訊會追問 |
| 天氣預報 | 中央氣象署未來一週預報；降雨機率 ≥ 60% 視為雨天，排程優先室內 |
| 真實地點與路線 | Google Places 找景點、餐廳；Routes 算移動時間；每站可展開看營業時間、評分，並可連到 Google 地圖 |
| AI 選飯店並標價 | 從真實飯店中由 LLM 依預算挑一間並估房價；超支時降級到備選飯店 |
| 誠實的預算 | 依交通方式計算城際交通、住宿、餐飲、門票、市區交通；估算值會標示，查不到的標「未知」不當成 0 |
| 審核與退回 | 七種規則（公休、時間重疊、雨天戶外、太趕、太晚返程、地點太少、超支），不通過就調整限制後重排 |
| 多輪修改與問答 | 直接說「第一天晚餐想吃牛肉麵」，只重排受影響的那一天；也能問「第二天早餐幾點？」 |
| 匯出 | 分享用 HTML、Markdown、完整行程 PDF、每天各一份 PDF |

### 架構與技術
- **流程**：LangGraph 狀態圖 `parse → (weather ‖ places+hotel) → validate → schedule → budget → critic ⟲ feedback`。
- **Agent 與工具**：協調者 Planner、天氣、景點美食、住宿、交通排程、預算、審核；工具有 `get_weather`、`search_places`、`search_hotels`、`get_travel_time`、`calc_budget`、`check_rules`。
- **LLM**：Gemini（已實測）；程式也支援 Anthropic、OpenAI（依官方格式撰寫，**尚未實測**），依有設定的 API key 自動選用。
- **前端**：Streamlit ＋ Folium。**外部資料**：Google Places／Routes API、中央氣象署開放資料。
- 所有 HTTP 呼叫皆用標準函式庫，不依賴各家 SDK。

```
TripMind/
├── app.py                  Streamlit 前端
├── main.py                 命令列介面（含多輪修改 -i）
├── tripmind/
│   ├── pipeline.py         LangGraph 流程
│   ├── agents/             planner / weather / places / hotel / scheduler / budget / critic / revision
│   ├── tools/              weather / places / travel / budget / rules
│   ├── llm.py              Gemini / Anthropic / OpenAI：文字、JSON、Tool Calling
│   ├── ui.py  pdf.py  export.py
│   └── data/tainan.json    離線示範資料（約 20 個台南地點）
├── tests/                  44 個單元與整合測試（離線執行，不打任何 API）
└── docs/                   架構圖、設計筆記
```

## 部署

### 需求
開發環境為 Python 3.14；建議 3.11 以上。

### 本機執行
```bash
git clone https://github.com/circleO-O/TripMind.git
cd TripMind
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # 視需要填入 API key（見下表）
streamlit run app.py          # 開啟 http://localhost:8501（網址加 ?demo=1 會載入範例）
```
其他用法：
```bash
python main.py "12 月中想跟朋友去台南兩天一夜，從台北搭高鐵，預算一人 5000，喜歡小吃跟古蹟。" -i
python -m unittest discover -s tests      # 跑測試
```

### API key
全部選填。**不設任何 key 也能跑完整流程**（離線示範模式：模擬天氣、內建台南資料、規則式解析），要啟用真實服務再填：

| 變數 | 用途 | 取得 |
| --- | --- | --- |
| `GEMINI_API_KEY`（或 `ANTHROPIC_API_KEY`／`OPENAI_API_KEY`，依序擇一） | Tool Calling、需求解析、選飯店、估價、多輪修改 | Google AI Studio 等 |
| `CWA_API_KEY` | 中央氣象署未來一週預報 | https://opendata.cwa.gov.tw/ |
| `GOOGLE_MAPS_API_KEY` | Places API (New) 找地點、Routes API 算路程；有了才能查**任意城市** | Google Cloud 需啟用 Places API (New) 與 Routes API |

畫面左側欄會標示每個資料來源目前是真實或模擬。`.env` 已被 `.gitignore` 排除，**請勿把 key 提交到倉庫**。

### 部署到 Streamlit Community Cloud（免費）
1. 把專案推到 GitHub（`.env` 不要提交）。
2. 到 https://share.streamlit.io 以 GitHub 帳號登入，按 **Create app**。
3. 選倉庫與分支，**Main file path** 填 `app.py`。
4. 在 **Advanced settings** 選 Python 版本（建議 3.11 或 3.12），並在 **Secrets** 貼上：
   ```toml
   GEMINI_API_KEY = "..."
   CWA_API_KEY = "..."
   GOOGLE_MAPS_API_KEY = "..."
   ```
   程式透過環境變數讀取 key；Streamlit Cloud 會把最上層的 Secrets 設為環境變數（部署後請看左側欄的資料來源，確認顯示為「真實」而非「模擬」）。
5. 按 **Deploy**，等它安裝 `requirements.txt` 後即可使用。

注意事項：
- 公開的 app 任何人都能使用，會消耗你的 Gemini 與 Google 額度；請在 Google Cloud 設定預算警示或用量上限。Routes API 額度用完時，系統會自動改用距離估算並在 Agent 紀錄標明。
- 免費方案的私有 app 數量有限制；要讓他人直接開啟，通常需設為公開。
- 閒置一段時間後 app 可能休眠，重新開啟需稍等。
- 課程結束後請刪除 app，並停用或更換所有 API key。

### 已知限制（摘要）
房價、部分門票與餐費為估算值；離線資料只有台南（超過 3 天會排不滿）；氣象署預報只涵蓋約 7 天；Anthropic／OpenAI 路徑未實測。完整說明見 [`docs/design-notes.md`](docs/design-notes.md)。
