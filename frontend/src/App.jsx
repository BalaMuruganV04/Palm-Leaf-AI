import { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  Check,
  CheckCircle2,
  ChevronDown,
  CircleAlert,
  Copy,
  Database,
  Download,
  ShieldCheck,
  Sparkles,
  Table2,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";

const DEFAULT_MODELS = ["gemini-2.5-flash", "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.7-flash"];

const STARTERS = [
  "Top 10 products by sales revenue",
  "Monthly sales trend for the latest year",
  "Which territories have the most customers?",
  "Employee headcount by department",
];

const formatTime = () => new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

function downloadCsv(columns, rows, filename) {
  const cell = (v) => {
    const s = v == null ? "" : String(v);
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const csv = [columns, ...rows.map((r) => columns.map((c) => r[c]))]
    .map((line) => line.map(cell).join(","))
    .join("\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

/* A palm-leaf folio with its two binding holes */
function LeafMark({ className = "w-8" }) {
  return (
    <svg viewBox="0 0 40 18" className={className} aria-hidden="true">
      <rect width="40" height="18" rx="9" className="fill-frond" />
      <path d="M5 6h30M5 12h30" className="stroke-deep/40" strokeWidth="1" />
      <circle cx="13" cy="9" r="2" className="fill-deep" />
      <circle cx="27" cy="9" r="2" className="fill-deep" />
    </svg>
  );
}

function FormattedText({ text }) {
  return (
    <div className="max-w-[70ch] space-y-2 text-[15.5px] leading-relaxed">
      {(text || "").split("\n").filter((l) => l.trim()).map((line, i) => (
        <p key={i} className="whitespace-pre-wrap">
          {line.split(/(\*\*[^*]+\*\*)/g).map((part, j) =>
            part.startsWith("**") && part.endsWith("**") ? (
              <strong key={j} className="font-semibold">{part.slice(2, -2)}</strong>
            ) : (
              part
            )
          )}
        </p>
      ))}
    </div>
  );
}

function IconButton({ label, active, onClick, children }) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      aria-pressed={active}
      onClick={onClick}
      className={`rounded-md p-1.5 hover:bg-mist hover:text-deep ${active ? "bg-mist text-deep" : "text-muted"}`}
    >
      {children}
    </button>
  );
}

function ResultPanel({ msg, idx }) {
  const hasRows = msg.columns?.length > 0 && msg.rows?.length > 0;
  const [tab, setTab] = useState(hasRows ? "table" : "sql");
  if (!hasRows && !msg.sql) return null;

  const tabs = [
    hasRows && ["table", `Results (${msg.rows.length}${msg.truncated ? "+" : ""})`],
    msg.sql && ["sql", "SQL"],
  ].filter(Boolean);

  return (
    <div className="mt-5 overflow-hidden rounded-2xl border border-line bg-white shadow-sm shadow-deep/5">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-paper/60 px-3">
        <div className="flex gap-4">
          {tabs.map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`-mb-px border-b-2 py-2.5 text-sm font-medium ${tab === id ? "border-leaf text-deep" : "border-transparent text-muted hover:text-ink"
                }`}
            >
              {id === "table" && <Table2 className="mr-1.5 inline-block h-3.5 w-3.5" />}
              {label}
            </button>
          ))}
        </div>
        {hasRows && (
          <button
            type="button"
            onClick={() => downloadCsv(msg.columns, msg.rows, `query_result_${idx}.csv`)}
            className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-sm text-muted hover:bg-mist hover:text-deep"
          >
            <Download className="h-4 w-4" /> Download CSV
          </button>
        )}
      </div>

      {tab === "table" ? (
        <div className="max-h-96 overflow-auto">
          <table className="w-full min-w-max text-left text-[13.5px] tabular-nums">
            <thead className="sticky top-0 bg-mist text-deep">
              <tr>
                {msg.columns.map((col) => (
                  <th key={col} className={`whitespace-nowrap px-3 py-2 font-semibold ${typeof msg.rows[0][col] === "number" ? "text-right" : ""}`}>
                    {col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {msg.rows.map((row, r) => (
                <tr key={r} className="border-t border-mist hover:bg-paper">
                  {msg.columns.map((col) => (
                    <td key={col} className={`whitespace-nowrap px-3 py-1.5 ${typeof row[col] === "number" ? "text-right" : ""}`}>
                      {row[col] == null ? <span className="italic text-muted">NULL</span> : String(row[col])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <pre className="max-h-96 overflow-auto bg-deep p-4 font-mono text-xs leading-relaxed text-mist">{msg.sql}</pre>
      )}
    </div>
  );
}

export default function App() {
  const [info, setInfo] = useState({ server: "TRUCSPF59WR6F", database: "AdventureWorks2025", user: "ai_agent", models: DEFAULT_MODELS });
  const [model, setModel] = useState(DEFAULT_MODELS[0]);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [copiedIdx, setCopiedIdx] = useState(null);
  const [votes, setVotes] = useState({});
  const [connectionState, setConnectionState] = useState("checking");
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const modelMenuRef = useRef(null);
  const bottomRef = useRef(null);
  const inputRef = useRef(null);
  const chatId = useRef(0);

  useEffect(() => {
    fetch("/api/info")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!data) {
          setConnectionState("offline");
          return;
        }
        setInfo((prev) => ({ ...prev, ...data }));
        if (data.models?.length) setModel(data.models[0]);
        setConnectionState("connected");
      })
      .catch(() => setConnectionState("offline"));
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [input, messages.length]);

  useEffect(() => {
    function closeModelMenu(event) {
      if (!modelMenuRef.current?.contains(event.target)) {
        setModelMenuOpen(false);
      }
    }

    document.addEventListener("mousedown", closeModelMenu);
    return () => document.removeEventListener("mousedown", closeModelMenu);
  }, []);

  async function handleSend(text = input) {
    const question = text.trim();
    if (!question || loading) return;
    const id = chatId.current;
    const history = messages.map((m) => ({ role: m.role, content: m.content, sql: m.sql || "" }));
    setMessages((prev) => [...prev, { role: "user", content: question, time: formatTime() }]);
    setInput("");
    setLoading(true);

    let reply;
    try {
      const res = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, model, history }),
      });
      const responseText = await res.text();
      let data = {};

      if (responseText.trim()) {
        try {
          data = JSON.parse(responseText);
        } catch {
          throw new Error(`The API returned an invalid response (HTTP ${res.status}).`);
        }
      }

      if (!res.ok) {
        const message = data.detail || data.error || `HTTP ${res.status}`;
        throw new Error(message);
      }

      reply = {
        content: data.answer || (typeof data.detail === "string" ? data.detail : "No response received."),
        sql: data.sql || "",
        columns: data.columns || [],
        rows: data.rows || [],
        truncated: Boolean(data.truncated),
      };
    } catch (err) {
      reply = { content: `Couldn't complete the request: ${err.message} Check that the API is running, then ask again.` };
    }
    if (id !== chatId.current) return; // chat was cleared while waiting
    setMessages((prev) => [...prev, { role: "assistant", time: formatTime(), ...reply }]);
    setLoading(false);
  }

  function newChat() {
    chatId.current += 1;
    setMessages([]);
    setVotes({});
    setCopiedIdx(null);
    setLoading(false);
  }

  async function handleCopy(text, idx) {
    try {
      await navigator.clipboard.writeText(text || "");
      setCopiedIdx(idx);
      setTimeout(() => setCopiedIdx(null), 1500);
    } catch {
      /* clipboard blocked: leave the icon unchanged */
    }
  }

  const started = messages.length > 0;

  const composer = (
    <div className="mx-auto w-full max-w-3xl">
      <div className="rounded-3xl border border-line bg-white p-3 shadow-xl shadow-deep/5 transition focus-within:border-leaf focus-within:shadow-deep/10">
        <textarea
          ref={inputRef}
          rows={1}
          value={input}
          aria-label="Your question"
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              handleSend();
            }
          }}
          placeholder="Ask a question about your data"
          className="w-full resize-none bg-transparent px-2 py-1 text-base outline-none placeholder:text-muted focus-visible:outline-none"
        />
        <div className="mt-2 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="hidden text-xs text-muted sm:inline">Model</span>
            <div ref={modelMenuRef} className="relative">
              <button
                type="button"
                aria-haspopup="listbox"
                aria-expanded={modelMenuOpen}
                aria-label={`Selected model: ${model}`}
                onClick={() => setModelMenuOpen((open) => !open)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") setModelMenuOpen(false);
                }}
                className={`inline-flex min-w-44 items-center justify-between gap-3 rounded-full border px-3 py-1.5 text-sm font-medium transition ${modelMenuOpen
                  ? "border-leaf bg-white text-deep shadow-md shadow-deep/10"
                  : "border-transparent bg-mist text-deep hover:border-line hover:bg-white"
                  }`}
              >
                <span className="truncate">{model}</span>
                <ChevronDown className={`h-4 w-4 shrink-0 text-muted transition-transform ${modelMenuOpen ? "rotate-180" : ""}`} />
              </button>
              {modelMenuOpen && (
                <div
                  role="listbox"
                  aria-label="Choose a model"
                  className="absolute bottom-full left-0 z-30 mb-2 w-64 overflow-hidden rounded-2xl border border-line bg-white p-1.5 shadow-xl shadow-deep/15 sm:bottom-auto sm:top-full sm:mt-2"
                >
                  <p className="px-3 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted">Choose model</p>
                  {(info.models || DEFAULT_MODELS).map((modelName) => (
                    <button
                      key={modelName}
                      type="button"
                      role="option"
                      aria-selected={model === modelName}
                      onClick={() => {
                        setModel(modelName);
                        setModelMenuOpen(false);
                      }}
                      className={`flex w-full items-center justify-between rounded-xl px-3 py-2 text-left text-sm transition ${model === modelName ? "bg-mist font-semibold text-deep" : "text-ink hover:bg-paper"
                        }`}
                    >
                      {modelName}
                      {model === modelName && <Check className="h-4 w-4 text-leaf" />}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
          <button
            type="button"
            aria-label="Send question"
            onClick={() => handleSend()}
            disabled={loading || !input.trim()}
            className="grid h-9 w-9 place-items-center rounded-full bg-deep text-white hover:bg-leaf disabled:bg-line"
          >
            <ArrowUp className="h-5 w-5" />
          </button>
        </div>
      </div>
      <p className="mt-2 text-center text-xs text-muted">
        <ShieldCheck className="mr-1 inline h-3.5 w-3.5 text-leaf" />
        Read-only access · Check the SQL before relying on results
      </p>
    </div>
  );

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-paper/90 px-5 py-3 backdrop-blur">
        <div className="flex items-center gap-2.5 text-lg font-semibold text-deep">
          <LeafMark /> Palm Leaf AI
        </div>
        <div className="flex items-center gap-3">
          <span title={info.server} className="hidden items-center gap-1.5 text-sm text-muted sm:inline-flex">
            {connectionState === "connected" ? (
              <CheckCircle2 className="h-4 w-4 text-leaf" />
            ) : connectionState === "offline" ? (
              <CircleAlert className="h-4 w-4 text-amber-600" />
            ) : (
              <Database className="h-4 w-4 text-muted" />
            )}
            {connectionState === "connected" ? info.database : connectionState === "offline" ? "API offline" : "Connecting…"}
          </span>
          {started && (
            <button type="button" onClick={newChat} className="rounded-full border border-line bg-white px-3.5 py-1.5 text-sm font-medium hover:bg-mist">
              New chat
            </button>
          )}
        </div>
      </header>

      {!started ? (
        <main className="flex flex-1 flex-col items-center px-4 py-10 sm:py-16">
          <div className="mb-8 flex items-center gap-2 rounded-full border border-line bg-white px-3 py-1.5 text-xs font-medium text-leaf shadow-sm">
            <Sparkles className="h-3.5 w-3.5" /> Natural language data explorer
          </div>
          <LeafMark className="mb-5 w-24" />
          <h1 className="mb-3 text-center text-4xl font-semibold tracking-tight text-deep sm:text-5xl">Ask from your data</h1>
          <p className="mb-8 max-w-lg text-center text-[15.5px] leading-relaxed text-muted">Ask in plain English. Get a concise answer, the matching rows, and the SQL used to find them.</p>
          {composer}
          <div className="mt-8 w-full max-w-3xl">
            <p className="mb-2 text-xs font-semibold uppercase tracking-[0.14em] text-muted">Try an example</p>
            <div className="grid gap-2 sm:grid-cols-2">
            {STARTERS.map((s) => (
              <button key={s} type="button" onClick={() => handleSend(s)} className="group rounded-xl border border-line bg-white px-4 py-3 text-left text-sm shadow-sm transition hover:-translate-y-0.5 hover:border-leaf hover:bg-mist hover:shadow-md">
                <span className="text-ink">{s}</span>
                <ArrowUp className="float-right mt-0.5 h-4 w-4 rotate-45 text-muted transition group-hover:text-leaf" />
              </button>
            ))}
            </div>
          </div>
        </main>
      ) : (
        <>
          <main className="mx-auto w-full max-w-3xl flex-1 space-y-8 px-4 py-8" aria-live="polite">
            {messages.map((msg, idx) =>
              msg.role === "user" ? (
                <div key={idx} className="flex flex-col items-end">
                  <div className="max-w-[80%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-deep px-4 py-2.5 text-[15.5px] text-white">
                    {msg.content}
                  </div>
                  <span className="mt-1 text-xs text-muted">{msg.time}</span>
                </div>
              ) : (
                <div key={idx}>
                  <div className="mb-2 flex items-center gap-2 text-sm">
                    <LeafMark className="w-7" />
                    <span className="font-semibold text-deep">Palm Leaf AI</span>
                    <span className="text-xs text-muted">{msg.time}</span>
                  </div>
                  <FormattedText text={msg.content} />
                  <ResultPanel msg={msg} idx={idx} />
                  <div className="mt-2 flex gap-1">
                    <IconButton label="Copy answer" onClick={() => handleCopy(msg.content, idx)}>
                      {copiedIdx === idx ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                    </IconButton>
                    <IconButton label="Good answer" active={votes[idx] === "up"} onClick={() => setVotes((v) => ({ ...v, [idx]: "up" }))}>
                      <ThumbsUp className="h-4 w-4" />
                    </IconButton>
                    <IconButton label="Bad answer" active={votes[idx] === "down"} onClick={() => setVotes((v) => ({ ...v, [idx]: "down" }))}>
                      <ThumbsDown className="h-4 w-4" />
                    </IconButton>
                  </div>
                </div>
              )
            )}
            {loading && (
              <div className="flex items-center gap-2 text-sm text-muted">
                <LeafMark className="w-7 motion-safe:animate-pulse" /> Querying {info.database}…
              </div>
            )}
            <div ref={bottomRef} className="scroll-mb-40" />
          </main>
          <footer className="sticky bottom-0 bg-gradient-to-t from-paper via-paper to-transparent px-4 pb-3 pt-6">{composer}</footer>
        </>
      )}
    </div>
  );
}
