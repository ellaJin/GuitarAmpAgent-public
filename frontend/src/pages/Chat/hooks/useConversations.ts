// src/pages/Chat/hooks/useConversations.ts
//這個檔案是用來取得「歷史對話列表」的自訂 Hook。
import { useState, useEffect, useCallback } from "react";
/*這裡使用三個 React Hook：
- useState：保存 conversations
- useEffect：元件載入時自動取得資料
- useCallback：記住 refresh function，避免它每次 render 都重新建立*/
import { api } from "../../../lib/api";
//api 通常是 Axios 設定好的工具。
/** API(application programming interface), which is the bridge 
 * that lets a frontend talk to a backend */
export type Conversation = {
  id: string;
  title: string;
  brand: string | null;
  model: string | null;
  updated_at: string | null;
  message_count: number;
};

export function useConversations() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  // loading: true while the list is being fetched
  // error: a message to show when it fails (before, a failure just left an empty list)
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await api.get<Conversation[]>("/conversations");
      setConversations(data ?? []);
      setError(null);
    } catch (err) {
      console.error("[useConversations] fetch failed:", err);
      setError("Couldn't load your chats.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return { conversations, loading, error, refresh };
}
