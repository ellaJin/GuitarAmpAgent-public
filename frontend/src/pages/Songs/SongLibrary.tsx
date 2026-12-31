// src/pages/Songs/SongLibrary.tsx
import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import "./SongLibrary.css";
import { useSongLibrary } from "./useSongLibrary";

function formatDate(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export default function SongLibrary() {
  const navigate = useNavigate();
  const {
    filteredSongs,
    searchQuery,
    setSearchQuery,
    selectedSong,
    loading,
    detailLoading,
    selectSong,
    deleteSong,
    updateSong,
    downloadSong,
  } = useSongLibrary();

  const [editingName, setEditingName] = useState(false);
  const [nameInput, setNameInput] = useState("");
  const [notesInput, setNotesInput] = useState("");
  const [editingNotes, setEditingNotes] = useState(false);

  // 是否正在編輯模式（Edit 按鈕觸發）
  const [editMode, setEditMode] = useState(false);
  const [editRawText, setEditRawText] = useState("");

  const handleSelectSong = async (id: string) => {
    setEditingName(false);
    setEditingNotes(false);
    setEditMode(false);
    await selectSong(id);
  };

  const handleEditName = () => {
    if (!selectedSong) return;
    setNameInput(selectedSong.name);
    setEditingName(true);
  };

  const handleSaveName = async () => {
    if (!selectedSong) return;
    const ok = await updateSong(selectedSong.id, { name: nameInput.trim() || selectedSong.name });
    if (!ok) {
      window.alert("Couldn't save the name. Please try again.");
      return; // stay in edit mode so nothing is lost
    }
    setEditingName(false);
  };

  const handleEditNotes = () => {
    if (!selectedSong) return;
    setNotesInput(selectedSong.notes ?? "");
    setEditingNotes(true);
  };

  const handleSaveNotes = async () => {
    if (!selectedSong) return;
    const ok = await updateSong(selectedSong.id, { notes: notesInput });
    if (!ok) {
      window.alert("Couldn't save your notes. Please try again.");
      return;
    }
    setEditingNotes(false);
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm("Delete this song from the library?")) return;
    await deleteSong(id);
  };

  // Edit 按鈕：進入編輯 AI 回應內容模式
  const handleEdit = () => {
    if (!selectedSong) return;
    setEditRawText(selectedSong.raw_text);
    // Load this song's notes too. Before, the notes box could show the previous song's notes.
    setNotesInput(selectedSong.notes ?? "");
    setEditMode(true);
  };

  // Cancel: leave edit mode without saving
  const handleCancelEdit = () => {
    setEditMode(false);
    setEditingNotes(false);
  };

  // Save 按鈕：儲存編輯後的內容
  const handleSave = async () => {
    if (!selectedSong) return;
    // Always save the notes box in edit mode. Before, notes typed here were thrown away
    // because this only saved them when editingNotes was true (it's false in edit mode).
    const ok = await updateSong(selectedSong.id, {
      notes: notesInput,
      raw_text: editRawText,
    });
    if (!ok) {
      window.alert("Couldn't save your changes. Please try again.");
      return;
    }
    setEditMode(false);
    setEditingNotes(false);
  };

  // Download 按鈕
  const handleDownload = () => {
    if (!selectedSong) return;
    downloadSong(selectedSong);
  };

  return (
    <div className="songs-root">
      {/* Left: list */}
      <div className="songs-list-panel">
        <div className="songs-list-header">
          <span className="songs-list-title">Song Library</span>
          <button className="songs-back-btn" onClick={() => navigate("/chat")}>
            ← Back to Chat
          </button>
        </div>

        {/* Search Bar */}
        <div className="songs-search-wrapper">
          <span className="songs-search-icon">🔍</span>
          <input
            className="songs-search-input"
            type="text"
            placeholder="Search songs..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
          {searchQuery && (
            <button className="songs-search-clear" onClick={() => setSearchQuery("")}>
              ✕
            </button>
          )}
        </div>

        <div className="songs-list-scroll">
          {loading && <div className="songs-empty">Loading...</div>}
          {!loading && filteredSongs.length === 0 && (
            <div className="songs-empty">
              {searchQuery ? "No songs match your search." : 'No songs saved yet. Use "Save to Library" on an AI response.'}
            </div>
          )}
          {filteredSongs.map((s) => (
            <button
              key={s.id}
              className={`song-list-item${selectedSong?.id === s.id ? " active" : ""}`}
              onClick={() => handleSelectSong(s.id)}
              type="button"
            >
              <span className="song-item-name">{s.name}</span>
              <span className="song-item-meta">
                {s.brand && s.model ? `${s.brand} ${s.model} · ` : ""}
                {formatDate(s.created_at)}
              </span>
            </button>
          ))}
        </div>
      </div>

      {/* Right: detail */}
      <div className="songs-detail-panel">
        {!selectedSong && !detailLoading && (
          <div className="songs-detail-empty">Select a song to view details</div>
        )}

        {detailLoading && (
          <div className="songs-detail-empty">Loading...</div>
        )}

        {selectedSong && !detailLoading && (
          <div className="songs-detail-scroll">
            {/* Header: name + actions */}
            <div className="songs-detail-header">
              <div>
                <div className="songs-detail-name-row">
                  {editingName ? (
                    <>
                      <input
                        className="songs-detail-name-input"
                        value={nameInput}
                        onChange={(e) => setNameInput(e.target.value)}
                        autoFocus
                        onKeyDown={(e) => {
                          if (e.key === "Enter") handleSaveName();
                          if (e.key === "Escape") setEditingName(false);
                        }}
                      />
                      <button className="songs-save-btn" onClick={handleSaveName}>Save</button>
                      <button className="songs-cancel-btn" onClick={() => setEditingName(false)}>Cancel</button>
                    </>
                  ) : (
                    <>
                      <span className="songs-detail-name">{selectedSong.name}</span>
                      <button className="songs-edit-btn" onClick={handleEditName}>Rename</button>
                    </>
                  )}
                </div>
                {selectedSong.brand && selectedSong.model && (
                  <div className="songs-detail-device">{selectedSong.brand} {selectedSong.model}</div>
                )}
                <div className="songs-detail-date">Saved {formatDate(selectedSong.created_at)}</div>
              </div>

              {/* Action buttons: Edit, Save, Download, Delete */}
              <div className="songs-action-btns">
                {!editMode ? (
                  <button className="songs-edit-action-btn" onClick={handleEdit} type="button">
                    Edit
                  </button>
                ) : (
                  <>
                    <button className="songs-save-action-btn" onClick={handleSave} type="button">
                      Save changes
                    </button>
                    <button className="songs-cancel-btn" onClick={handleCancelEdit} type="button">
                      Cancel
                    </button>
                  </>
                )}
                <button className="songs-download-btn" onClick={handleDownload} type="button">
                  Download
                </button>
                <button
                  className="songs-delete-btn"
                  onClick={() => handleDelete(selectedSong.id)}
                  type="button"
                >
                  Delete
                </button>
              </div>
            </div>

            {/* Notes */}
            <div className="songs-notes-label">Notes</div>
            {editingNotes || editMode ? (
              <>
                <textarea
                  className="songs-notes-textarea"
                  value={notesInput}
                  onChange={(e) => setNotesInput(e.target.value)}
                  placeholder="Add your notes..."
                  autoFocus={editingNotes && !editMode}
                />
                {!editMode && (
                  <div className="songs-notes-actions">
                    <button className="songs-save-btn" onClick={handleSaveNotes}>Save</button>
                    <button className="songs-cancel-btn" onClick={() => setEditingNotes(false)}>Cancel</button>
                  </div>
                )}
              </>
            ) : (
              <>
                <textarea
                  className="songs-notes-textarea"
                  value={selectedSong.notes ?? ""}
                  readOnly
                  placeholder="No notes. Click to add..."
                  onClick={handleEditNotes}
                  style={{ cursor: "pointer" }}
                />
              </>
            )}

            {/* AI response */}
            {editMode ? (
              <textarea
                className="songs-notes-textarea"
                style={{ minHeight: "400px", fontFamily: "monospace", fontSize: "13px" }}
                value={editRawText}
                onChange={(e) => setEditRawText(e.target.value)}
                placeholder="Edit AI response..."
              />
            ) : (
              <div className="songs-markdown-body">
                <ReactMarkdown>{selectedSong.raw_text}</ReactMarkdown>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}