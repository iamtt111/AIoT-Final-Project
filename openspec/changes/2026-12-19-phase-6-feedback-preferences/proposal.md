# Proposal

## Why

目前使用者可設定偏好並查看決策，但無法記錄行後體驗或審核根據多次明確回饋提出的偏好調整

## What Changes

- 提供已完成行程的回饋表單，保存符合度、實用性、選填意見與明確的偏好方向
- 使用可追溯的固定規則，根據不同已完成行程的明確回饋提出偏好候選
- 使用者可檢視候選理由及相關回饋，接受後建立新版本，拒絕或未處理不改變偏好
- 維持帳號隔離、歷史決策與重要防護提醒

## Capabilities

### New Capabilities

- `feedback-preference-candidates`: 行後回饋、固定規則候選與使用者確認

### Modified Capabilities

無；沿用既有偏好版本、帳號隔離及防護規則契約

## Impact

- 影響 Django 資料模型、migration、表單、頁面及偏好版本服務
- 不以 LLM 分析回饋，也不引入付費服務
