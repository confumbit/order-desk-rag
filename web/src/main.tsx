import { createRoot } from 'react-dom/client';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Architecture } from './Architecture';
import type { Path } from './Architecture';
import { Evidence, EvidencePane } from './Evidence';
import type { SelectedEvidence } from './Evidence';
import { examples } from './examples';
import { ask, availability, DemoError } from './client';
import type { Availability, Exchange } from './client';
import './style.css';

type Thread = { id: number; label: string; turns: Exchange[]; draft: string; incomplete?: Exchange };
const start: Thread = {id: 0, label: 'Main chat', turns: [], draft: ''};
const repository = import.meta.env.VITE_REPOSITORY_URL || 'https://github.com/confumbit/order-desk-rag';
const methodology = repository + '#retrieval-benchmark';
const published = import.meta.env.VITE_RELEASE === '1';

function message(error: DemoError) {
  switch (error.reason) {
    case 'status_unavailable':
      return 'The demo could not check live access. Reload the page to reconnect.';
    case 'provider_unavailable':
      return 'Gemini is temporarily unavailable after retries. Wait a moment and resend your question.';
    case 'records_unavailable':
      return 'The pharmacy records could not be loaded. Please retry in a few minutes.';
    case 'assistant_timeout':
      return 'This question took too long to complete. Retry it or ask about one product at a time.';
    case 'stream_interrupted':
      return 'The answer stream was interrupted. Your question is ready to retry.';
    case 'network_error':
      return 'The browser lost contact with the demo. Check your connection and try again.';
    case 'invalid_response':
      return 'The assistant returned an incomplete or unreadable response. Send your question again.';
    case 'reviewed_data_access_disabled':
    case 'unapproved_build':
      return 'Live questions are paused until the demo dataset is verified. You can still browse saved answers.';
    case 'minute_limit':
      return 'This demo uses a free AI plan and has reached its temporary usage limit. Try again shortly or explore a saved example.';
    case 'daily_limit':
      return 'Today’s free demo allowance has been used. Saved conversations and their evidence are still available.';
    case 'provider_limit':
      return 'Gemini reached its usage limit. Try again later.';
    case 'request_budget_reached':
      return 'This request exceeded the available budget. Try a shorter question.';
    case 'in_flight':
      return 'A question is already running. Wait for it to finish before retrying.';
    case 'access_denied':
      return 'Live access could not be verified. Reload the page and try again.';
    case 'session_refreshed':
      return 'Your session was refreshed. Send your question again.';
    case 'live_disabled':
      return 'Live questions are currently paused.';
    case 'region_unavailable':
      return 'Live questions are unavailable in your region.';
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
  const [progress, setProgress] = useState('');
  const [preview, setPreview] = useState('');
  const [elapsed, setElapsed] = useState(0);
  const [failure, setFailure] = useState<DemoError>();
  const [retryAt, setRetryAt] = useState(0);
  const [path, setPath] = useState<Path>('combined');
  const activeRequest = useRef<AbortController | null>(null);
  const nextId = useRef(1);
  const composer = useRef<HTMLTextAreaElement>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const [evidence, setEvidence] = useState<SelectedEvidence | null>(null);
  const thread = threads.find(t => t.id === current) ?? start;

  // Preserve chronological history for follow-ups. Display the newest exchange first.
  const newestFirst = thread.turns.slice().reverse();
  if (thread.incomplete && pending === null) newestFirst.unshift(thread.incomplete);

  useLayoutEffect(() => {
    if (transcript.current) transcript.current.scrollTop = 0;
  }, [current, pending, thread.turns, thread.incomplete]);

  useEffect(() => {
    let active = true;
    availability().then(value => { if (active) setState(value); })
      .catch(() => { if (active) { setState('offline'); setFailure(new DemoError('status_unavailable')); } });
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
    setProgress('');
    setPreview('');
    const timeout = window.setTimeout(() => controller.abort(), 100_000);
    try {
      const result = await ask(question, target.turns, controller.signal, (message, draft) => {
        if (activeRequest.current !== controller) return;
        setProgress(message);
        setPreview(draft);
      });
      if (activeRequest.current !== controller) return;
      const exchange = {question, result};
      if (result.outcome === 'incomplete') update(target.id, {incomplete: exchange});
      else update(target.id, {turns: [...target.turns, exchange], incomplete: undefined, draft: ''});
    } catch (error) {
      if (activeRequest.current !== controller) return;
      const safe = controller.signal.aborted ? new DemoError('assistant_timeout') :
        error instanceof DemoError ? error : new DemoError(error instanceof TypeError ? 'network_error' : 'assistant_unavailable');
      if (safe.reason === 'access_denied') {
        const refreshed = await availability().catch(() => 'offline' as const);
        if (activeRequest.current !== controller) return;
        setState(refreshed);
        setFailure(new DemoError(refreshed === 'ready' ? 'session_refreshed' :
          refreshed === 'region_unavailable' ? 'region_unavailable' : refreshed === 'offline' ? 'status_unavailable' : 'access_denied'));
        return;
      }
      if (safe.reason === 'live_disabled') setState('disabled');
      if (safe.reason === 'region_unavailable') setState('region_unavailable');
      if (safe.retryAfter && ['minute_limit', 'provider_limit'].includes(safe.reason)) {
        const now = Date.now();
        setElapsed(now); setRetryAt(now + safe.retryAfter * 1000);
      }
      setFailure(safe);
    } finally {
      window.clearTimeout(timeout);
      if (activeRequest.current === controller) { activeRequest.current = null; setPending(null); setPreview(''); }
    }
  }

  function newChat() {
    const request = activeRequest.current;
    activeRequest.current = null;
    request?.abort();
    setPreview('');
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

  const status = {
    checking: 'Checking live access', ready: 'Live questions available',
    disabled: 'Live questions paused', offline: 'Live API offline',
    region_unavailable: 'Live questions unavailable in your region',
  }[state];

  return <>
    <a className="skip-link" href="#main">Skip to content</a>
    <header>
      <div className="shell header-inner">
        <div className="project">
          <a href="#main" className="brand">Pharmacy order desk</a>
          <a href={repository}>GitHub</a>
        </div>
        <nav aria-label="Main navigation">
          <a href="#examples">Example questions</a><a href="#architecture">Architecture</a><a href="#evaluation">Evaluation</a>
          <button className="button secondary" onClick={newChat}>New Chat</button>
        </nav>
      </div>
    </header>
    <main id="main" className="shell">
      <section className="composer-card" id="composer" aria-labelledby="compose-title">
        <div className="section-line">
          <div>
            <h1 id="compose-title">Pharmacy Intelligence Assistant Demo</h1>
            <p className="workspace-scope">
              Explore pharmacy sales and <strong>multilingual</strong> customer conversations with <strong>hybrid RAG</strong>.
            </p>
            <p className="workspace-detail">
              <strong>Keyword and vector search</strong> find relevant conversations. <strong>Text-to-SQL</strong> verifies recorded figures.
            </p>
            <div className="workspace-links">
              <a href="#worked-example" onClick={() => {
                const example = document.getElementById('worked-example')?.closest('details');
                if (example) example.open = true;
              }}>Open a worked example</a>
            </div>
            <p className="workspace-detail">The live assistant uses a limited demo dataset and a free LLM API tier, which may affect answer quality.</p>
          </div>
          <span className="status" role="status">{status}</span>
        </div>
        <div className="assistant-panes">
        <div className="chat-pane">
        {threads.length > 1 && <label className="thread-picker">Conversation
          <select value={current} disabled={pending !== null} onChange={event => { setCurrent(Number(event.target.value)); setFailure(undefined); setEvidence(null); }}>
            {threads.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select>
        </label>}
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
              Ask live
            </button>
          </div>
        </form>
        <p className="disclaimer" id="disclaimer">Demo for adults in eligible regions. Free API limits may delay answers. Avoid personal or medical details.</p>
        {failure && <p className="failure" role="alert">{message(failure)} {retryAt > elapsed && <span>{Math.ceil((retryAt - elapsed) / 1000)} s remaining.</span>} <a href="#examples">Explore saved examples</a></p>}
        <div className="chat-transcript" aria-label="Live conversation" tabIndex={0} ref={transcript}>
          {!thread.turns.length && !thread.incomplete && pending === null && !failure &&
            <p className="empty-chat">Ask a question to see the answer and its citations here.</p>}
          {pending !== null && <article className="live-turn" aria-label={preview ? 'Answer in progress' : 'Question submitted'}>
            <h3>{thread.draft.trim()}</h3>
            <p className="pending" role="status">{progress || 'Waiting for an answer…'} <span aria-hidden="true">{Math.floor((elapsed - pending) / 1000)} s</span></p>
            {preview && <div className="answer-text">{preview}</div>}
          </article>}
          {newestFirst.map((turn, i) => <article className="live-turn" key={newestFirst.length - i}>
            <h3>{turn.question}</h3><Evidence result={turn.result}
              onReference={(reference, origin) => setEvidence({result: turn.result, reference, origin})}/>
            {turn.result.outcome === 'incomplete' && <p className="availability-link">Try a narrower question or <a href="#examples">explore saved examples</a>.</p>}
          </article>)}
        </div>
        </div>
        <EvidencePane selection={evidence} close={() => {
          evidence?.origin.focus();
          setEvidence(null);
        }}/>
        </div>
      </section>

      <section id="examples">
        <h2>Example questions</h2>
        <p className="section-guide">Open a saved answer and check its citations without making a live request.</p>
        <div className="examples">
          {examples.map((example, index) => <details key={example.question}>
            <summary id={index === 0 ? 'worked-example' : undefined}>
              <span className="example-question">{example.question}</span><span className="chevron" aria-hidden="true">⌄</span>
            </summary>
            <div className="example-body">
              <p className="saved-label">Saved example{published ? ' · Edited for publication' : ' · Synthetic illustration'}</p>
              <Evidence result={example.result} saved={!published}/>
              <div className="example-actions">
                <button className="button secondary" type="button" disabled={state !== 'ready' || pending !== null || !!retryAt} onClick={() => runExample(example.question, index)}>Run live</button>
                <a href="#architecture" onClick={() => setPath(example.route)}>Show workflow</a>
              </div>
            </div>
          </details>)}
        </div>
      </section>

      <Architecture route={path} change={setPath}/>
      <section id="evaluation">
        <h2>Evaluation</h2>
        <p className="section-guide">Historical single-turn results from the local application and retrieval benchmark.</p>
        <div className="benchmarks">
          <article>
            <h3>August application evaluation</h3>
            <dl><div><dt>Route agreement</dt><dd>12/13</dd></div><div><dt>RAGAS faithfulness</dt><dd>98.77%</dd></div>
              <div><dt>Retrieval precision / recall</dt><dd>88.41% / 76.69%</dd></div><div><dt>Median latency</dt><dd>4.12 s</dd></div></dl>
            <p>13 questions with adaptive depth. Faithfulness measures support in supplied evidence for nine cited answers. Retrieval metrics cover six retrieval-bearing questions. Latency excludes quota waits. Model review found eight passes and five partials.</p>
            <a href={repository + '/blob/HEAD/evaluation/README.md#active-live-ragas-evaluation'}>Application methodology ↗</a>
          </article>
          <article>
            <h3>Retrieval benchmark</h3>
            <dl><div><dt>Recall@5 after reranking</dt><dd>48.7% → 68.9%</dd></div><div><dt>Precision@5 / Hit@5</dt><dd>46.7% / 100%</dd></div>
              <div><dt>MRR@10 / nDCG@5</dt><dd>0.922 / 0.851</dd></div></dl>
            <p>Strategy C at fixed cutoffs on 15 questions. Ten used search and five used fixed SQL filters. Model-reviewed labels informed strategy selection. Independent human validation is pending.</p>
            <a href={methodology}>Retrieval methodology and limitations ↗</a>
          </article>
        </div>
      </section>
      <section id="coverage" className="coverage">
        <h2>Data coverage</h2>
        <p>The reviewed August 2026 snapshot contains item-wise POS sales and redacted English, Hinglish and Tenglish chats. Search surfaces examples. Counts and rankings require a verified SQL result.</p>
        <p>Reported shortages describe what staff said at the time. Sales records do not verify a WhatsApp purchase. Inventory, demand forecasts and independent human validation are outside this snapshot. Free API limits may pause live access.</p>
      </section>
    </main>
  </>;
}

createRoot(document.getElementById('root')!).render(<App />);
