# Vercel 與 Neon 部署準備

以 Vercel 執行既有 Django，使用 Neon PostgreSQL 保存帳號、工作階段與歷史紀錄；本機開發維持 SQLite

部署須包含版本化的官方鄉鎮界線資料，使用環境變數提供 Django 與外部服務憑證，不將憑證或本機資料庫提交至 Git

首次上線先使用空白 Neon 資料庫，套用 migration 後由使用者重新註冊，不搬移現有本機資料
