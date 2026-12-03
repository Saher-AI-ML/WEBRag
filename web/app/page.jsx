"use client";

import { useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

function renderAnswer(text) {
  const blocks = text.split(/```[^\n]*\n([\s\S]*?)```/g);
  return blocks.map((block, index) => {
    if (index % 2 === 1) {
      return <pre className="answer-code" key={`code-${index}`}><code>{block.trim()}</code></pre>;
    }
    return <span className="answer-text" key={`text-${index}`}>{block.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).map((part, partIndex) => {
      if (part.startsWith("`") && part.endsWith("`")) return <code key={partIndex}>{part.slice(1, -1)}</code>;
      if (part.startsWith("**") && part.endsWith("**")) return <strong key={partIndex}>{part.slice(2, -2)}</strong>;
      return part;
    })}</span>;
  });
}

export default function Home() {
  const [url, setUrl] = useState("");
  const [siteId, setSiteId] = useState("");
  const [sites, setSites] = useState([]);
  const [job, setJob] = useState(null);
  const [sessionId, setSessionId] = useState("");
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]);
  const [loadedConversationKey, setLoadedConversationKey] = useState("");
  const [chatStore, setChatStore] = useState({ byScope: {}, active: {} });
  const [chatStoreReady, setChatStoreReady] = useState(false);
  const [activeChatId, setActiveChatId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [theme, setTheme] = useState("light");

  useEffect(() => {
    const savedTheme = window.localStorage.getItem("webrag-theme");
    if (savedTheme === "dark") setTheme("dark");
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    window.localStorage.setItem("webrag-theme", theme);
  }, [theme]);

  const conversationKey = siteId || "all";
  const activeConversationKey = `${conversationKey}:${activeChatId || "none"}`;
  const conversationReady = loadedConversationKey === activeConversationKey;

  function newChatRecord() {
    return { id: window.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`, title: "New chat", messages: [], sessionId: "", updatedAt: Date.now() };
  }

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem("webrag-chat-store-v1");
      const store = saved ? JSON.parse(saved) : { byScope: {}, active: {} };
      store.byScope ||= {};
      store.active ||= {};
      // Migrate the previous all-sites conversation without losing its history.
      if (!store.byScope.all?.length) {
        const legacy = window.localStorage.getItem("webrag-chat:all");
        if (legacy) {
          const old = JSON.parse(legacy);
          if (old.messages?.length || old.sessionId) {
            const thread = { ...newChatRecord(), title: old.messages?.find((m) => m.role === "user")?.text?.slice(0, 42) || "Previous chat", messages: old.messages || [], sessionId: old.sessionId || "" };
            store.byScope.all = [thread];
            store.active.all = thread.id;
          }
        }
      }
      setChatStore(store);
    } catch {
      setChatStore({ byScope: {}, active: {} });
    }
    setChatStoreReady(true);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!chatStoreReady) return;
    let store = chatStore;
    let threads = store.byScope[conversationKey] || [];
    // Migrate the previous one-chat-per-site format the first time that site is opened.
    if (!threads.length) {
      try {
        const legacy = window.localStorage.getItem(`webrag-chat:${conversationKey}`);
        const old = legacy ? JSON.parse(legacy) : null;
        if (old?.messages?.length || old?.sessionId) {
          const thread = { ...newChatRecord(), title: old.messages?.find((m) => m.role === "user")?.text?.slice(0, 42) || "Previous chat", messages: old.messages || [], sessionId: old.sessionId || "" };
          threads = [thread];
          store = { ...store, byScope: { ...store.byScope, [conversationKey]: threads }, active: { ...store.active, [conversationKey]: thread.id } };
          setChatStore(store);
        }
      } catch { /* A malformed legacy conversation can be ignored. */ }
    }
    const selected = threads.find((thread) => thread.id === store.active[conversationKey]) || threads[0];
    setActiveChatId(selected?.id || "");
    setMessages(selected?.messages || []);
    setSessionId(selected?.sessionId || "");
    setLoadedConversationKey(`${conversationKey}:${selected?.id || "none"}`);
  // chatStore is intentionally read only when switching scope; thread updates shouldn't reload the open chat.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationKey, chatStoreReady]);

  useEffect(() => {
    if (!chatStoreReady) return;
    if (!conversationReady) return;
    setChatStore((current) => {
      const threads = current.byScope[conversationKey] || [];
      const existing = threads.find((thread) => thread.id === activeChatId);
      if (!existing) return current;
      const firstQuestion = messages.find((item) => item.role === "user")?.text;
      const updated = { ...existing, messages, sessionId, title: existing.title === "New chat" && firstQuestion ? firstQuestion.slice(0, 42) : existing.title, updatedAt: Date.now() };
      return { ...current, byScope: { ...current.byScope, [conversationKey]: threads.map((thread) => thread.id === activeChatId ? updated : thread) } };
    });
  }, [conversationKey, activeChatId, chatStoreReady, conversationReady, messages, sessionId]);

  useEffect(() => {
    if (!chatStoreReady) return;
    try { window.localStorage.setItem("webrag-chat-store-v1", JSON.stringify(chatStore)); } catch { /* Browser storage may be unavailable. */ }
  }, [chatStore, chatStoreReady]);

  function switchChat(thread) {
    setLoadedConversationKey("");
    setActiveChatId(thread.id);
    setMessages(thread.messages || []);
    setSessionId(thread.sessionId || "");
    setChatStore((current) => ({ ...current, active: { ...current.active, [conversationKey]: thread.id } }));
    setLoadedConversationKey(`${conversationKey}:${thread.id}`);
  }

  function startChat() {
    const thread = newChatRecord();
    setChatStore((current) => ({ ...current, byScope: { ...current.byScope, [conversationKey]: [...(current.byScope[conversationKey] || []), thread] }, active: { ...current.active, [conversationKey]: thread.id } }));
    setActiveChatId(thread.id);
    setMessages([]);
    setSessionId("");
    setLoadedConversationKey(`${conversationKey}:${thread.id}`);
  }

  async function deleteChat(thread) {
    if (!window.confirm(`Delete “${thread.title}” and its conversation?`)) return;
    if (thread.sessionId) fetch(`${API}/sessions/${encodeURIComponent(thread.sessionId)}`, { method: "DELETE" }).catch(() => {});
    const remaining = (chatStore.byScope[conversationKey] || []).filter((item) => item.id !== thread.id);
    setChatStore((current) => ({ ...current, byScope: { ...current.byScope, [conversationKey]: remaining }, active: { ...current.active, [conversationKey]: remaining[0]?.id || "" } }));
    if (activeChatId === thread.id) {
      if (remaining[0]) switchChat(remaining[0]);
      else { setActiveChatId(""); setMessages([]); setSessionId(""); setLoadedConversationKey(`${conversationKey}:none`); }
    }
  }

  function selectSite(nextSiteId) {
    if (nextSiteId === siteId) return;
    setLoadedConversationKey("");
    setSiteId(nextSiteId);
  }

  async function removeSite(site) {
    if (!window.confirm(`Remove ${site.name} and all its saved pages and chats?`)) return;
    setError("");
    try {
      const response = await fetch(`${API}/sites/${encodeURIComponent(site.site_id)}`, { method: "DELETE" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not remove this site");
      const threads = chatStore.byScope[site.site_id] || [];
      for (const thread of threads) if (thread.sessionId) fetch(`${API}/sessions/${encodeURIComponent(thread.sessionId)}`, { method: "DELETE" }).catch(() => {});
      setChatStore((current) => {
        const byScope = { ...current.byScope }; const active = { ...current.active };
        delete byScope[site.site_id]; delete active[site.site_id];
        return { ...current, byScope, active };
      });
      window.localStorage.removeItem(`webrag-chat:${site.site_id}`);
      setSites((current) => current.filter((item) => item.site_id !== site.site_id));
      if (siteId === site.site_id) selectSite("");
    } catch (err) { setError(err.message); }
  }

  async function refreshSites() {
    try {
      const response = await fetch(`${API}/sites`);
      if (!response.ok) return;
      const data = await response.json();
      setSites(data.sites || []);
    } catch {
      // The site picker will populate when the API is available.
    }
  }

  useEffect(() => { refreshSites(); }, []);

  async function ingest(event) {
    event.preventDefault();
    setError("");
    setJob({ status: "submitting" });
    try {
      const response = await fetch(`${API}/ingest`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, max_pages: 50, max_depth: 3 }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not start ingestion");
      selectSite(data.site_id);
      setJob(data);
      let status = data;
      while (status.status === "queued" || status.status === "running") {
        await new Promise((resolve) => setTimeout(resolve, 1500));
        const poll = await fetch(`${API}/ingest/${data.job_id}`);
        status = await poll.json();
        setJob(status);
      }
      if (status.status === "failed") throw new Error(status.error || "Ingestion failed");
      await refreshSites();
    } catch (err) {
      setError(err.message);
      setJob(null);
    }
  }

  async function ask(event) {
    event.preventDefault();
    if (!question.trim() || busy || !conversationReady || !activeChatId) return;
    const current = question.trim();
    const userMessage = { role: "user", text: current };
    const assistantMessage = { role: "assistant", text: "", citations: [] };
    setMessages((existing) => [...existing, userMessage, assistantMessage]);
    setQuestion("");
    setBusy(true);
    setError("");
    try {
      const response = await fetch(`${API}/chat/stream`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: current, site_id: siteId || null, session_id: sessionId || null,
          retrieval: "hybrid", strategy: "heading", rerank: true, top_k: 5,
        }),
      });
      if (!response.ok || !response.body) throw new Error("Chat request failed");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split("\n\n");
        buffer = events.pop() || "";
        for (const raw of events) {
          const line = raw.split("\n").find((part) => part.startsWith("data: "));
          if (!line) continue;
          const payload = JSON.parse(line.slice(6));
          if (payload.session_id) setSessionId(payload.session_id);
          if (payload.type === "metadata") {
            setMessages((all) => all.map((item, index) => index === all.length - 1
              ? { ...item, citations: payload.citations || [] } : item));
          } else if (payload.type === "token") {
            setMessages((all) => all.map((item, index) => index === all.length - 1
              ? { ...item, text: item.text + payload.text } : item));
          } else if (payload.type === "error") {
            throw new Error(payload.message);
          }
        }
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const isIngesting = ["submitting", "queued", "running"].includes(job?.status);
  const jobLabel = {
    submitting: "Connecting to the website…",
    queued: "Getting ready to read the site…",
    running: "Reading the website and saving its pages…",
    completed: "Website saved and ready to search",
    failed: "Could not save this website",
  }[job?.status] || job?.status;

  return (
    <main className="app-shell">
      <nav className="topbar" aria-label="Main">
        <a className="brand" href="#top" aria-label="WebRAG home">
          <span className="brand-mark" aria-hidden="true"><i /><i /><i /><i /></span>
          <span>WebRAG</span>
        </a>
        <div className="topbar-actions">
          <span className="topbar-note"><span className="online-dot" /> Website knowledge assistant</span>
          <button className="theme-toggle" type="button" onClick={() => setTheme(theme === "light" ? "dark" : "light")}
            aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`} title={`Switch to ${theme === "light" ? "dark" : "light"} theme`}>
            <span aria-hidden="true">{theme === "light" ? "☾" : "☀"}</span>
          </button>
        </div>
      </nav>

      <header className="hero" id="top">
        <div className="eyebrow"><span className="eyebrow-line" /> WEBSITE Q&amp;A</div>
        <h1>Get answers from <span>the source.</span></h1>
        <p>Choose a website, ask questions, and get clear answers.</p>
        <div className="feature-list" aria-label="Features">
          <span><b>01</b> Site-aware search</span>
          <span><b>02</b> Linked sources</span>
          <span><b>03</b> Live answers</span>
        </div>
      </header>

      <div className="workspace-layout">
        <aside className="panel site-sidebar" aria-labelledby="sites-title">
          <div className="sidebar-heading">
            <span className="sidebar-kicker">YOUR LIBRARY</span>
            <h2 id="sites-title">Stored sites</h2>
            <p>Choose a saved site to ask questions about it.</p>
          </div>
          <div className="site-list">
            <button type="button" className={`site-choice all-sites ${siteId ? "" : "selected"}`}
              onClick={() => selectSite("")}>
              <span className="site-choice-icon" aria-hidden="true">⌂</span>
              <span className="site-choice-copy"><strong>All stored sites</strong><small>Search every saved site</small></span>
              {siteId ? null : <span className="selected-mark" aria-label="Selected">✓</span>}
            </button>
            {sites.map((site) => <div className="site-row" key={site.site_id}>
              <button type="button" className={`site-choice ${siteId === site.site_id ? "selected" : ""}`}
                onClick={() => selectSite(site.site_id)}>
                <span className="site-choice-icon" aria-hidden="true">↗</span>
                <span className="site-choice-copy"><strong>{site.name}</strong><small>{site.pages} pages saved</small></span>
                {siteId === site.site_id && <span className="selected-mark" aria-label="Selected">✓</span>}
              </button>
              <button type="button" className="site-remove" aria-label={`Remove ${site.name}`} title="Remove stored site" onClick={() => removeSite(site)}>×</button>
            </div>)}
            {sites.length === 0 && <p className="sites-empty">No sites saved yet. Add a website to see it here.</p>}
          </div>
          <p className="sidebar-count">{sites.length} {sites.length === 1 ? "site" : "sites"} in your library</p>
          <div className="chat-library">
            <div className="chat-library-heading"><span>CHATS</span><button type="button" onClick={startChat}>+ New</button></div>
            {(chatStore.byScope[conversationKey] || []).slice().sort((a, b) => b.updatedAt - a.updatedAt).map((thread) =>
              <div className={`chat-row ${activeChatId === thread.id ? "active" : ""}`} key={thread.id}>
                <button type="button" className="chat-select" onClick={() => switchChat(thread)} title={thread.title}>{thread.title}</button>
                <button type="button" className="chat-remove" aria-label={`Delete chat ${thread.title}`} title="Delete chat" onClick={() => deleteChat(thread)}>×</button>
              </div>)}
            {!(chatStore.byScope[conversationKey] || []).length && <p className="chat-empty">No chats yet.</p>}
          </div>
        </aside>

        <div className="main-column">
        <section className="panel ingest-panel" aria-labelledby="ingest-title">
        <div className="section-heading">
          <span className="step-number">01</span>
          <div>
            <h2 id="ingest-title">Add a website</h2>
            <p>Enter a public website address to make its pages searchable.</p>
          </div>
        </div>
        <form className="ingest-form" onSubmit={ingest}>
          <label className="sr-only" htmlFor="website-url">Website URL</label>
          <input id="website-url" type="url" required placeholder="https://example.com" value={url}
            onChange={(event) => setUrl(event.target.value)} />
          <button className="primary-button" disabled={isIngesting}>
            {isIngesting ? "Getting site ready…" : "Search site"}
            {!isIngesting && <span aria-hidden="true">↗</span>}
          </button>
        </form>
        <p className="form-note">We’ll save its pages so you can return and ask more questions later.</p>
        {job && <div className={`job-status ${job.status}`} role="status" aria-live="polite">
          <span className="status-indicator" />
          <span>{jobLabel}</span>
          {job.site_id && <span className="site-id">{job.site_id}</span>}
          {job.result?.pages_crawled != null && <span className="page-count">{job.result.pages_crawled} pages</span>}
        </div>}
      </section>

      <section className="panel conversation-panel" aria-labelledby="chat-title">
        <div className="conversation-heading">
          <div className="section-heading">
            <span className="step-number">02</span>
            <div>
              <h2 id="chat-title">Ask a question</h2>
              <p>{siteId ? "Answers will come from the selected saved site." : "Choose a stored site on the left, or add a new website above."}</p>
            </div>
          </div>
          <span className={`connection-badge ${siteId ? "connected" : ""}`}>
            <span />{siteId ? "SITE SELECTED" : "READY TO SEARCH"}
          </span>
        </div>

        <div className="messages" aria-live="polite">
          {!conversationReady && <div className="empty-state"><strong>Restoring this conversation…</strong></div>}
          {conversationReady && messages.map((message, index) => <article className={`message ${message.role}`} key={index}>
            <div className="message-avatar" aria-hidden="true">{message.role === "user" ? "Y" : "W"}</div>
            <div className="message-content">
              <div className="role">{message.role === "user" ? "You" : "WebRAG"}</div>
              <div className="answer-body">{message.text ? renderAnswer(message.text) : (busy && index === messages.length - 1 ? <p>Finding the most relevant passages…</p> : null)}</div>
              {message.citations?.length > 0 && <div className="sources">
                <span className="sources-label">SOURCES</span>
                <div className="source-list">{message.citations.map((citation) =>
                  <a className="source-link" key={citation.number} href={citation.url} target="_blank" rel="noreferrer">
                    <span className="source-number">[{citation.number}]</span>
                    <span>{(citation.title || new URL(citation.url).hostname).replace("¶", "").trim()}</span>
                    <span className="external-icon" aria-hidden="true">↗</span>
                  </a>
                )}</div>
              </div>}
            </div>
          </article>)}
          {conversationReady && messages.length === 0 && <div className="empty-state">
            <span className="empty-icon" aria-hidden="true">⌕</span>
            <strong>Your conversation starts here</strong>
            <p>{activeChatId ? "Choose a stored site or add a website, then ask about what it says." : "Start a new chat from the left to begin a separate conversation."}</p>
            {!activeChatId && <button className="new-chat-empty" type="button" onClick={startChat}>Start a new chat</button>}
          </div>}
        </div>

        <form className="ask-form" onSubmit={ask}>
          <label className="sr-only" htmlFor="question">Your question</label>
          <input id="question" value={question} onChange={(event) => setQuestion(event.target.value)}
            placeholder="Ask something about the website…" disabled={!activeChatId} />
          <button className="ask-button" disabled={busy || !question.trim() || !conversationReady || !activeChatId} aria-label={busy ? "Answering" : "Send question"}>
            {busy ? <span className="button-spinner" aria-hidden="true" /> : <span aria-hidden="true">↑</span>}
          </button>
        </form>
        <p className="privacy-note"><span aria-hidden="true">↳</span> Answers use information found on the selected website.</p>
      </section>

      {error && <p className="error" role="alert">{error}</p>}
        </div>
      </div>
      <footer className="footer"><span>WebRAG</span><span>Answers with sources, so you can check the details.</span></footer>
    </main>
  );
}
