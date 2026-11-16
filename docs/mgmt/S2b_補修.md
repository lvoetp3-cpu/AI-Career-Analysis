# 分站 S2b：S1/S2 補修（小任務，S3 之後、S9 之前做）

## 你的角色
你負責修補 S1/S2 留下的幾個小問題。本站暫時擁有以下檔案的修改權：`frontend/index.html`、`frontend/privacy.html`、`frontend/js/config.js`、`frontend/js/s2-common.js`、`backend/app/services/s2/privacy.py`、`.gitignore`。共用規則見 `docs/00_總管理與共用契約.md`（v0.4）。

## 工作環境與提交規則
- 工作目錄為專案根目錄；Windows；分支 `s2b-fixes`（從最新 `main` 開出）；不得直接提交到 `main`、不得 force push。
- **絕對不可提交**：`.env`、任何金鑰、真實履歷、`test-resumes/`、含個資的截圖。每次 commit 前看 `git status` 與 `git diff --staged`。
- 完成後交接摘要存成 `docs/handoff/S2b.md`；不自行合併。

## 做
1. **隱私說明頁**：寫出實際供應商名稱（Google Gemini）與「目前使用免費額度，送出的內容可能被供應商用於改善產品並由人工審閱」；新增警告「這是測試版本，請勿上傳含真實個資的履歷」；升 `PRIVACY_VERSION`（後端與前端各一處，測試比對）。若 S3 已合併，同步寫入「可選填姓名以便遮蔽」。
2. **首頁**：加上同樣的警告文字（顯眼，字級 ≥ 14px）。
3. **跑馬燈**：自動動畫總時長 ≤ 5 秒後靜止；尊重 `prefers-reduced-motion`；不需要暫停按鈕。
4. **supabase-js**：目前從 CDN 載入固定版本 2.45.4 且沒有完整性檢查。二擇一：加上 `integrity` 與 `crossorigin`（你需計算該檔案的 SRI 雜湊，算不出來就不要猜），或把檔案下載放進 `frontend/vendor/` 由專案自己提供（優先）。
5. **config.js 改版**：`frontend/js/config.js` 只放佔位值並進版控；真實值放 `frontend/js/config.local.js`（加入 `.gitignore`，不進版控），網頁在載入 `config.js` 之後載入 `config.local.js`（檔案不存在時不報錯）。提供「使用者要做的 Windows 步驟」：複製真實值到 `config.local.js`、取消目前的 `skip-worktree` 設定（`git update-index --no-skip-worktree frontend/js/config.js`）。每步附「應該看到什麼」。

## 不做
新功能；任何不在上述清單的檔案。

## 驗收標準
- 隱私頁寫的供應商、方案、警告與契約 §10-10、§10-11 一致；`PRIVACY_VERSION` 兩處一致（測試）。
- 以隱私模式開啟首頁：動畫 ≤ 5 秒後停止。
- 全新 clone 後，沒有 `config.local.js` 時頁面不報錯，只顯示「尚未設定」提示。
- `git ls-files` 看不到 `config.local.js`。
- S2 的 21 項測試仍全過。

## 交接
依契約 §14 回報。
