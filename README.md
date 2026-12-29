# 映藍 CINEMA｜電影與動畫上映情報

查詢臺灣電影院正在上映與即將上映的作品。動畫與一般電影各有片單、電影詳情與全視窗場次地圖，可依日期、時段、縣市、放映規格或品牌篩選。

- 動畫專區：[上映情報](https://tachibakakeru.github.io/Animovieinfo-site/#films) · [場次地圖](https://tachibakakeru.github.io/Animovieinfo-site/#map)
- 電影專區：[上映情報](https://tachibakakeru.github.io/Animovieinfo-site/?section=movies#films) · [場次地圖](https://tachibakakeru.github.io/Animovieinfo-site/?section=movies#map)

首頁翻頁鐘與上映倒數共用台北時間。只有上映日期的作品，以當天零點為倒數目標；實際開演時間請查場次表。頁尾可選擇完整動畫或跟隨系統偏好。

## 資料與更新

- 直接讀取 [國賓](https://www.ambassador.com.tw/)、[喜樂時代](https://ticket.centuryasia.com.tw/)、[秀泰影城](https://www.showtimes.com.tw/programs/) 與 [親親影城](https://www.ccmovie.com.tw/) 的公開片目及場次。以來源標示的影片類型分類，一般電影包含劇情長片、紀錄片、演唱會電影、重映與電影特別放映。略過類型缺失、賽事直播及演唱會節目。場次涵蓋範圍依各來源公告。
- 新光與美麗新依影片、分店、日期與開演時間匯入官方公開場次及版本。僅匯入能和已確認片目對應的場次。Windows 補跑會將讀到的新光官網場次壓縮後一併交給 GitHub。若 GitHub 連線逾時，會使用 30 分鐘內核對的同一分店資料。官網資料仍缺的分店會在地圖標示，24 小時內核對且尚未開演的官方缺漏場次會保留並標示待確認。 [新光影城官網](https://www.skcinemas.com/Sessions/Sessions?cinemaId=1002) · [美麗新影城官網](https://www.miranewcinemas.com/Booking/Timetable)
- 威秀、MUVIE 和新光的補充場次取自開眼所列的分店與日期。威秀 2026/11/20–24 另補本期從官網確認的三家柯南場次。每筆場次附來源，規格尚待確認時會標示「規格待核對」。 [開眼電影網](https://www.atmovies.com.tw/showtime/) · [威秀官方電影頁](https://www.vscinemas.com.tw/VsWeb/film/detail.aspx?id=9075)
- 開眼與官網缺少分店某日的動畫或電影場次時，補入 [MAGIC HOUR 公開時刻表](https://showtimes.magichour.tw/) 已列出且可與本站片目對應的場次。威秀及新光同一分店、日期及專區在這輪擷取完全缺資料時，會沿用最近 24 小時內核對且尚未開演的公開場次。地圖會標示「待確認」，Actions 也會記錄警告。美麗新官網逾時時會沿用最近已核對且日期尚未過期的官方場次。場次仍以影城公告為準。
- 動畫片單、動畫補充場次及影城位置參考原始專案。 [動畫電影上映地圖](https://dandadany.github.io/anime_movie_screening/)
- GitHub Actions 排定每三小時擷取及部署（台北時間 02:07、05:07、08:07、11:07、14:07、17:07、20:07、23:07）。同一輪的 :47 再檢查公開資料，若任一專區沒有更新便補跑。一次擷取會更新兩個專區，最新一輪成功後會部署目前的場次。GitHub 在雲端執行，Codex 關閉或電腦睡眠時仍可更新。維護電腦的 Windows 工作排程器也會每 15 分鐘檢查，電腦可執行排程且連線時可額外補跑。
- GitHub 每小時第 19 分核對公開站的動畫與電影資料擷取時間。任一份已滿 24 小時未更新時，警示流程會透過 GitHub Actions 的失敗通知寄信給設定這個排程的帳號。同一份持續過期的快照以快取避免重複通知。請在帳號通知設定開啟 Actions 的 Email，可選只接收失敗通知。[資料過期警示](https://github.com/Tachibakakeru/Animovieinfo-site/actions/workflows/freshness.yml) · [GitHub 通知設定](https://github.com/settings/notifications)
- 更新失敗時網站保留最後成功部署的資料，片單與場次地圖會顯示各自的擷取時間。GitHub 排程可能延後或漏跑。如果 GitHub 同時沒有觸發更新與檢查，警示也會延後到下次檢查執行。

## 手動更新與排錯

1. 在首頁頁尾或場次地圖下方點「手動更新場次」，以具儲存庫寫入權限的 GitHub 帳號登入。
2. 在 Actions 點 **Run workflow**，選擇 `main`，勾選 **Refresh listings before deployment**，再按 **Run workflow**。完成後重新整理映藍，查看「資料擷取」時間。
3. 若已有一筆更新在擷取或發佈，等它完成。若明顯卡在 **Queued** 且沒有開始執行，進入該筆紀錄按 **Cancel workflow**，等它取消後再啟動新的一筆。
4. 若顯示 **Failure**，打開 `prepare` 的 **Refresh public schedules** 查看錯誤。上游暫時失敗時可稍後重跑，公開站會保留最後成功的版本。開眼預設頁若尚未換日，本站使用來源標明的日期，並繼續匯入其餘來源已驗證的場次。

[更新工作流程](https://github.com/Tachibakakeru/Animovieinfo-site/actions/workflows/pages.yml)

Windows 與 Codex 的自動補跑在同一時段已有兩次手動派送流程時停止重試。秀泰、喜樂時代或親親的場次來源遇到連線或存取錯誤時，其他來源繼續更新。受影響的影城或分店沿用 24 小時內核對且尚未開演的場次，場次地圖會提示哪些來源暫未更新。

秀泰場次介面連線失敗時，會使用[秀泰官網的公開分店場次](https://www.showtimes.com.tw/cinemas/)。官方來源拒絕存取或仍缺資料時，以[開眼電影網](https://www.atmovies.com.tw/showtime/)補上可核對分店、日期、時間及片目分類的場次。
喜樂時代[西門今日店](https://ximen.centuryasia.com.tw/Movie_Info.aspx)讀取分店官網的在映片單與各片預設日期，核對分店、日期及時間。高雄總圖店預設場次頁無資料時，會查詢官網日期選擇器的次日場次。兩店皆以開眼公開的日期場次補足其餘缺漏。親親官網暫時無法讀取時，先使用[開眼親親戲院日期頁](https://www.atmovies.com.tw/showtime/t04405/a04/)補上已知片目的場次，其餘依既有規則沿用。

## 本機執行

需要 Python 3.10 以上。在專案根目錄執行下列指令。既有快照可直接用預覽指令開啟。

```sh
python -m pip install beautifulsoup4
python scripts/update_data.py
python scripts/preview.py
```

開啟 http://127.0.0.1:18764/ 。網站入口為 `site/index.html`，動畫片單與地圖讀取 `site/data.json`，電影片單與地圖讀取 `site/movies-data.json`。兩個專區共用前端版型。正式網站由 GitHub Pages 發佈 `site/`。如自行部署，可在 Pages 設定選擇 GitHub Actions，設定儲存庫變數 `PUBLISH_PAGES=true` 後執行工作流程。

## 圖像、地圖與授權

- 電影海報、劇照、作品名稱與商標之相關權利歸各權利人。電影詳情列有電影資料、海報及劇照的出處。公開版從來源網站載入電影圖片，未在本儲存庫散布圖片副本；再次使用請查閱原權利人的授權。影像能否顯示取決於來源站。
- 動畫專區的飛行插畫與電影專區的放映廳封面，皆為本專案使用生成式 AI 製作的主視覺。
- 地圖元件 Leaflet 1.9.4 使用 BSD-2-Clause 授權，著作權及完整條款見 [Leaflet LICENSE](site/vendor/leaflet/LICENSE.txt)。
- 地圖資料 © OpenStreetMap contributors，以 ODbL 授權。底圖由 OpenStreetMap 提供，地圖內保留署名。[著作權與授權](https://www.openstreetmap.org/copyright) · [圖磚使用政策](https://operations.osmfoundation.org/policies/tiles/)
- 本網站為獨立整理的電影資訊服務；場次異動及購票以影城最新公告為準。
