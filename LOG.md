# 開發紀錄

## 2026-12-19 階段 5 Groq 設定與操作

連線診斷發現標準 HTTP 客戶端遭網路防護層以 HTTP 403／1010 拒絕；改用 Groq 官方 Python SDK 後，已用不含個人資料的 JSON 與行程範例驗證真實 API 呼叫成功。程式不記錄上游錯誤回應或金鑰

隔離資料庫完整測試 114 項、Ruff、mypy、migration 一致性、編譯及定位 JavaScript 測試通過；後續已驗證真實 Groq API 連線及範例草稿

在本機 `.env` 設定 `GROQ_API_KEY`；可選擇設定 `GROQ_MODEL`（預設 `openai/gpt-oss-20b`）及 `GROQ_TIMEOUT_SECONDS`（預設 15 秒，範圍大於 0 且不超過 60 秒）。選用 Groq 帳號的免費模型與額度，不自動啟用付費方案；免費額度及模型供應狀態以服務商與帳號設定為準。線上伺服器需能連線 Groq，金鑰由後端讀取，不得提交到 Git

登入後由「我的行程」選擇「用文字建立草稿」，描述會傳送給 Groq；產生的草稿顯示原文，需逐欄檢查、補齊並按「儲存行程」才會保存。相對時間以解析當下的臺北日期為參考，只處理可由原文確認的部分；模糊或缺漏欄位會留空，模型失敗時可改為手動輸入

在行程結果頁可產生主播式摘要並繼續以文字詢問。問題、有限對話上下文及必要的決策證據會傳送給 Groq，請勿輸入不必要的個人資料。AI 說明可能有誤，應對照同頁原始建議、限制與來源；額度耗盡、逾時、無資料或格式、引用與數值檢查失敗時顯示原始建議

摘要會檢查引用與數值，但無法保證模型語意正確；對話保留同一決策版本的最近四輪，資料更新後不沿用舊對話

## 2026-12-19 紫外線資料來源

- 行程查詢新增氣象署一週預報來源，補足短期預報未提供的紫外線資料；仍驗證發布時間及完整行程時段

## 2026-12-19 新鮮度條件

- 經使用者確認，測試門檻採用測站觀測 2 小時、鄉鎮天氣預報 8 小時及空品預報 14 小時
- 門檻為專案測試設定，非官方有效期限；時段對齊與空間代表性仍需分別確認
- 超過門檻的預報標記過期並僅供查閱，決策證據保存各來源門檻

## 2026-12-19 空品預報批次修正

- 接入既有最新發布批次查詢及分頁驗證，避免以第一頁歷史資料充當最新預報
- 目前結果只列出每個來源已保存的最近發布批次；歷史頁仍保留舊快照，取得失敗時提醒資料可能不是官方最新版本

## 2026-12-19 環境部來源修正

- 修正行程頁使用的環境部資料集識別名稱，並加入呼叫名稱回歸測試
- 使用本機憑證唯讀確認即時空品 API 回傳 84 筆，空品預報 API 第一頁回傳 1000 筆；嘉義市西區及臺北市南港區氣象署代表點可取得

## 2026-12-19 測站觀測顯示

- 行程結果顯示查詢時最近測站的最新觀測及發布、取得時間，並標明不可視為行程時段預報或規則輸入

## 2026-12-18

### 階段 1
Python 3.12.1、Django 5.2.20；隔離 SQLite migration 與合成樣本處理成功
8 項測試、Django check、migration 一致性、Ruff、mypy 與 compileall 通過；開發伺服器首頁回應 404

### 階段 2 官方資料查核

中央氣象署 [鄉鎮預報產品說明](https://opendata.cwa.gov.tw/opendatadoc/Forecast/F-D0047-001_093.pdf) 及[會員申請方式](https://opendata.cwa.gov.tw/devManual/description)：鄉鎮代表點為公所，資料涵蓋溫度、濕度、降雨機率及 UV，依產品及預報時段而異，API 需會員授權碼

環境部 [AQX_P_432 測站資料](https://data.moenv.gov.tw/dataset/detail/aqx_p_432) 含 AQI、主要污染物、測站座標及發布時間；[AQF_P_01 預報](https://data.moenv.gov.tw/dataset/detail/aqf_p_01) 含空品區、預報日期、時間區段及主要污染物；[AQX_P_07](https://data.moenv.gov.tw/dataset/detail/AQX_P_07) 含測站與空品區基本資料。依[官方 API 說明](https://data.moenv.gov.tw/paradigm)，資料擷取需會員 API 金鑰

氣象署檔案 API 使用查詢參數授權並提供 `IssueTime`；應使用此欄位保存發布時間，不得以取得時間冒充。行政區邊界驗證及定位精度處理方式見下文

啟動 Django 時會從專案根目錄的 `.env` 載入 `CWA_API_KEY`、`MOENV_API_KEY` 等設定；已有的程序環境變數優先，不會被 `.env` 覆蓋。`SOURCE_TIMEOUT_SECONDS` 預設 10 秒、可設定大於 0 且不超過 30 秒；`SOURCE_MAX_ATTEMPTS` 預設 2 次、可設定 1 至 3 次。來源錯誤訊息不包含請求 URL 或憑證。這些設定與請求元件已接入來源整合服務

行政區選項讀取[內政部國土測繪中心鄉鎮市區界線資料](https://data.gov.tw/dataset/7441)的 1140318 版本。先安裝 `requirements.txt`，從該官方資料集下載 SHP 壓縮檔至 `local_data/town-boundaries-1140318.zip`，或將 `TOWN_BOUNDARY_ARCHIVE` 指向該壓縮檔；本機圖資目錄不納入 Git。啟動 Django 後可在 `/locations/` 選擇縣市及鄉鎮，查詢距代表點或目前位置最近的空品測站及發布時間；畫面會揭露距離與新鮮度條件尚未確認

預報整合服務可處理經行政區驗證的座標與代表點，並保存來源快照。行程定位會保存座標與定位精度，且須通過行政區界線驗證；無法確認時可改用行政區代表點。內政部圖資為 TWD97，幾何查找會保留共邊界與重疊圖層的多重結果，WGS84 轉換精度不包含圖資本身誤差。空品區對照目前僅涵蓋環境部文件載明的本島七區，離島未確認對照時標示不可用。來源快取為程序內記憶體快取，需有明確的新鮮度上限才會使用，無法跨程序或重啟持久保存

行程、快照及來源處理的實際欄位和目前限制見 [DATA_CONTRACT.md](DATA_CONTRACT.md)

規則引擎的官方依據、版本與暫不可判斷面向見 [RULE_BASIS.md](RULE_BASIS.md)

行政區頁面可按「使用目前位置」並授權瀏覽器定位；若定位與所選行政區不一致或可能跨越邊界，仍顯示目前位置附近測站並揭露限制。拒絕授權或改查其他地點時可使用行政區代表點；定位僅用於當次測站預覽。瀏覽器定位需要安全環境，正式站台須使用 HTTPS，本機可使用 localhost

需要 Python 3.12。以下為 PowerShell 範例，使用隔離虛擬環境及本機 SQLite，密鑰只存在目前終端環境

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:DJANGO_SECRET_KEY = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
$env:DJANGO_DEBUG = 'true'
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver
```

另一個終端需要重新設定 `DJANGO_SECRET_KEY`，或在本機 `.env` 中提供。固定範例會新增合成資料至本機資料庫，執行 `manage.py sample_data` 可驗證保存及輸出；重複執行會新增範例行程

啟動後開啟 `http://127.0.0.1:8000/accounts/register/` 註冊，或至 `/accounts/login/` 登入；在 `/preferences/` 選擇預設偏好並儲存，再到 `/itineraries/` 建立多站行程。表單時間採臺北時區；可新增站點並使用行政區代表點或瀏覽器定位。定位遭拒、位置與行政區不符或精度不足時，可改用行政區代表點；如需查看目前位置附近的測站，可使用 `/locations/` 預覽

行程結果頁可取得官方來源並顯示分站資料及限制；專案測試新鮮度上限為測站 2 小時、天氣預報 8 小時及空品預報 14 小時，測站距離及空間代表性條件仍未確認。編輯行程會保留舊站點與決策，可在結果頁查看歷史；停用偏好不刪除舊版本與決策，重新建立偏好會新增版本。舊資料升級後不自動啟用歷史偏好，請自行設定目前偏好。狀態修改使用 POST 與 CSRF 保護，頁面必須透過網站表單操作

過期的預報快照及即時測站原始觀測可供查閱；原始觀測獨立保存，不推定有效結束時間，也不直接作為規則輸入

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py test
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe -m ruff check manage.py weather_project weather_data
.\.venv\Scripts\python.exe -m mypy manage.py weather_project weather_data
.\.venv\Scripts\python.exe -m compileall -q manage.py weather_project weather_data
node weather_data/test_location_ui.js
```

`compileall` 是目前的 Python 編譯檢查，不產生部署套件。測試採隔離資料庫；本機環境檔、資料庫與虛擬環境不應提交

## 2026-12-18

### 階段 1

- Python 3.12.1、Django 5.2.20；隔離 SQLite migration 與合成樣本處理成功
- 8 項測試、Django check、migration 一致性、Ruff、mypy 與 compileall 通過；開發伺服器首頁回應 404

### 階段 2

- 已核對中央氣象署與環境部官方文件和資料集
- 使用本機憑證驗證環境部即時空品、空品預報，以及氣象署新北市短期與一週檔案 API
- 全臺 `F-D0047-093` REST 端點回傳 HTTP 404，改用縣市別檔案 API；其他縣市尚未逐一實測
- 空品預報單次回應達 1000 筆，已建立有上限的 offset 分頁元件，完整資料範圍仍待驗證
- 以記憶體資料庫與板橋區官方資料測試：未來行程保存 6 筆快照，當前行程以鄉鎮代表點選站並保存觀測
- 上述測試使用一日預報及三小時觀測新鮮度條件作為測試輸入，並非已確認的專案預設值
- 59 項隔離測試、Django check、migration 一致性、Ruff、mypy、pip check 與 compileall 通過；尚無獨立部署套件 build 設定
- 座標驗證及完整整合尚未完成，現有測試結果不代表已通過完整驗收
- `/locations/` 新增鄉鎮代表點最近測站顯示，包含距離、AQI、發布時間及適用性限制；臺中市太平區實測頁面成功回應
- 行政區相關 10 項測試、Ruff 與 mypy 通過
- 新增選填經緯度欄位及成對檢查；邊界驗證完成前，提供座標的查詢會明確提示不可用
- 行政區相關 12 項測試、Ruff 與 mypy 通過
- 行政區測站預覽新增瀏覽器定位與邊界誤差檢查，拒絕或無法定位時可使用代表點；定位不寫入資料庫
- 定位與行政區不一致或邊界不明時，仍顯示目前位置附近測站，並標示行政區未驗證
- 行程來源整合新增使用者座標驗證及選站快照保存，補充多站、第四日缺漏與來源失敗測試
- 68 項隔離測試、migration 一致性、Ruff 及 mypy 通過

### 階段 3 規則引擎

- 已核對並記錄 UV、AQI、降雨與冷熱來源，降雨及冷熱因門檻／必要資料未確認而標示不可用
- 新增 UV 與 AQI 版本化規則、品質篩選、決策證據副本、重現及多站固定模板
- 新增可向後相容的決策限制欄位 migration，舊合成決策與快照保留測試通過
- 預設偏好選項與安全補充提示已建立，重要防護提醒不因偏好移除，舊模板維持相容
- 87 項隔離測試、migration 一致性、Ruff、mypy、pip check 與 compileall 通過


## 2026-12-19

### 階段 4 實作紀錄

- 補充多站端對端、歷史決策、偏好並行更新與瀏覽器定位拒絕測試
- 隔離資料庫完整測試 102 項通過，migration 一致性、Ruff、mypy、編譯與定位 JavaScript 測試通過

- 依確認的設計，獨立保存即時測站原始觀測並標示僅供查閱，不推定有效期限

- 增加帳號註冊、登入、登出、偏好版本管理與多站行程頁面
- 保存定位精度，編輯行程時保留歷史站點及決策，偏好停用不刪除歷史
- 串接官方資料及規則服務，未確認的新鮮度及距離條件維持不可判斷
- 使用隔離測試資料庫驗證帳號、偏好、行程及資料升級，完整驗收依 OpenSpec 工作項目追蹤

