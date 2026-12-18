# Proposal

## Why

專案已有階段 0 的設計與資料來源盤點，但尚無可啟動的應用或可驗證的資料契約，後續整合與規則開發缺少共同基礎

## What Changes

- 建立 Django、本機 SQLite、templates、環境設定與可重現的開發檢查流程
- 定義行程、偏好、環境快照、品質狀態及分段決策契約與必要欄位驗證
- 建立最小 Django 資料表、關聯及可執行 migration，並以固定資料檢查保存與讀取
- 文件化安裝、啟動、測試、建置檢查及敏感資訊管理
- 以固定範例建立最小資料處理流程，保留來源、限制與各面向品質狀態

## Capabilities

### New Capabilities

- `local-development-foundation`: 可重現的本機啟動、設定、檢查與機密管理
- `weather-data-contracts`: 資料契約、驗證、保存關係及固定資料處理

### Modified Capabilities

無

## Impact

- 新增 Django、SQLite 開發結構與必要依賴、測試、migration 與開發文件
- 不實作官方 API 串接、真實地點解析、規則判斷、使用者操作介面或 LLM 功能
- 既有資料來源與門檻尚未實測，不以固定範例表示正式資料有效
