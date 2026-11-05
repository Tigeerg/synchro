import { useEffect, useRef, useState } from "react";
import {
  clearTokens,
  createConversation,
  deleteConversation,
  fetchConversation,
  fetchConversations,
  fetchModels,
  streamMessage,
} from "../api/client";
import type { Conversation, Message, ModelInfo, User } from "../api/types";
import { ApiKeysPanel } from "./ApiKeysPanel";

export function Chat({ user, onLogout }: { user: User; onLogout: () => void }) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [model, setModel] = useState("deepseek-v4-pro");
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [showKeys, setShowKeys] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  async function loadConversations() {
    try {
      setConversations(await fetchConversations());
    } catch {
      setConversations([]);
    }
  }

  useEffect(() => {
    fetchModels()
      .then((m) => {
        setModels(m);
        if (m.length > 0) setModel(m[0].id);
      })
      .catch(() => {});
    loadConversations();
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function openConversation(id: number) {
    setActiveId(id);
    try {
      const detail = await fetchConversation(id);
      setMessages(detail.messages);
      if (detail.model) setModel(detail.model);
    } catch {
      setMessages([]);
    }
  }

  async function newConversation() {
    try {
      const conv = await createConversation();
      setConversations((c) => [conv, ...c]);
      setActiveId(conv.id);
      setMessages([]);
    } catch {
      /* ignore */
    }
  }

  async function removeConversation(id: number) {
    await deleteConversation(id);
    if (activeId === id) {
      setActiveId(null);
      setMessages([]);
    }
    loadConversations();
  }

  async function send() {
    const text = input.trim();
    if (!text || streaming) return;
    setInput("");

    let convId = activeId;
    if (convId === null) {
      try {
        const conv = await createConversation();
        setConversations((c) => [conv, ...c]);
        setActiveId(conv.id);
        convId = conv.id;
      } catch {
        return;
      }
    }

    const now = new Date().toISOString();
    const userMsg: Message = {
      id: Date.now(),
      role: "user",
      content: text,
      model: null,
      created_at: now,
    };
    const assistantId = Date.now() + 1;
    const assistantMsg: Message = {
      id: assistantId,
      role: "assistant",
      content: "",
      model,
      created_at: now,
    };
    setMessages((m) => [...m, userMsg, assistantMsg]);
    setStreaming(true);

    try {
      for await (const delta of streamMessage(convId, text, model)) {
        setMessages((m) =>
          m.map((msg) =>
            msg.id === assistantId ? { ...msg, content: msg.content + delta } : msg
          )
        );
      }
    } catch (e) {
      const errText = e instanceof Error ? e.message : "Неизвестная ошибка";
      setMessages((m) =>
        m.map((msg) =>
          msg.id === assistantId
            ? { ...msg, content: msg.content + `\n\n[ошибка: ${errText}]` }
            : msg
        )
      );
    } finally {
      setStreaming(false);
      loadConversations();
    }
  }

  function logout() {
    clearTokens();
    onLogout();
  }

  if (showKeys) {
    return <ApiKeysPanel onClose={() => setShowKeys(false)} />;
  }

  return (
    <div className="flex h-screen bg-slate-50">
      {/* Сайдбар */}
      <aside className="flex w-64 flex-col border-r border-slate-200 bg-white">
        <div className="flex items-center justify-between border-b border-slate-200 p-4">
          <span className="font-semibold text-slate-900">Synchro</span>
          <button
            onClick={() => setShowKeys(true)}
            className="text-xs text-slate-400 hover:text-indigo-600"
            title="Ключи устройств"
          >
            🔑
          </button>
        </div>

        <div className="p-3">
          <button
            onClick={newConversation}
            className="w-full rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700"
          >
            + Новый чат
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-2">
          {conversations.map((c) => (
            <div
              key={c.id}
              onClick={() => openConversation(c.id)}
              className={`group flex cursor-pointer items-center justify-between rounded-lg px-3 py-2 text-sm ${
                c.id === activeId ? "bg-indigo-50 text-indigo-700" : "text-slate-700 hover:bg-slate-100"
              }`}
            >
              <span className="truncate">{c.title}</span>
              <button
                onClick={(e) => {
                  e.stopPropagation();
                  removeConversation(c.id);
                }}
                className="hidden text-xs text-slate-400 hover:text-red-500 group-hover:block"
              >
                ✕
              </button>
            </div>
          ))}
        </div>

        <div className="border-t border-slate-200 p-3">
          <p className="mb-2 truncate text-xs text-slate-400">{user.email}</p>
          <button
            onClick={logout}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-700 hover:bg-slate-100"
          >
            Выйти
          </button>
        </div>
      </aside>

      {/* Основная область */}
      <main className="flex flex-1 flex-col">
        <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3">
          <select
            value={model}
            onChange={(e) => setModel(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm outline-none focus:border-indigo-500"
          >
            {models.map((m) => (
              <option key={m.id} value={m.id}>
                {m.id}
              </option>
            ))}
          </select>
          {streaming && <span className="text-xs text-indigo-500">Печатает…</span>}
        </div>

        <div className="flex-1 overflow-y-auto p-6">
          {messages.length === 0 ? (
            <div className="flex h-full items-center justify-center text-sm text-slate-400">
              Начните диалог — напишите сообщение ниже.
            </div>
          ) : (
            <div className="mx-auto max-w-3xl space-y-4">
              {messages.map((m) => (
                <div
                  key={m.id}
                  className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}
                >
                  <div
                    className={`max-w-[80%] whitespace-pre-wrap rounded-2xl px-4 py-2.5 text-sm ${
                      m.role === "user"
                        ? "bg-indigo-600 text-white"
                        : "border border-slate-200 bg-white text-slate-800"
                    }`}
                  >
                    {m.content || (m.role === "assistant" && streaming ? "…" : "")}
                  </div>
                </div>
              ))}
              <div ref={bottomRef} />
            </div>
          )}
        </div>

        <div className="border-t border-slate-200 bg-white p-4">
          <div className="mx-auto flex max-w-3xl gap-2">
            <textarea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  send();
                }
              }}
              rows={1}
              placeholder="Сообщение…"
              className="max-h-40 flex-1 resize-none rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
            />
            <button
              onClick={send}
              disabled={streaming || !input.trim()}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-40"
            >
              Отправить
            </button>
          </div>
        </div>
      </main>
    </div>
  );
}
