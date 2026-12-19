# Vercel 與 Neon 部署

本專案使用 Django，Vercel 執行網頁與後端，Neon PostgreSQL 保存使用者、工作階段與歷史紀錄。本機仍可使用 SQLite

## 部署前準備

- 使用 Vercel 與 Neon 的免費方案，先建立獨立的 Preview 資料庫，正式環境使用另一個資料庫或分支
- 保留 `local_data/town-boundaries-1140318.zip`，這是內政部國土測繪中心提供的 1140318 版官方行政區資料，部署需要此檔案
- 本機 `.env`、SQLite 資料庫及 `.vercel` 設定不可加入 Git 或上傳，切勿在對話或程式碼中貼出金鑰與連線字串
- 現有本機帳號與歷史資料不搬移，線上使用空白資料庫及新帳號

## Vercel 環境變數

在 Vercel 專案的 Environment Variables 設定對應環境，機密值選擇 Secret

| 變數 | 用途 |
| --- | --- |
| `DJANGO_SECRET_KEY` | 為線上環境建立新的 Django 密鑰 |
| `DJANGO_DEBUG` | 設為 `false` |
| `DATABASE_URL` | Neon PostgreSQL 連線字串，需支援密碼認證及 TLS |
| `CWA_API_KEY` | 中央氣象署資料服務 |
| `MOENV_API_KEY` | 環境部資料服務 |
| `GROQ_API_KEY` | Groq 語言服務 |
| `GROQ_MODEL` | 選填，指定 Groq 帳號可使用的模型 |
| `DJANGO_ALLOWED_HOSTS` | 選填，以逗號分隔額外自訂網域的主機名稱 |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | 選填，以逗號分隔額外允許的完整 HTTPS 來源 |

Vercel 的部署網域會由系統環境變數加入 Django 的允許清單。設定變更後需重新部署才會生效

[Vercel Marketplace 的 Neon 整合](https://vercel.com/marketplace/neon)可建立 Neon 帳號與資料庫。部分整合模式提供的是短期 token 而非含密碼的連線字串；本專案目前使用 psycopg 密碼連線，若整合提供無密碼 URL，請從 Neon Console 取得標準 PostgreSQL 連線字串並安全設定 `DATABASE_URL`，不要貼在對話中

## 初始化與驗證

1. 先建立獨立的測試用 Vercel 專案及 Neon 空白資料庫，在 Vercel 啟用 Deployment Protection 的 Vercel Authentication 並選擇 All Deployments
2. 在測試專案的 Production 與 Preview 設定測試用資料庫及其他環境變數，切勿使用未隔離的正式資料庫
3. 確認 migration 的目標是新建的測試資料庫，再對該資料庫執行 `python manage.py migrate`；專案不會在每次部署時自動執行 migration
4. 將程式與官方行政區檔案提供給 Vercel；Vercel 新專案的第一次部署會是 Production，即使沒有使用 `--prod`，因此需先設定保護並確認目標是測試專案
5. 後續可建立 Preview，驗證網頁樣式、註冊登入、行程解析、氣象與空品查詢、主播回覆、登出後的歷史紀錄
6. 確認測試結果與存取限制後，再由使用者決定正式環境與上線時間

Vercel 從 Git 部署時只會讀取遠端已有的版本；尚未提交或推送的工作區變更不會自動出現在遠端。此專案不會自行推送到 Git 遠端

## 目前進度

- 已完成本機部署設定、套件安裝、靜態檔收集及設定檢查
- Neon 帳號、資料庫、Vercel 專案連接、遠端 migration 及 Preview 驗證尚未完成
- 匿名使用者可呼叫外部 LLM 與資料 API，目前尚無服務端請求限制；公開分享前須設定適當的流量限制與額度控管
