//frontend/src/main.tsx
//匯入 StrictMode
import { StrictMode } from "react"; //StrictMode 是 React 的開發檢查工具。
//它會幫忙找一些可能的問題，例如：
//- 不安全的寫法
//- 某些 effect 使用方式
// - 開發環境中重複執行某些程式來發現 bug
//它主要在開發時有用，不是使用者看得到的畫面。

import { createRoot } from "react-dom/client"; //createRoot 負責把 React 畫面掛到真正的 HTML 網頁上。
import "./index.css"; //字型、顏色、間距、捲軸樣式等。這個檔案會被 Vite 自動載入。
//這兩行載入整個前端共用的 CSS
// Css is the syling language used in web development to control how a web looks, feels, and adapts across different secreens.
import "./styles/GlobalBackground.css";
import App from "./App.tsx";
/**App.tsx 通常是整個 React 應用程式的最高層 component，可能負責：
- routing
- 登入狀態判斷
- 顯示 Chat
- 顯示 Song Library
- 顯示 Settings
- 控制不同頁面
 main.tsx
   ↓
App.tsx
   ↓
各個頁面
   ↓
各個 component*/

//找到 HTML 的 root
createRoot(document.getElementById("root")!).render( //這行建立 React 的根部，然後準備開始 render 畫面。
  <StrictMode>
    <App />
  </StrictMode>
); //關閉 StrictMode，並結束 render()。

/**整段的流程是：
瀏覽器讀取 index.html
        ↓
找到 <div id="root">
        ↓
main.tsx 啟動 React
        ↓
載入 CSS
        ↓
載入 App.tsx
        ↓
App.tsx 再顯示 Chat、Songs、Login 等頁面 */