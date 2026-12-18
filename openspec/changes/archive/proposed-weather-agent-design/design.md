# Proposed Scheme / Proposed Design: 個人化天氣主播 Agent

## 1. 設計目標

本系統協助使用者針對臺灣境內的多站行程，理解每個停留站在指定時段的天氣與空氣品質情況，並依活動與個人偏好產生可採取的建議。系統的核心價值不是顯示更多數字，而是把官方資料轉為「此站、此時段、此使用者應採取什麼準備」的可追溯結論。

### 1.1 設計原則

1. **資料優先**：建議必須由官方資料與明確規則產生，LLM 不得補造資料或改寫判定結果。
2. **行程分段**：每一個停留站獨立取數與判斷，最後再彙整全行程。
3. **健康與舒適分離**：空品與防護提醒使用官方資料及規則；冷熱偏好只調整舒適提醒與呈現優先級。
4. **不確定性可見**：資料過期、缺漏、空間解析度不足或尚無預報時，系統必須說明限制。
5. **個人化須可控制**：長期偏好只能由使用者設定或確認後更新。

## 2. 系統範圍與使用情境

使用者建立一份行程，其中每站包含地點、停留時間、活動型態與戶外暴露程度。例如：

```text
2026-10-21
09:00-12:00  臺中市西區  步行上課       一般戶外暴露
14:00-17:00  彰化市      戶外活動       長時間戶外暴露
19:00-21:00  臺中市南區  騎車返家       一般戶外暴露
```

系統不分析臺中至彰化的移動路線，只針對三個使用者指定的停留站提出建議。

## 3. System Architecture

```mermaid
flowchart LR
    U[① 使用者介面] --> I[② 行程與需求解析]
    I --> N[③ 地點與時段標準化]
    P[④ 帳號 偏好與記憶管理] --> N
    N --> W[⑤ 氣象與空品資料取得]
    W --> V[⑥ 資料品質與時空對齊]
    V --> R[⑦ 規則決策引擎]
    P --> R
    R --> A[⑧ 行程建議彙整器]
    A --> L[⑨ LLM 解釋與追問處理]
    A --> O[⑩ 結果 證據與限制呈現]
    L --> O
    O --> F[⑪ 行後問卷與偏好更新候選]
    F --> P
```

### 3.1 模組說明

| 編號 | 模組 | 責任 | 主要輸入 | 主要輸出 |
| --- | --- | --- | --- | --- |
| ① | 使用者介面 | 建立／編輯行程與顯示建議 | 地點、時間、活動、偏好 | 標準化前的行程請求、結果畫面 |
| ② | 行程與需求解析 | 解析表單或自然語言補充內容 | 使用者輸入 | 行程段草稿 |
| ③ | 地點與時段標準化 | 驗證臺灣地點、轉成座標／行政區／空品區、切分時段 | 行程段草稿 | `ItinerarySegment` |
| ④ | 帳號、偏好與記憶管理 | 保存明確偏好、行程紀錄、問卷與待確認的偏好候選 | 帳號資料、回饋 | `UserProfile`、歷史紀錄 |
| ⑤ | 氣象與空品資料取得 | 呼叫官方資料來源 | 標準化行程段 | 原始官方資料與資料來源 metadata |
| ⑥ | 資料品質與時空對齊 | 比對資料時段、發布時間、空間粒度、測站距離與缺漏 | 原始資料、行程段 | `EnvironmentalSnapshot`、品質狀態 |
| ⑦ | 規則決策引擎 | 依領域規則與偏好產生結構化建議 | 環境快照、行程段、偏好 | `SegmentDecision` |
| ⑧ | 行程建議彙整器 | 排序跨站風險、合併重複提醒並保留各站依據 | 多個 `SegmentDecision` | `TripRecommendation` |
| ⑨ | LLM 解釋與追問處理 | 將既有決策轉成自然語言；回答「為什麼」 | 結構化決策紀錄 | 解釋文字，不得新增判定 |
| ⑩ | 結果、證據與限制呈現 | 顯示總結、分段提醒、資料與限制 | `TripRecommendation` | 使用者可讀結果 |
| ⑪ | 行後問卷與偏好更新候選 | 蒐集實際遭遇與符合度；提出待確認偏好調整 | 問卷、歷史紀錄 | `FeedbackRecord`、`PreferenceUpdateCandidate` |

## 4. 資料策略與時空對齊

### 4.1 官方資料來源

| 資料類型 | 官方來源 | 對齊單位 | 使用時機 | 必須顯示 |
| --- | --- | --- | --- | --- |
| 天氣預報 | 中央氣象署氣象開放資料 | 鄉鎮市區與預報時段 | 所有可用的未來行程站 | 鄉鎮、預報起訖、發布時間 |
| 即時空品 | 環境部 AQI 與污染物監測資料 | 最近可用測站 | 當前／正在進行的行程段 | 測站、距離、發布時間、主要污染物 |
| 空品預報 | 環境部 `AQF_P_01` 空氣品質預報資料 | 空品區與預報日期 | 官方隔日預報可用的行程段 | 空品區、預報日期、發布時間、主要污染物 |

中央氣象署資料用於溫度、相對濕度、降雨機率、紫外線與天氣描述。環境部即時資料用於 AQI、主要污染物與測站座標；空品預報資料則為空品區層級的隔日預報，不能被標示為單一地點、單一小時的觀測值。

### 4.2 時間選擇規則

```text
若行程段正在進行或屬於當前時段：使用最近可用測站即時空品資料。
若行程段落在官方隔日預報範圍：使用空品區隔日空品預報。
若行程段超出官方空品預報範圍：仍提供天氣建議；空品顯示「尚無官方預報」，不產生空品風險判定。
若資料發布時間、有效時段或地點無法對齊：標示限制，不得補值或推測。
```

## 5. 資料模型

```text
UserProfile
- userId
- explicitPreferences: rainTolerance, sunProtectionPriority,
  airQualityAlertSensitivity, thermalPreference
- confirmedPreferenceVersion
- createdAt, updatedAt

ItinerarySegment
- segmentId, itineraryId
- placeName, latitude, longitude
- township, airQualityArea
- startTime, endTime
- activityType, outdoorExposureLevel

EnvironmentalSnapshot
- segmentId, sourceType, sourceName
- spatialReference: township | station | air-quality-area
- observedOrForecastTime, publishedAt, fetchedAt
- weather: temperature, humidity, precipitationProbability, uvIndex
- airQuality: aqi, majorPollutant, pollutantValues
- qualityFlags: missing | stale | spatially-coarse | unavailable

SegmentDecision
- segmentId
- alerts: category, priority, recommendedAction
- evidence: source fields, ruleId, profile factors
- limitations

FeedbackRecord
- itineraryId, segmentId, submittedAt
- perceivedWeatherMatch, perceivedAirQualityMatch
- recommendationUsefulness, freeText

PreferenceUpdateCandidate
- preferenceKey, proposedValue, reason, evidenceSummary
- status: pending-confirmation | accepted | rejected
```

## 6. 領域規則與 LLM 責任邊界

### 6.1 規則引擎

規則引擎必須版本化，並對每個建議輸出 `ruleId` 與輸入證據。第一版規則只涵蓋：

1. **降雨準備**：降雨預報、戶外暴露時段與雨天接受度。
2. **紫外線防護**：UV 資訊、戶外暴露程度與防曬重視度。
3. **空品防護**：AQI、主要污染物、資料類型與空品提醒敏感度。
4. **冷熱舒適**：溫濕度、活動與偏冷／偏熱傾向。
5. **資料品質**：資料不可用、過期、空間粒度不足或時段不符時，降低或停止相應判定。

健康防護與主觀舒適不可混用。使用者偏好可以降低提醒的呈現優先級，但不能刪除由官方資料觸發的重要防護提醒。

### 6.2 LLM

LLM 只能執行下列工作：

- 將使用者的自然語言補充轉成結構化欄位，並要求使用者確認不確定欄位。
- 依 `TripRecommendation` 改寫為容易理解的行程摘要。
- 回答「為什麼這樣建議？」；答案只能引用既有 `SegmentDecision.evidence` 與 `limitations`。

LLM 不得自行取得未記錄的數值、修改優先級、把即時資料寫成預報，或對資料不足的時段編造結論。

## 7. Flowchart

```mermaid
flowchart TD
    A([開始]) --> B[輸入行程 活動與四類偏好]
    B --> C{行程完整且地點在臺灣？}
    C -- 否 --> D[指出缺少或無效欄位]
    D --> B
    C -- 是 --> E[逐站建立地點 時段與戶外暴露情境]
    E --> F[取得氣象 即時空品或空品預報]
    F --> G{資料來源成功？}
    G -- 否 --> H[記錄失敗來源與時間]
    H --> I{是否有仍有效的快取資料？}
    I -- 是 --> J[使用快取並標示限制]
    I -- 否 --> K[標示資料不足 不補造數值]
    G -- 是 --> L[驗證發布時間 有效時段 空間粒度與缺漏]
    J --> L
    L --> M{關鍵資料可用且符合行程時段？}
    K --> N[只輸出可確認的局部資訊與限制]
    M -- 否 --> N
    M -- 是 --> O[執行降雨 UV 空品 冷熱規則]
    O --> P[套用偏好調整排序與呈現]
    P --> Q[彙整多站建議與去除重複提醒]
    N --> Q
    Q --> R[建立可追溯的決策紀錄]
    R --> S[LLM 依既有結果生成說明]
    S --> T[顯示行程總結 分段建議 證據與限制]
    T --> U{使用者下一步}
    U -- 修改行程或偏好 --> B
    U -- 更新資料 --> F
    U -- 為什麼 --> V[讀取既有決策紀錄與資料快照]
    V --> W[LLM 僅解釋既有證據 不重新判定]
    W --> T
    U -- 行程結束 --> X[邀請填寫行後問卷]
    X --> Y[產生待確認的偏好更新候選]
    Y --> T
    U -- 結束 --> Z([結束])
```

## 8. Pseudocode

```text
Algorithm 1: Personalized Weather Anchor Agent
Input : User U, Itinerary I, Explicit Preferences P
Output: Trip Recommendation TR

01: Validate user account U and retrieve profile P
02: Validate every itinerary segment in I
03: if a segment has no valid Taiwan location, time, or activity then
04:     return request for missing or invalid fields
05: end if
06: Normalize each segment into location, township, air-quality area, and time window
07: Initialize an empty list Decisions
08: for each normalized segment S in I do
09:     WeatherData <- retrieveCWAForecast(S.township, S.timeWindow)
10:     AirData <- selectAirQualityData(S.timeWindow)
11:     if S is current or in progress then
12:         AirData <- retrieveNearestMoENVStation(S.latitude, S.longitude)
13:     else if S matches an official next-day forecast then
14:         AirData <- retrieveMoENVForecast(S.airQualityArea, S.date)
15:     else
16:         AirData <- unavailable("No official air-quality forecast")
17:     end if
18:     Snapshot <- alignAndValidate(WeatherData, AirData, S)
19:     if Snapshot has missing, stale, or spatially unsuitable critical data then
20:         Decision <- createLimitedDecision(S, Snapshot.qualityFlags)
21:     else
22:         RainAlerts <- evaluateRainRules(Snapshot, S, P.rainTolerance)
23:         UVAlerts <- evaluateUVRules(Snapshot, S, P.sunProtectionPriority)
24:         AirAlerts <- evaluateAirQualityRules(Snapshot, S, P.airQualityAlertSensitivity)
25:         ThermalAlerts <- evaluateThermalComfortRules(Snapshot, S, P.thermalPreference)
26:         Decision <- combineAlerts(RainAlerts, UVAlerts, AirAlerts, ThermalAlerts)
27:         Decision <- attachEvidenceAndRuleIds(Decision, Snapshot, P)
28:     end if
29:     append Decision to Decisions
30: end for
31: TR <- aggregateItineraryDecisions(Decisions)
32: TR <- prioritizeCriticalProtectionBeforeComfort(TR)
33: persistDecisionRecord(U, I, TR)
34: TR.explanation <- generateExplanationFromStructuredRecord(TR)
35: return TR
```

## 9. 帳號、記憶與回饋

系統保存三種彼此分離的資料：

1. **明確偏好**：由使用者設定，隨時可檢視、修改與刪除。
2. **行程紀錄**：保存使用者輸入、當時使用的資料快照與系統建議，供追溯與評估。
3. **行後回饋**：使用者對實際遭遇天氣／空品與建議符合度的問卷結果。

系統可根據多筆回饋建立 `PreferenceUpdateCandidate`，但不得直接覆寫 `UserProfile`。使用者接受候選調整後才建立新的偏好版本。

## 10. 評估設計

### 10.1 比較組

- Baseline A：僅顯示官方天氣與 AQI 原始數值。
- Baseline B：固定規則與固定文字模板。
- Proposed：規則引擎 + 個人偏好 + LLM 說明。

### 10.2 測試情境

- 多站、跨鄉鎮、不同停留時段。
- 有降雨機率且使用者不願攜帶雨具。
- 高 UV 且長時間戶外活動。
- 相同 AQI、不同主要污染物。
- 當前測站資料與隔日空品預報的切換。
- 資料過期、缺漏或超出空品預報範圍。

### 10.3 指標

| 類型 | 指標 |
| --- | --- |
| 正確性 | 建議是否可由保存的官方資料與規則重現 |
| 完整性 | 重要提醒遺漏率、資料限制揭露率 |
| 個人化 | 使用者對行後符合度與建議有用性的問卷評分 |
| 可理解性 | 使用者能否說出建議的站點、時段與原因 |
| 系統性 | API 成功率、資料過期處理率、回應時間 |

## 11. 技術可行性與待定事項

本設計已明確定義邏輯模組與資料契約，但不綁定特定前後端框架。實作前應選定：

- 前端與後端技術堆疊。
- 帳號驗證與資料庫服務。
- 臺灣地點搜尋／座標解析服務。
- 規則門檻的官方依據與版本管理方式。
- LLM 供應商、結構化輸出格式與成本上限。

這些選項不改變本設計的模組責任與資料可追溯原則。
