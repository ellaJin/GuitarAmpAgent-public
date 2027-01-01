// src/pages/Chat/useChatLogic.ts
// 這是聊天頁的「大腦」（custom hook）：管理訊息、送出問題、讀取舊對話。
// Chat.tsx 只負責畫面，所有邏輯都在這裡。

// ===== 匯入 =====
// 從 React 拿三個 hook：useState、useEffect、useRef
// api：專案裡統一呼叫後端的工具，放在 lib/api.ts（用 axios）
import { useState, useEffect, useRef } from "react";
import { api, API_BASE_URL } from "../../lib/api";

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
  const [loading, setLoading] = useState(false); // 是否正在等 AI 回答（整個回答期間）
  const [waiting, setWaiting] = useState(false); // 還沒收到第一個字（顯示「...」）
  const [statusText, setStatusText] = useState(""); // AI 目前在做什麼，例如 "Searching the manual..."
  const [isGuest, setIsGuest] = useState(false); // 訪客模式：對話不存、訊息有上限
  const [guestLeft, setGuestLeft] = useState<number | null>(null); // 訪客還能送幾則
  // Stop button: lets the user cancel the answer that is being written
  const abortRef = useRef<AbortController | null>(null);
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
        if (data?.is_guest) {
          setIsGuest(true);
          setGuestLeft(data.guest_messages_left ?? null);
        }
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

  // ===== handleSend：送出訊息（Streaming 版本，像 ChatGPT 一樣一個字一個字出來）=====
  // 後端 /chat/stream 會一行一行送 JSON 事件（NDJSON）：
  //   start → token, token, token... → done   （出錯時是 error）
  // 每收到一個 token，就把它加到 AI 訊息後面，畫面馬上更新。
  // 這裡用 fetch 不用 axios，因為 fetch 可以「邊收邊讀」(res.body.getReader())。
  const handleSend = async () => {
    if (!input.trim() || loading) return;

    const userMsg: Message = { role: "user", content: input.trim() };
    const nextHistory = [...messages, userMsg];
    setMessages(nextHistory);
    setInput("");
    setLoading(true); // 整個回答期間：不能再送
    setWaiting(true); // 還沒收到第一個字：顯示「...」
    setStatusText("Thinking..."); // 讓使用者知道 AI 正在處理，不是當機

    // AI 訊息固定放在使用者訊息的下一格
    const aiIndex = nextHistory.length;
    const setAiMessage = (msg: Message) =>
      setMessages((prev) => [...prev.slice(0, aiIndex), msg]);

    let answer = "";
    let isToneRecipe = false;
    let aiMessageId: string | undefined;

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const token = localStorage.getItem("access_token");
      const res = await fetch(`${API_BASE_URL}/chat/stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          message: userMsg.content,
          history: nextHistory.map((m) => ({
            role: m.role === "ai" ? "assistant" : "user",
            content: m.content,
          })),
          conversation_id: conversationId,
        }),
        // Stop button: abort() cuts this request. The backend notices the
        // closed connection and stops the AI too, so no more tokens are used.
        signal: controller.signal,
      });
      // fetch doesn't go through the axios 401 check in lib/api.ts, so check here too
      if (res.status === 401) {
        localStorage.removeItem("access_token");
        window.location.href = "/login";
        return;
      }
      if (res.status === 403) {
        // No device yet: show "please add your device" instead of a generic error
        const body = await res.json().catch(() => null);
        setAiMessage({
          role: "ai",
          content: typeof body?.detail === "string" ? body.detail : "Before you start to talk to AI, please add your device.",
        });
        return;
      }
      if (res.status === 429) {
        // 用量上限：訪客的 10 則用完，或一般帳號今天的次數 / token 用完。
        // 顯示後端的說明（例如請註冊，或什麼時候重置）
        const body = await res.json().catch(() => null);
        if (isGuest) setGuestLeft(0);
        setAiMessage({
          role: "ai",
          content:
            typeof body?.detail === "string"
              ? body.detail
              : "You've reached today's usage limit. Please try again later.",
        });
        return;
      }
      if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = ""; // 還沒湊成完整一行的文字先放這裡

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split("\n");
        buffer = lines.pop() ?? ""; // 最後一段可能不完整，留到下一次

        for (const line of lines) {
          if (!line.trim()) continue;
          const event = JSON.parse(line);

          if (event.type === "start") {
            isToneRecipe = !!event.is_tone_recipe;
            if (typeof event.guest_messages_left === "number") setGuestLeft(event.guest_messages_left);
            if (event.conversation_id) setConversationId(event.conversation_id);
          } else if (event.type === "status") {
            // 後端送來的真實進度，例如 "Searching the manual..."
            setStatusText(event.text);
            setWaiting(true);
          } else if (event.type === "token") {
            answer += event.text;
            setWaiting(false); // 第一個字到了，關掉「...」
            setAiMessage({ role: "ai", content: answer, isToneRecipe });
          } else if (event.type === "done") {
            aiMessageId = event.ai_message_id ?? undefined;
          } else if (event.type === "error") {
            throw new Error(event.message);
          }
        }
      }

      // 結束後補上後端給的 id（Save to Library 需要它）
      setAiMessage({
        role: "ai",
        content: answer || "Sorry, I couldn't come up with an answer. Please try again.",
        id: aiMessageId,
        isToneRecipe,
      });
    } catch (error) {
      if ((error as any)?.name === "AbortError") {
        // User pressed Stop: keep what was written so far, and put the
        // question back in the input box so it's easy to fix and send again.
        setAiMessage({ role: "ai", content: answer ? `${answer}\n\n(Stopped)` : "(Stopped)" });
        setInput(userMsg.content);
        return;
      }
      console.error("Chat error:", error);
      setAiMessage({
        role: "ai",
        content: "Sorry, something went wrong. Please try again in a moment.",
      });
    } finally {
      abortRef.current = null;
      setWaiting(false);
      setStatusText("");
      setLoading(false);
    }
  };

  // ===== stopAnswer: the Stop button =====
  const stopAnswer = () => {
    abortRef.current?.abort();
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
  // Old chats only store the text, not the route. Tone recipes always have these
  // two lines, so use them to show Save to Library on old tone recipes too.
  const looksLikeToneRecipe = (text: string) =>
    text.includes("Chain:") && text.includes("Key settings");

  const loadConversation = async (id: string) => {
    try {
      const { data } = await api.get(`/conversations/${id}`);
      const msgs: Message[] = (data.messages ?? []).map((m: any) => ({
        id: m.id,
        role: (m.role === "assistant" ? "ai" : "user") as "user" | "ai",
        content: m.content,
        isToneRecipe: m.role === "assistant" && looksLikeToneRecipe(m.content ?? ""),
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
    stopAnswer,
    loading,
    waiting,
    statusText,
    isGuest,
    guestLeft,
    scrollRef,
    displayName,
    conversationId,
    startNewConversation,
    loadConversation,
  };
};