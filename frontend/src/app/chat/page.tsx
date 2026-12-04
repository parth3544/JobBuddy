"use client";
import { useState, useRef, useEffect } from "react";
import { api } from "@/lib/api";

interface Message {
  role: "user" | "assistant";
  text: string;
  savedQA?: number;
  isError?: boolean;
  retryText?: string;
}

const SUGGESTED_QUESTIONS = [
  "What skills do I have?",
  "Summarize my work experience",
  "My notice period is 30 days",
  "What jobs have I applied to recently?",
  "I prefer remote work",
  "My expected salary is $120k",
  "Do I know Python?",
  "Am I authorized to work in the US?",
];

export default function ChatPage() {
  const [messages, setMessages] = useState<Message[]>([
    {
      role: "assistant",
      text: "Hey! I'm connected to your profile, resume, and Q&A memory. Ask me anything about your background — or drop a new fact (like your notice period or salary target) and I'll save it automatically.",
    },
  ]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  async function send(text: string = input) {
    const trimmed = text.trim();
    if (!trimmed || loading) return;
    setInput("");
    setMessages((prev) => [...prev, { role: "user", text: trimmed }]);
    setLoading(true);

    try {
      const res = await api.chat.send(trimmed);
      setMessages((prev) => [
        ...prev,
        { role: "assistant", text: res.reply, savedQA: res.saved_qa },
      ]);
    } catch (e) {
      const raw = e instanceof Error ? e.message : "";
      const isServerError = raw === "internal_error" || raw.startsWith("5");
      const displayMsg = isServerError
        ? "Something went wrong on the server. Check that your LLM API key is configured in Settings."
        : raw || "Could not reach the AI agent. Check Settings → LLM Provider.";
      setMessages((prev) => [
        ...prev,
        { role: "assistant", text: displayMsg, isError: true, retryText: trimmed },
      ]);
    } finally {
      setLoading(false);
    }
  }

  function handleKey(e: React.KeyboardEvent) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  }

  return (
    <div className="flex flex-col h-[calc(100dvh-7.5rem)] max-w-4xl mx-auto">
      {/* Agent Header */}
      <div className="bento-card rounded-2xl px-5 py-3.5 mb-4 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <span className="inline-flex h-9 w-9 items-center justify-center rounded-xl bg-[#EEF2FF] text-[#4F46E5] font-display font-bold text-xs">
            AI
          </span>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="font-display text-base font-bold text-[#1E1B2E]">
                Profile Copilot
              </h1>
              <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-[#ECFDF5] text-[11px] font-semibold text-[#059669]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#10B981] animate-pulse" />
                Ready
              </span>
            </div>
            <p className="text-xs text-[#57536E]">
              Ask about your experience or teach me new facts for your applications.
            </p>
          </div>
        </div>
        {messages.length > 1 && (
          <button
            onClick={() => setMessages(messages.slice(0, 1))}
            className="text-xs font-medium text-[#57536E] hover:text-[#1E1B2E] px-2.5 py-1.5 rounded-xl hover:bg-[#F2ECE1] transition-colors shrink-0"
          >
            New thread
          </button>
        )}
      </div>

      {/* Suggested prompts */}
      {messages.length === 1 && (
        <div className="mb-4 flex flex-wrap gap-2">
          {SUGGESTED_QUESTIONS.map((q) => (
            <button
              key={q}
              onClick={() => send(q)}
              className="text-xs font-medium px-3.5 py-1.5 bg-[#FFFDF9] border border-[#E5DEC9] rounded-full text-[#57536E] hover:border-[#4F46E5] hover:text-[#4F46E5] hover:bg-[#EEF2FF]/50 transition-all shadow-sm"
            >
              {q}
            </button>
          ))}
        </div>
      )}

      {/* Message stream */}
      <div className="flex-1 overflow-y-auto space-y-4 pb-4 pr-1">
        {messages.map((msg, i) => (
          <div
            key={i}
            className={`flex gap-2.5 ${msg.role === "user" ? "justify-end" : "justify-start"}`}
          >
            {msg.role === "assistant" && (
              <span
                className={`mt-1 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-xl text-[11px] font-bold ${
                  msg.isError
                    ? "bg-rose-100 text-rose-700"
                    : "bg-[#EEF2FF] text-[#4F46E5]"
                }`}
              >
                {msg.isError ? "!" : "JB"}
              </span>
            )}

            <div
              className={`max-w-[90%] sm:max-w-[78%] rounded-2xl px-4 py-3 text-sm leading-relaxed whitespace-pre-wrap ${
                msg.role === "user"
                  ? "bg-[#4F46E5] text-white rounded-br-sm shadow-sm"
                  : msg.isError
                  ? "bg-rose-50 border border-rose-200 text-rose-900 rounded-bl-sm"
                  : "bento-card text-[#1E1B2E] rounded-bl-sm"
              }`}
            >
              {msg.text}

              {/* Embedded Tool Execution Card for Auto-Saved Q&A */}
              {msg.savedQA ? (
                <div className="mt-3 pt-2.5 border-t border-[#E5DEC9] flex items-center justify-between gap-3">
                  <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-[#ECFDF5] border border-emerald-200 text-xs font-medium text-[#059669]">
                    <span>✓</span>
                    <span>
                      Memory tool: saved {msg.savedQA} new Q&amp;A pair
                      {msg.savedQA !== 1 ? "s" : ""}
                    </span>
                  </div>
                </div>
              ) : null}

              {/* Retry action on error */}
              {msg.isError && msg.retryText && (
                <div className="mt-2.5">
                  <button
                    onClick={() => send(msg.retryText)}
                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-white border border-rose-300 text-xs font-semibold text-rose-700 hover:bg-rose-100 transition-colors"
                  >
                    ↻ Retry
                  </button>
                </div>
              )}
            </div>
          </div>
        ))}

        {loading && (
          <div className="flex gap-2.5 justify-start">
            <span className="mt-1 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-[#EEF2FF] text-[#4F46E5] text-[11px] font-bold">
              JB
            </span>
            <div className="bento-card rounded-2xl rounded-bl-sm px-4 py-3 flex items-center gap-3">
              <span className="flex gap-1">
                <span className="w-1.5 h-1.5 bg-[#4F46E5] rounded-full animate-bounce [animation-delay:0ms]" />
                <span className="w-1.5 h-1.5 bg-[#4F46E5] rounded-full animate-bounce [animation-delay:150ms]" />
                <span className="w-1.5 h-1.5 bg-[#4F46E5] rounded-full animate-bounce [animation-delay:300ms]" />
              </span>
              <span className="text-xs font-medium text-[#57536E]">
                Searching profile &amp; memory…
              </span>
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {/* Floating Composer */}
      <div className="bento-card rounded-2xl p-2.5 mt-1">
        <div className="flex items-end gap-2">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKey}
            placeholder="Ask something or tell me a fact about yourself…"
            rows={1}
            className="flex-1 bg-transparent border-0 px-3 py-2 text-sm text-[#1E1B2E] resize-none focus:outline-none focus:shadow-none"
          />
          <button
            onClick={() => send()}
            disabled={!input.trim() || loading}
            className="px-4 py-2 bg-[#4F46E5] text-white rounded-xl text-xs font-semibold hover:bg-[#4338CA] disabled:opacity-40 transition-all shrink-0"
          >
            Send ↑
          </button>
        </div>
        <div className="flex items-center justify-between px-3 pt-1 pb-0.5 text-[11px] text-[#7E7994]">
          <span>Enter to send · Shift+Enter for new line</span>
        </div>
      </div>
    </div>
  );
}
