# Proposal

## Why

使用者希望先以口語描述行程並取得未來天氣資訊，再決定是否註冊保存，而現有流程要求先登入及填寫多項系統欄位

## What Changes

- 提供訪客對話式行程建立、確認、偏好詢問與結果查詢
- 允許使用者明確選擇註冊並保存本次結果，避免跨工作階段或帳號洩露
- 明確區分未來預報、最新觀測及資料不足，保留模型服務失敗的替代方式
- 行程完成後提供可選回饋，長期偏好更新仍需使用者同意

## Capabilities

### New Capabilities

- `conversational-guest-experience`: 對話式首次體驗與明確同意後保存

### Modified Capabilities

- `grounded-language-assistance`: 將受限說明擴展到訪客工作階段與可追溯的環境資料

## Impact

影響對話介面、訪客工作階段、資料擷取、註冊與保存流程；維持帳號資料隔離與來源事實限制
