// src/pages/Chat/useChatLogic.ts
// 這是聊天頁的「大腦」（custom hook）：管理訊息、送出問題、讀取舊對話。
// Chat.tsx 只負責畫面，所有邏輯都在這裡。

// ===== 匯入 =====
// 從 React 拿三個 hook：useState、useEffect、useRef
// api：專案裡統一呼叫後端的工具，放在 lib/api.ts（用 axios）
import { useState, useEffect, useRef } from "react";
import { api } from "../../lib/api";

// ===== 訊息的「規格表」 =====
// interface 是 TypeScript 的規格表，規定一則訊息一定要有哪些欄位、各是什麼型別。
// 寫錯的話，編輯器會馬上提醒你。
export interface Message {
  role: "user" | "ai"; // 只能是 "user" 或 "ai"
  content: string; // 訊息內容
  id?: string; // ? = 可有可無（新訊息還沒有後端給的 id）
  isToneRecipe?: boolean; // 是不是音色問題（是的話才顯示 Save to Library）
}

export const useChatLogic = () => {
  // ===== 狀態 =====
  // useState：[值, 修改值的函式]。用 set 函式改值，畫面才會自動更新；直接改變數是沒用的。
  // <Message[]>：告訴 TypeScript 這是「Message 的陣列」
  const [messages, setMessages] = useState<Message[]>([]); // 所有訊息，一開始是空陣列
  const [input, setInput] = useState(""); // 輸入框裡的文字
  const [loading, setLoading] = useState(false); // 是否正在等 AI 回答
  const [displayName, setDisplayName] = useState("Guitarist"); // 使用者名字，預設 "Guitarist"
  const [conversationId, setConversationId] = useState<string | null>(null); // 目前對話的編號，新對話是 null

  // useRef：抓住畫面上的某個元素，這裡是訊息區，用來控制捲動。改它不會讓畫面重畫。
  const scrollRef = useRef<HTMLDivElement>(null);

  // ===== 三個 useEffect（自動執行的動作）=====
  // useEffect(() => {...}, [依賴])：陣列裡的東西改變時就執行一次。
  // 空陣列 [] 代表只在頁面打開時執行一次。

  // (a) 抓使用者名字（[]，打開頁面時執行一次）
  // 呼叫後端 /auth/me 問「我是誰」，拿到名字就顯示。
  // 失敗的話，退回去讀 localStorage（瀏覽器裡的小型儲存空間）。
  // data?.display_name：?. 叫 optional chaining。data 是空的就回傳 undefined，不會報錯。
  useEffect(() => {
    const fetchUser = async () => {
      try {
        const { data } = await api.get("/auth/me");
        if (data?.display_name) {
          setDisplayName(data.display_name);
          return;
        }
        const fromStorage =
          localStorage.getItem("displayName") ||
          localStorage.getItem("userName") ||
          localStorage.getItem("name");
        if (fromStorage) setDisplayName(fromStorage);
      } catch (e) {
        console.error("Failed to fetch user info:", e);
        const fromStorage =
          localStorage.getItem("displayName") ||
          localStorage.getItem("userName") ||
          localStorage.getItem("name");
        if (fromStorage) setDisplayName(fromStorage);
      }
    };
    fetchUser();
  }, []);
  // 小改善點：try 和 catch 裡讀 localStorage 的代碼重複了，可以抽成一個小函式。

  // (b) 自動捲到底（[messages, loading]）
  // 有新訊息或載入狀態改變，就把訊息區捲到最底下。
  useEffect(() => {
    if (!scrollRef.current) return;
    scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [messages, loading]);

  // (c) 帶入預設問題（[]）
  // 如果使用者是從「選設備」頁面過來的，那邊會先存好一個問題（chat_seed_message），
  // 這裡就把它填進輸入框，然後刪掉，避免下次又出現。
  useEffect(() => {
    const seed = localStorage.getItem("chat_seed_message");
    if (seed) {
      localStorage.removeItem("chat_seed_message");
      setInput(seed);
    }
  }, []);

  // ===== handleSend：送出訊息（最重要）=====
  const handleSend = async () => {
    // 空白訊息或正在等待中，就不送。trim() 去掉前後空白。
    if (!input.trim() || loading) return;

    // 先把使用者的訊息顯示出來 → 清空輸入框 → 顯示「...」
    // [...messages, userMsg]：... 是展開運算子，「把舊訊息全部複製一份，最後再加上新的」。
    // React 規定要建立新陣列，不能直接修改舊的，畫面才會更新。
    const userMsg: Message = { role: "user", content: input.trim() };
    const nextHistory = [...messages, userMsg];
    setMessages(nextHistory);
    setInput("");
    setLoading(true);

    try {
      // 用 POST 呼叫後端的 /chat/query
      // map：把每則訊息轉成後端要的格式。前端叫 "ai"，後端叫 "assistant"，所以要轉換。
      // ? :：三元運算子，簡化版的 if-else
      // 小改善點：每次都送「全部」歷史，對話越長越慢、越花 token，可以只送最近幾則。
      const { data } = await api.post("/chat/query", {
        message: userMsg.content,
        history: nextHistory.map((m) => ({
          role: m.role === "ai" ? "assistant" : "user",
          content: m.content,
        })),
        conversation_id: conversationId,
      });

      // ??：nullish coalescing。左邊是 null 或 undefined，就用右邊的值。
      // 例如後端沒給 answer，就用空字串。
      const aiMsg: Message = {
        role: "ai",
        content: data?.answer ?? "",
        id: data?.ai_message_id ?? undefined,
        isToneRecipe: data?.is_tone_recipe ?? false,
      };
      // setMessages((prev) => ...)：用「最新的舊值」來更新，避免抓到過期的資料。
      setMessages((prev) => [...prev, aiMsg]);

      // 新對話第一次送出後，後端會給一個 conversation_id，存起來，之後的訊息都屬於這段對話。
      if (data?.conversation_id) {
        setConversationId(data.conversation_id);
      }
    } catch (error) {
      // 失敗時顯示一則錯誤訊息，讓使用者知道出問題了。
      // 小改善點：這句是簡體中文，但 App 介面是英文，可以改成英文。
      console.error("Chat error:", error);
      setMessages((prev) => [
        ...prev,
        { role: "ai", content: "Sorry, something went wrong. Please try again in a moment." },
      ]);
    } finally {
      // finally：不管成功或失敗都一定會執行，所以「...」一定會被關掉。
      setLoading(false);
    }
  };

  // ===== startNewConversation：開一段新對話 =====
  // 清空訊息、對話編號和輸入框。
  const startNewConversation = () => {
    setMessages([]);
    setConversationId(null);
    setInput("");
  };

  // ===== loadConversation(id)：讀取舊對話 =====
  // 從後端讀取舊對話，把 "assistant" 轉回 "ai"，變成前端的格式再顯示。
  // 小改善點：(m: any) 關掉了型別檢查，可以定義後端訊息的型別來取代。
  const loadConversation = async (id: string) => {
    try {
      const { data } = await api.get(`/conversations/${id}`);
      const msgs: Message[] = (data.messages ?? []).map((m: any) => ({
        id: m.id,
        role: (m.role === "assistant" ? "ai" : "user") as "user" | "ai",
        content: m.content,
        isToneRecipe: false, // 舊對話不顯示 Save to Library
      }));
      setMessages(msgs);
      setConversationId(id);
    } catch (err) {
      console.error("[chat] load conversation error:", err);
    }
  };

  // ===== 交出去給 Chat.tsx 使用 =====
  return {
    messages,
    input,
    setInput,
    handleSend,
    loading,
    scrollRef,
    displayName,
    conversationId,
    startNewConversation,
    loadConversation,
  };
};