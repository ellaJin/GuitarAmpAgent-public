// /src/pages/Chat/Chat.tsx
//第 1～25 行：匯入
//CSS 樣式檔（6 個）
//小元件：ChatSidebar（側邊欄）、IngestionBanner（文件處理進度條）、MessageActions（Copy / Save 按鈕）
//hook：useChatLogic（剛才那個）、useIngestionJob、useConversations
import React, { useState, useEffect } from "react";
import ReactMarkdown from "react-markdown";

// styles
import "./styles/ChatLayout.css";
import "./styles/ChatTheme.css";
import "./styles/ChatSidebar.css";
import "./styles/MessageActions.css";
import "./styles/ChatBubbleAlign.css";
import "./styles/ChatMessageStyle.css";

// components
import ChatSidebar from "./components/ChatSidebar";
import IngestionBanner from "./components/IngestionBanner";
import MessageActions from "./components/MessageActions";

// ✅ chat logic
import { useChatLogic } from "./useChatLogic";
import { useIngestionJob } from "../../hooks/useIngestionJob";
import { useConversations } from "./hooks/useConversations";

import { AbstractGuitarIcon, MenuIcon } from "../../components/Icons";

// ✅ Settings Panel
import SettingsPanel from "../Setting/SettingsPanel";

export default function Chat() {
  //第 27～30 行：這個頁面自己的狀態
  const [isSidebarOpen, setIsSidebarOpen] = useState(true); // 側邊欄開關
  const [settingsOpen, setSettingsOpen] = useState(false); // 設定面板
  const [showScrollBtn, setShowScrollBtn] = useState(false); // 回到底部按鈕

  const {
    messages, input, setInput, handleSend, stopAnswer, loading, waiting, statusText, isGuest, guestLeft, scrollRef, displayName,
    conversationId, startNewConversation, loadConversation,
  } = useChatLogic();

  const {
    conversations,
    loading: conversationsLoading,
    error: conversationsError,
    refresh: refreshConversations,
  } = useConversations();

  useEffect(() => {
    if (conversationId) refreshConversations();
  }, [conversationId, refreshConversations]);

  const jobId = localStorage.getItem("ingestion_job_id");
  const { job } = useIngestionJob(jobId);

  const onToggleSidebar = () => setIsSidebarOpen((p) => !p);

  // ✅ 監聽訊息區滾動，決定是否顯示「回到底部」按鈕
  const handleMessagesScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    setShowScrollBtn(distanceFromBottom > 200);
  };

  // ✅ 平滑滾動到底部
  const scrollToBottom = () => {
    scrollRef.current?.scrollTo({
      top: scrollRef.current.scrollHeight,
      behavior: "smooth",
    });
  };

  return (
    <div className="chat-layout-root">
      {/* 左側 Sidebar */}
      {isSidebarOpen && (
        <ChatSidebar
          onToggleSidebar={onToggleSidebar}
          displayName={displayName}
          onOpenSettings={() => setSettingsOpen(true)}
          conversations={conversations}
          conversationsLoading={conversationsLoading}
          conversationsError={conversationsError}
          onRetryConversations={refreshConversations}
          activeConversationId={conversationId}
          onNewChat={startNewConversation}
          onSelectConversation={loadConversation}
        />
      )}

      {/* 右側主區 */}
      <section className="chat-right-panel">
        {/* Header */}
        <header className="chat-header">
          <div className="chat-header-left">
            {!isSidebarOpen && (
              <button
                type="button"
                className="sidebar-open-trigger"
                onClick={onToggleSidebar}
                aria-label="Open sidebar"
              >
                <MenuIcon size={20} />
              </button>
            )}
            <div className="chat-title">GuitarFX AI Assistant</div>
          </div>

          <div className="chat-header-right">
            <button
              type="button"
              onClick={() => setSettingsOpen(true)}
              aria-label="Open settings"
              className="sidebar-open-trigger"
            >
              <AbstractGuitarIcon size={40} />
            </button>
          </div>
        </header>

        {/* 中間內容區 */}
        <div
          className="chat-messages"
          ref={scrollRef}
          onScroll={handleMessagesScroll}
        >
          <IngestionBanner job={job} />

          {messages.length === 0 && (
            <div className="welcome-container">
              <h1 className="welcome-text">
                Hi, <span className="highlight-name">{displayName}</span>
              </h1>
              <div className="welcome-sub">How can I help you today?</div>
            </div>
          )}

          {/* ✅ Messages */}
          {messages.map((msg, idx) => {
            const role = (msg as any).role;
            const content = (msg as any).content ?? "";
            const id = (msg as any).id ?? idx;

            const isUser = role === "user";
            const isAI = !isUser;

            // ✅ 找前一條用戶訊息（AI 回應的上一條）
            const prevUserMessage = isAI
              ? messages
                  .slice(0, idx)
                  .reverse()
                  .find((m) => (m as any).role === "user")
              : null;
            const prevUserContent = prevUserMessage
              ? (prevUserMessage as any).content ?? ""
              : "";

            return (
              <div key={id} className={`message-row ${role} ${isAI ? "has-actions" : ""}`}>
                {isAI && <div className="avatar-mini">🤖</div>}

                {/* AI answers come back as Markdown (##, **bold**, lists), so render them; user text stays plain */}
                <div className={`message-bubble ${role}`}>
                  {/* Tone recipes are plain text with their own line breaks and spaces,
                      so show them as-is. Other AI answers are Markdown. */}
                  {isAI && !(msg.isToneRecipe || content.startsWith("Song:")) ? (
                    <ReactMarkdown>{content}</ReactMarkdown>
                  ) : isAI ? (
                    <div style={{ whiteSpace: "pre-wrap" }}>{content}</div>
                  ) : (
                    content
                  )}
                </div>

                {/* ✅ Copy/Save 放在 AI 回覆外面右下 */}
                {isAI && (
                  <div className="msg-actions-outside">
                    <MessageActions
                      content={content}
                      messageId={String(id)}
                      userMessage={prevUserContent}
                      isToneRecipe={(msg as any).isToneRecipe ?? false}
                      isGuest={isGuest}
                    />
                  </div>
                )}
              </div>
            );
          })}

          {/* ✅ Loading bubble */}
          {waiting && (
            <div className="message-row ai">
              <div className="avatar-mini">🤖</div>
              <div className="message-bubble ai typing">
                {/* What the AI is doing now, so users know it isn't frozen */}
                {statusText && <span className="typing-status">{statusText}</span>}
                <span className="dot">.</span>
                <span className="dot">.</span>
                <span className="dot">.</span>
              </div>
            </div>
          )}
        </div>

        {/* ✅ 回到底部按鈕 */}
        {showScrollBtn && (
          <button
            type="button"
            className="scroll-to-bottom-btn"
            onClick={scrollToBottom}
            aria-label="Scroll to bottom"
          >
            ↓
          </button>
        )}

        {/* 底部輸入區 */}
        <footer className="chat-input-area">
          {/* Guest mode: chats aren't saved, and messages are limited */}
          {isGuest && (
            <div className="guest-banner">
              Guest mode (demo device) · chats aren't saved
              {guestLeft !== null && <> · {guestLeft} messages left</>} ·{" "}
              <a href="/register">Sign up</a>
            </div>
          )}
          <div className="input-wrapper">
            <input
              className="chat-input"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") handleSend();
              }}
              placeholder="Ask me anything about your gear..."
            />
            {/* While the AI is answering, Send turns into Stop */}
            {loading ? (
              <button
                className="send-btn stop-btn"
                onClick={stopAnswer}
                type="button"
                aria-label="Stop answering"
                title="Stop"
              >
                <span className="stop-square" />
              </button>
            ) : (
              <button className="send-btn" onClick={handleSend} disabled={!input.trim()}>
                Send
              </button>
            )}
          </div>
        </footer>
      </section>

      <SettingsPanel open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </div>
  );
}