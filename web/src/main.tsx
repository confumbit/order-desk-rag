import { createRoot } from 'react-dom/client';
import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Architecture } from './Architecture';
import type { Path } from './Architecture';
import { Evidence, EvidencePane } from './Evidence';
import type { SelectedEvidence } from './Evidence';
import { examples } from './examples';
import { ask, availability, DemoError, unlock } from './client';
import type { Availability, Exchange } from './client';
import './style.css';

type Thread = { id: number; label: string; turns: Exchange[]; draft: string; incomplete?: Exchange };
const start: Thread = {id: 0, label: 'Main chat', turns: [], draft: ''};
const repository = import.meta.env.VITE_REPOSITORY_URL as string | undefined;
const published = import.meta.env.VITE_RELEASE === '1';

function message(error: DemoError) {
  switch (error.reason) {
    case 'minute_limit':
      return 'This demo uses a free AI plan and has reached its temporary usage limit. Try again shortly or explore a saved example.';
    case 'daily_limit':
      return 'Today’s free demo allowance has been used. Saved conversations and their evidence are still available.';
    case 'provider_limit':
    case 'request_budget_reached':
      return 'Free-tier capacity has paused live answers. Try again later or explore a saved example.';
    case 'in_flight':
      return 'A question is already running. Wait for it to finish before retrying.';
    case 'access_denied':
      return 'Live access requires a valid invitation.';
    case 'live_disabled':
      return 'Live questions are currently paused.';
    case 'remove_personal_details':
      return 'Remove contact or personal details before asking again.';
    case 'outside_available_dates':
    case 'invalid_dates':
      return 'Choose dates within the August 2026 snapshot.';
    case 'invalid_history_reference':
      return 'An earlier example has expired or is unavailable. Start a new chat to continue.';
    case 'invalid_question_or_dates':
      return 'Check the question and dates. Questions can contain up to 1,000 characters.';
    default:
      return 'Live answers are temporarily unavailable. Your question is ready to retry.';
  }
}

function App() {
  const [state, setState] = useState<Availability | 'checking'>('checking');
  const [threads, setThreads] = useState<Thread[]>([start]);
  const [current, setCurrent] = useState(0);
  const [pending, setPending] = useState<number | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [failure, setFailure] = useState<DemoError>();
  const [retryAt, setRetryAt] = useState(0);
  const [invite, setInvite] = useState('');
  const [unlocking, setUnlocking] = useState(false);
  const [path, setPath] = useState<Path>('combined');
  const activeRequest = useRef<AbortController | null>(null);
  const nextId = useRef(1);
  const composer = useRef<HTMLTextAreaElement>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const [evidence, setEvidence] = useState<SelectedEvidence | null>(null);
  const thread = threads.find(t => t.id === current) ?? start;

  useEffect(() => {
    if (transcript.current) transcript.current.scrollTop = transcript.current.scrollHeight;
  }, [thread.turns, thread.incomplete]);

  useEffect(() => {
    let active = true;
    availability().then(value => { if (active) setState(value); })
      .catch(() => { if (active) setState('offline'); });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    if (pending === null && !retryAt) return;
    const timer = window.setInterval(() => {
      setElapsed(Date.now());
      if (retryAt && Date.now() >= retryAt) setRetryAt(0);
    }, 500);
    return () => window.clearInterval(timer);
  }, [pending, retryAt]);

  const update = (id: number, patch: Partial<Thread>) =>
    setThreads(previous => previous.map(item => item.id === id ? {...item, ...patch} : item));

  async function send(target: Thread) {
    const question = target.draft.trim();
    if (activeRequest.current || state !== 'ready' || !question || retryAt) return;
    const controller = new AbortController();
    activeRequest.current = controller;
    const started = Date.now();
    setPending(started); setElapsed(started); setFailure(undefined);
    const timeout = window.setTimeout(() => controller.abort(), 100_000);
    try {
      const result = await ask(question, target.turns, controller.signal);
      if (activeRequest.current !== controller) return;
      const exchange = {question, result};
      if (result.outcome === 'incomplete') update(target.id, {incomplete: exchange});
      else update(target.id, {turns: [...target.turns, exchange], incomplete: undefined, draft: ''});
    } catch (error) {
      if (activeRequest.current !== controller) return;
      const safe = error instanceof DemoError ? error : new DemoError('assistant_unavailable');
      if (safe.reason === 'access_denied') setState('invite_required');
      if (safe.reason === 'live_disabled') setState('disabled');
      if (safe.retryAfter && ['minute_limit', 'provider_limit'].includes(safe.reason)) {
        const now = Date.now();
        setElapsed(now); setRetryAt(now + safe.retryAfter * 1000);
      }
      setFailure(safe);
    } finally {
      window.clearTimeout(timeout);
      if (activeRequest.current === controller) { activeRequest.current = null; setPending(null); }
    }
  }

  function newChat() {
    const request = activeRequest.current;
    activeRequest.current = null;
    request?.abort();
    const fresh = {...start, id: nextId.current++};
    setThreads([fresh]); setCurrent(fresh.id); setPending(null); setFailure(undefined);
    setEvidence(null);
    composer.current?.focus();
  }

  function runExample(question: string, index: number) {
    if (state !== 'ready' || activeRequest.current || retryAt) return;
    const example = {id: nextId.current++, label: 'Example ' + (index + 1), turns: [], draft: question};
    setThreads(previous => [...previous, example]);
    setCurrent(example.id);
    setEvidence(null);
    document.querySelector('#composer')?.scrollIntoView({block: 'start'});
    composer.current?.focus({preventScroll: true});
    void send(example);
  }

  async function grant(event: FormEvent) {
    event.preventDefault();
    setUnlocking(true); setFailure(undefined);
    try { await unlock(invite); setInvite(''); setState('ready'); }
    catch (error) { setFailure(error instanceof DemoError ? error : new DemoError('assistant_unavailable')); }
    finally { setUnlocking(false); }
  }

  const status = {
    checking: 'Checking live access', ready: 'Live questions available', invite_required: 'Live access by invitation',
    disabled: 'Live questions paused', offline: 'Live API offline',
  }[state];

  return <>
    <a className="skip-link" href="#main">Skip to content</a>
    <header>
      <div className="shell header-inner">
        <a href="#main" className="brand"><span className="brand-icon" aria-hidden="true">+</span> Pharmacy Intelligence</a>
        <nav aria-label="Main navigation">
          <a href="#composer">Ask live</a><a href="#architecture">How it works</a><a href="#evaluation">Evaluation</a>
          {repository && <a href={repository}>Repository ↗</a>}
          <button className="button secondary" onClick={newChat}>New Chat</button>
        </nav>
      </div>
    </header>
    <main id="main" className="shell">
      <div className="intro">
        <p className="eyebrow"><span/> Pharmacy order desk <span className="sep">/</span> August 2026</p>
        <h1>Pharmacy Intelligence<br className="desktop-break"/> Assistant</h1>
        <p className="lead">Explore pharmacy sales and multilingual customer conversations with hybrid RAG.</p>
        <p className="intro-detail">Keyword and vector search find relevant conversations. Read-only SQL verifies recorded figures.</p>
        <dl className="snapshot">
          <div><dt>Conversations</dt><dd>743</dd></div>
          <div><dt>Messages</dt><dd>4,688</dd></div>
          <div><dt>Sales and return lines</dt><dd>28,462</dd></div>
        </dl>
      </div>

      <section className="composer-card" id="composer" aria-labelledby="compose-title">
        <div className="section-line">
          <h2 id="compose-title">Ask the assistant</h2>
          <span className={'status ' + (state === 'ready' ? 'available' : '')} role="status"><i />{status}</span>
        </div>
        <p className="disclaimer" id="disclaimer">This demo covers a limited August snapshot of pharmacy sales and redacted chats. Answers may be incomplete. Free API limits can pause live questions. Please avoid personal or medical details.</p>
        <div className="assistant-panes">
        <div className="chat-pane">
        {threads.length > 1 && <label className="thread-picker">Conversation
          <select value={current} disabled={pending !== null} onChange={event => { setCurrent(Number(event.target.value)); setFailure(undefined); setEvidence(null); }}>
            {threads.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select>
        </label>}
        <div className="chat-transcript" aria-label="Live conversation" tabIndex={0} ref={transcript}>
          {[...thread.turns, ...(thread.incomplete ? [thread.incomplete] : [])].map((turn, i) => <article className="live-turn" key={turn.question + i}>
            <h3>{turn.question}</h3><Evidence result={turn.result}
              onReference={(reference, origin) => setEvidence({result: turn.result, reference, origin})}/>
            {turn.result.outcome === 'incomplete' && <p className="availability-link">Try a narrower question or <a href="#examples">explore saved examples</a>.</p>}
          </article>)}
        </div>
        <p className="sr-only" role="status">{pending === null && !failure &&
          (thread.incomplete ? 'The answer could not be verified.' : thread.turns.length > 0 ? 'Response ready.' : '')}</p>
        <form className="ask-form" onSubmit={event => { event.preventDefault(); void send(thread); }}>
          <label htmlFor="question" className="sr-only">Your question</label>
          <textarea id="question" ref={composer} value={thread.draft} maxLength={1000}
            placeholder="Ask about August sales, customer inquiries, or reported shortages…"
            readOnly={pending !== null} aria-describedby="disclaimer"
            onChange={event => update(current, {draft: event.target.value})}
            onKeyDown={event => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault(); void send(thread);
              }
            }} />
          <div className="composer-actions">
            <span className="key-hint">Enter to send · Shift+Enter for a new line</span>
            <button className="button primary" disabled={state !== 'ready' || pending !== null || !thread.draft.trim() || !!retryAt}>
              Ask live <span aria-hidden="true">↗</span>
            </button>
          </div>
        </form>
        {pending !== null && <p className="pending" role="status">Waiting for an answer… <span aria-hidden="true">{Math.floor((elapsed - pending) / 1000)} s</span></p>}
        {state === 'invite_required' && <form className="invite" onSubmit={grant}>
          <label htmlFor="invite">Invitation code</label>
          <input id="invite" type="password" autoComplete="off" maxLength={128} value={invite} onChange={event => setInvite(event.target.value)}/>
          <button className="button secondary" disabled={!invite || unlocking}>Unlock live access</button>
        </form>}
        {failure && <p className="failure" role="alert">{message(failure)} {retryAt > elapsed && <span>{Math.ceil((retryAt - elapsed) / 1000)} s remaining.</span>} <a href="#examples">Explore saved examples</a></p>}
        {state !== 'ready' && !failure && <p className="availability-link"><a href="#examples">Explore saved examples ↓</a></p>}
        </div>
        <EvidencePane selection={evidence} close={() => {
          evidence?.origin.focus();
          setEvidence(null);
        }}/>
        </div>
      </section>

      <section id="examples">
        <p className="eyebrow">Walkthroughs</p>
        <h2>Explore example conversations</h2>
        <p className="section-guide">Click a question to expand the saved conversation and inspect its evidence. No API usage required.</p>
        <div className="examples">
          {examples.map((example, index) => <details key={example.question}>
            <summary><span className="example-question">{example.question}</span><span className="capability">{example.label}</span><span className="chevron" aria-hidden="true">⌄</span></summary>
            <div className="example-body">
              <p className="saved-label">Saved example{!published && ' · Synthetic illustration'}</p>
              <Evidence result={example.result} saved={!published}/>
              <div className="example-actions">
                <button className="button secondary" type="button" disabled={state !== 'ready' || pending !== null || !!retryAt} onClick={() => runExample(example.question, index)}>Run live ↗</button>
                <a href="#architecture" onClick={() => setPath(example.route)}>Show workflow ↓</a>
              </div>
            </div>
          </details>)}
        </div>
      </section>

      <Architecture route={path} change={setPath}/>
      <section id="evaluation">
        <p className="eyebrow">Evaluation</p><h2>Measured on the August snapshot</h2>
        <p className="section-guide">Historical single-turn results from the local application and retrieval benchmark.</p>
        <div className="benchmarks">
          <article>
            <h3>August application evaluation</h3>
            <dl><div><dt>Route agreement</dt><dd>12/13</dd></div><div><dt>RAGAS faithfulness</dt><dd>98.77%</dd></div>
              <div><dt>Retrieval precision / recall</dt><dd>88.41% / 76.69%</dd></div><div><dt>Median latency</dt><dd>4.12 s</dd></div></dl>
            <p>13 questions with adaptive depth. Faithfulness measures support in supplied evidence for nine cited answers. Retrieval metrics cover six retrieval-bearing questions. Latency excludes quota waits. Model review found eight passes and five partials.</p>
            {repository && <a href={repository + '/blob/HEAD/plan/roadmap.md#phase-3-evaluate-the-revised-assistant'}>Application methodology ↗</a>}
          </article>
          <article>
            <h3>Retrieval benchmark</h3>
            <dl><div><dt>Recall@5 after reranking</dt><dd>48.7% → 68.9%</dd></div><div><dt>Precision@5 / Hit@5</dt><dd>46.7% / 100%</dd></div>
              <div><dt>MRR@10 / nDCG@5</dt><dd>0.922 / 0.851</dd></div></dl>
            <p>Strategy C at fixed cutoffs on 15 questions. Ten used search and five used fixed SQL filters. Model-reviewed labels informed strategy selection. Independent human validation is pending.</p>
            {repository && <a href={repository + '#retrieval-benchmark'}>Retrieval methodology ↗</a>}
          </article>
        </div>
      </section>
      <section id="coverage" className="coverage">
        <p className="eyebrow">Data coverage</p><h2>What the evidence can tell you</h2>
        <p>The reviewed August 2026 snapshot contains item-wise POS sales and redacted English, Hinglish and Tenglish chats. Search surfaces examples. Counts and rankings require a verified SQL result.</p>
        <p>Reported shortages describe what staff said at the time. Sales records do not verify a WhatsApp purchase. Inventory, demand forecasts and independent human validation are outside this snapshot. Free API limits may pause live access.</p>
      </section>
    </main>
    <footer className="shell"><span>Pharmacy Intelligence Assistant</span><a href="#main">Back to top ↑</a></footer>
  </>;
}

createRoot(document.getElementById('root')!).render(<App />);
