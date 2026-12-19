# Vercel 與 Neon 部署

## Requirements

### Requirement: 持久化與環境隔離

系統 SHALL 在 Vercel 上要求 PostgreSQL `DATABASE_URL`，不得退回無持久化保證的本機 SQLite；本機開發可使用 SQLite

#### Scenario: 線上資料庫設定缺失

- **WHEN** Vercel 環境未提供 `DATABASE_URL`
- **THEN** 系統 SHALL 拒絕啟動，避免錯誤寫入暫存資料庫

### Requirement: 安全部署設定

系統 SHALL 從環境變數讀取憑證，限制有效主機與 CSRF 來源，在 Vercel 要求 HTTPS 與安全 Cookie，且不得啟用 Django Debug

### Requirement: 靜態與行政區資料

系統 SHALL 提供 Vercel 可識別的 WSGI 入口與靜態檔設定，並在部署產物包含版本化的官方行政區資料

### Requirement: 資料庫遷移

預覽與正式環境 SHALL 使用明確指定的 PostgreSQL 資料庫，於部署後執行經確認的 migration；不得於任意部署時自動執行可能影響既有資料的 migration
