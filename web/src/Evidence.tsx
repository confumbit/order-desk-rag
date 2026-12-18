import * as Dialog from '@radix-ui/react-dialog';
import { useEffect, useRef, useState } from 'react';
import type { Answer } from './client';

const toolName: Record<string, string> = {
  execute_sql: 'Read-only SQL', retrieve_conversations: 'Conversation retrieval',
};

const messageTime = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit',
  timeZone: 'Asia/Kolkata', timeZoneName: 'short',
});

// Dialog composition adapted from the shadcn/ui Dialog pattern.
export function Evidence({ result, saved = false, onReference }: {
  result: Answer; saved?: boolean; onReference?: (ref: string, button: HTMLButtonElement) => void;
}) {
  const [citation, setCitation] = useState<string | null>(null);
  const origin = useRef<HTMLButtonElement>(null);
  const steps = result.steps;
  return <>
    <div className="answer-text">
      {result.answer.split(/(\[(?:SQL|\d+)\])/g).map((part, index) => {
        if (!/^\[(?:SQL|\d+)\]$/.test(part)) return <span key={index}>{part}</span>;
        const ref = part.slice(1, -1);
        return <button key={index} type="button" className="citation"
          aria-label={ref === 'SQL' ? 'View SQL evidence' : 'View message ' + ref}
          onClick={event => {
            if (onReference) onReference(ref, event.currentTarget);
            else { origin.current = event.currentTarget; setCitation(ref); }
          }}>{ref}</button>;
      })}
    </div>
    {result.limitations.length > 0 && <ul className="limits">{result.limitations.map(text => <li key={text}>{text}</li>)}</ul>}
    <details className="trace">
      <summary>How this answer was produced</summary>
      {steps?.length ? <ol>{steps.map((step, i) => <li key={i}>
        {toolName[step.tool] ?? 'Lookup'} · {step.status}{step.detail && ' · ' + step.detail}
        {step.elapsed_ms !== undefined && ' · ' + (step.elapsed_ms / 1000).toFixed(2) + ' s'}
      </li>)}</ol> : result.tools.length ? <ol>{result.tools.map((tool, index) =>
        <li key={index}>{toolName[tool] ?? 'Lookup'}{saved ? ' (illustrated)' : ' (attempted)'}</li>)}</ol> :
        <p>No lookup needed.</p>}
      <p>{result.elapsed_ms === undefined ? 'Timing unavailable.' : (result.elapsed_ms / 1000).toFixed(2) + ' s server time.'}
        {' '}{result.scope.retrieved_episodes === undefined ?
          (saved ? result.citations.length + ' illustrative message references.' : '') :
          result.scope.retrieved_episodes + ' conversation examples returned.'}</p>
    </details>
    <Dialog.Root open={citation !== null} onOpenChange={open => { if (!open) setCitation(null); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="drawer" onCloseAutoFocus={event => { event.preventDefault(); origin.current?.focus(); }}>
          <Dialog.Title>{citation === 'SQL' ? 'SQL evidence' : 'Message ' + citation}</Dialog.Title>
          <Dialog.Description>{saved ? 'Saved walkthrough evidence' : 'Evidence for this answer'}</Dialog.Description>
          {citation !== null && <ReferenceContent result={result} reference={citation}/>}
          <Dialog.Close className="button secondary">Close evidence</Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  </>;
}

export type SelectedEvidence = { result: Answer; reference: string; origin: HTMLButtonElement };

export function EvidencePane({ selection, close }: {selection: SelectedEvidence | null; close: () => void}) {
  const pane = useRef<HTMLElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!selection || !scroll.current) return;
    const container = scroll.current;
    const highlighted = container.querySelector('[aria-current="true"]');
    container.scrollTop = highlighted
      ? container.scrollTop + highlighted.getBoundingClientRect().top - container.getBoundingClientRect().top - 12
      : 0;
    if (window.matchMedia('(max-width: 48rem)').matches) pane.current?.focus();
  }, [selection]);
  return <aside className="evidence-pane" aria-label="Source evidence" tabIndex={-1} ref={pane}>
    <div className="evidence-header">
      <h2>{selection ? selection.reference === 'SQL' ? 'SQL evidence' : 'Source conversation' : 'Evidence'}</h2>
      {selection && <button type="button" className="button secondary" onClick={close}>Close evidence</button>}
    </div>
    <div className="evidence-scroll" ref={scroll} tabIndex={0} aria-label="Source messages">
      {selection ? <ReferenceContent result={selection.result} reference={selection.reference}/> :
        <p>Select a citation in an answer to view its source.</p>}
    </div>
  </aside>;
}

function ReferenceContent({result, reference}: {result: Answer; reference: string}) {
  const citation = result.citations.find(item => String(item.ref) === reference);
  const messages = citation?.example ? result.conversations?.[citation.example - 1] : undefined;
  const sql = reference === 'SQL' ? result.sql : undefined;
  if (messages?.length) return <ol className="source-messages">{messages.map((message, index) => {
    const timestamp = message.sent_at ? Date.parse(message.sent_at) : NaN;
    return <li key={index} aria-current={index === citation?.message_index ? 'true' : undefined}>
      <div className="message-meta">
        <strong>{message.speaker}</strong>
        {Number.isFinite(timestamp) && <time dateTime={message.sent_at ?? undefined}>{messageTime.format(timestamp)}</time>}
        {index === citation?.message_index && <span className="message-reference">Cited message [{reference}]</span>}
      </div>
      <p>{message.text}</p>
    </li>;
  })}</ol>;
  return citation ? <blockquote>{citation.quote}</blockquote> : sql ? <>
            <p>{sql.summary}</p>
            {result.scope.start && <p>{result.scope.start} through {result.scope.end}</p>}
            {sql.columns.length > 0 && <div className="table-wrap"><table>
              <thead><tr>{sql.columns.map((column, index) => <th scope="col" key={index}>{column}</th>)}</tr></thead>
              <tbody>{sql.rows.map((row, index) => <tr key={index}>{row.map((cell, i) => <td key={i}>{cell ?? 'Unknown'}</td>)}</tr>)}</tbody>
            </table></div>}
            {sql.truncated && <p>Only part of the verified result is shown.</p>}
          </> : <p>This reference is unavailable for this answer. Try a narrower question.</p>;
}
