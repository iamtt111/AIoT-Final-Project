# Proposal

## Why

現有官方資料與規則服務尚未形成可由使用者操作的完整網站流程。階段 4 需要安全的帳號隔離、偏好與多站行程操作，讓使用者能查看具來源和限制的建議

## What Changes

- 建立帳號註冊、登入、登出及資料存取保護
- 提供預設選項的偏好建立、查看、修改及停用，保留歷史版本與決策證據
- 建立多站行程新增、編輯及欄位驗證，沿用行政區選單與目前位置功能
- 串接現有來源與規則服務，展示整趟摘要、分站建議、證據及資料不足原因
- 對未知新鮮度、測站距離及未確認規則保守顯示限制，不自行設定判斷門檻

## Capabilities

### New Capabilities

- `account-itinerary-workflow`: 帳號隔離、偏好管理、多站行程操作及結果檢視

### Modified Capabilities

無；沿用 `weather-data-contracts`、`official-environmental-alignment` 及 `traceable-weather-recommendations` 的既有需求

## Impact

- 影響 Django 路由、驗證與 session、表單、模板、偏好版本與行程模型；可能需要向後相容 migration
- 沿用階段 2 官方資料與階段 3 規則服務，不引入 LLM 或付費地圖服務
- 需驗證帳號隔離、歷史決策保留、來源失敗及多站流程
