# LiaoTian Voice

免 API Key、高準度的中文語音聽寫桌面工具，專注橋接 **通義千問（`https://chat.qwen.ai/`）** 網頁版語音輸入：
- **沿用預設 Chrome**：完整保留帳號登入與麥克風權限，不另開隔離瀏覽器。
- **智慧擴充功能安裝精靈**：即時偵測「未安裝／版本過舊／未開千問分頁／需按 F5／未登入」，一步一步引導操作。
- **即時繁中字幕預覽**：優先透過 Win32 Caret 與 Windows UI Automation 跟隨文字游標或聊天輸入框（支援 VS Code、Antigravity IDE、Chrome、Discord），無游標時自動退回滑鼠位置。
- **極速智慧收尾＋誤觸防呆**：已停頓 `≥ 0.4s` 時立即停止（0 ms 空等），仍在吐字則動態收尾（140～750 ms）；短按誤觸（`< 0.6s`）或整段無語音會自動安靜取消。
- **個人詞庫與同音自動匹配**：支援手動詞庫與背景同音靜默學習；3 字以上中文詞彙自動匹配完全同音誤聽（例如 `天福書`／`天付數` → `天賦樹`）。
- **單實例保護與日誌輪替**：避免重複啟動衝突，`.scratch/runtime.log` 超過 `1.5 MB` 自動輪替。
- **本地簡繁判斷（OpenCC `s2twp`）**：僅轉換簡體／混雜文字，保留純繁體原樣，直接貼回目標對話框。
- **全螢幕邊緣光芒**：黃（未接入／未登入）、紅（錄音中）、藍（收尾擷取）、綠閃（貼上完成）。

## 安裝與啟動

```powershell
pip install -r requirements.txt
python main.py
```

啟動後打開控制中心，依照「智慧安裝精靈」完成以下一次性的 Chrome 擴充載入：
1. 點擊 **複製擴充頁網址**，貼到 Chrome 網址列前往 `chrome://extensions`
2. 打開右上角 **開發人員模式** → 點 **載入未封裝項目**
3. 點擊 **複製資料夾路徑**，貼上本專案下的 `chrome_extension` 資料夾
4. 點擊 **開啟千問**，登入 `https://chat.qwen.ai/` 後按 `F5` 重新整理

## 常用操作
- 預設快捷鍵：**`CapsLock`**（可於控制中心自行錄製任意單鍵或組合鍵）
- 浮動膠囊右鍵選單：取消錄音、擷取最新一句、切換貼上後自動按 Enter、開啟控制中心。

## GitHub 同步

```powershell
git add -A
git commit -m "chore: update"
git push
```

> `config.json`、`history.json`、`.scratch/` 已列入 `.gitignore`，不會上傳個人設定與紀錄。
