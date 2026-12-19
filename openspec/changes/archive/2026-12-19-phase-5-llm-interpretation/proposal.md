# Proposal

## Why

目前使用者需要手動輸入行程並自行閱讀結構化結果，階段 5 增加自然語言草稿與基於既有證據的說明

## What Changes

- 將自然語言轉為需使用者檢視確認的行程草稿
- 根據所屬使用者已保存的決策產生摘要及回答依據型問題
- 驗證輸出與證據一致，失敗時回退至既有固定文字及證據
- 優先使用 Groq 免費方案提供模型服務，額度不足或服務失敗時回退至原始建議

## Capabilities

### New Capabilities

- `grounded-language-assistance`: 行程草稿、受證據約束的解釋與安全回退

### Modified Capabilities

無；沿用帳號隔離、資料與決策規格

## Impact

- 影響 Django 行程表單、結果頁及後端服務，需新增模型服務整合與測試
- 使用 Groq 雲端 API，不預設升級付費方案；實際模型及帳號可用額度以實作時確認為準
