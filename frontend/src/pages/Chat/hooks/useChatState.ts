//src/pages/Chat/hooks/useChatState.ts
import { useEffect, useState } from "react";
/**這裡使用兩個 React Hook：
- useState：儲存聊天訊息
- useEffect：當訊息改變時執行某些動作 */
type ChatRole = "user" | "assistant"; //這表示 ChatRole 只能是兩個字串其中之一
export type ChatMessage = {
  id: string;
  role: ChatRole;
  content: string;
  createdAt: number;
};

function createId() {
  return `${Date.now()}_${Math.random().toString(16).slice(2)}`;
}

export function useChatState(storageKey = "chat_messages_v1") {
  const [messages, setMessages] = useState<ChatMessage[]>(() => {
    try {
      const raw = localStorage.getItem(storageKey);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(messages));
    } catch {}
  }, [messages, storageKey]);

  function addUserMessage(content: string) {
    const msg: ChatMessage = {
      id: createId(),
      role: "user",
      content,
      createdAt: Date.now(),
    };
    setMessages((prev) => [...prev, msg]); //prev 代表目前舊的訊息陣列。
    return msg; //這讓呼叫這個 function 的地方可以取得剛建立的訊息
  }

  function addAssistantMessage(content: string) {
    const msg: ChatMessage = {
      id: createId(),
      role: "assistant", //會建立一則「AI 回覆」訊息
      content,
      createdAt: Date.now(),
    };
    setMessages((prev) => [...prev, msg]);
    return msg;
  }

  function clearMessages() {
    setMessages([]);
  }
/*把功能提供給其他檔案*/
  return { messages, setMessages, addUserMessage, addAssistantMessage, clearMessages };
}

/*useState  → 管理目前訊息
useEffect → 訊息改變時保存資料
localStorage → 讓重新整理後訊息仍然存在
custom hook → 把聊天邏輯集中管理，讓 Chat.tsx 不會太混亂*/