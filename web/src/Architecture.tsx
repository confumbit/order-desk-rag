import { useState } from 'react';
import type { Walkthrough } from './examples';

const stages = [
  ['question', 'Question & recent turns', 'The live composer sends the question and up to three completed question and answer pairs.'],
  ['router', 'Gemini router', 'Chooses a workflow and resolves follow-up wording. The same routing call can generate four English search variants before SQL executes.'],
  ['clarify', 'Ask for clarification', 'A short question resolves an ambiguous reference, sales measure or list size without a lookup.'],
  ['unsupported', 'Explain the data gap', 'The assistant states what the available records can establish.'],
  ['sql', 'Validated SQL', 'Runs a scoped, read-only query against recorded facts. Sales-only questions go directly to answer generation.'],
  ['filter', 'Apply SQL evidence', 'Product names can guide search. A verified chat filter limits both ranking methods to the same matching conversations.'],
  ['queries', 'Original + four English variants', 'Strategy C uses the full question and four English probes. Search falls back to the original question if the probes are invalid.'],
  ['keyword', 'BM25 keyword search', 'Lexical search ranks overlapping words and medicine phrases.'],
  ['dense', 'Dense vector search', 'Vector search ranks by semantic similarity.'],
  ['hybrid', 'Hybrid ranking & RRF', 'Reciprocal rank fusion combines rankings from keyword and vector search.'],
  ['rerank', 'Flash-Lite reranking', 'Scores up to 50 chats and chooses evidence depth. If scoring is unavailable, the hybrid order supplies a fallback.'],
  ['open', 'Reopen cited example', 'A verified session reference can reopen a specific displayed example within the current scope.'],
  ['evidence', 'Select dialogue & SQL evidence', 'Reviewed dialogue and any recorded SQL figures support answer generation.'],
  ['answer', 'Generate grounded answer', 'The answer is recomputed from the current authorized evidence.'],
  ['check', 'Check citations & display', 'The answer links to message numbers and safe SQL evidence in this turn.'],
] as const;

type Path = Walkthrough['route'] | 'unsupported' | 'reopen';
const search = ['queries', 'keyword', 'dense', 'hybrid', 'rerank', 'evidence'];
const finish = ['answer', 'check'];
const paths: Record<Path, string[]> = {
  combined: ['sql', 'filter', ...search, ...finish],
  filtered: ['sql', 'filter', ...search, ...finish],
  search: [...search, ...finish],
  sql: ['sql', ...finish],
  clarify: ['clarify'],
  unsupported: ['unsupported'],
  reopen: ['open', 'evidence', ...finish],
};
const labels: Record<Path, string> = {
  combined: 'SQL + conversation search', filtered: 'SQL-filtered conversation search',
  search: 'Conversation search', sql: 'SQL only', clarify: 'Clarification',
  unsupported: 'Unsupported', reopen: 'Verified follow-up',
};

export function Architecture({ route, change }: { route: Path; change: (path: Path) => void }) {
  const [selected, select] = useState<string>('router');
  const active = ['question', 'router', ...paths[route]];
  const node = stages.find(stage => stage[0] === selected);
  function stage(id: string) {
    const row = stages.find(item => item[0] === id);
    return <button className={'stage' + (active.includes(id) ? ' active' : '')} key={id}
      type="button" aria-pressed={selected === id} onClick={() => select(id)}>
      {row?.[1]}{active.includes(id) && <span className="sr-only">, on selected path</span>}
    </button>;
  }
  return <section id="architecture">
    <p className="eyebrow">Architecture</p><h2>How an answer is built</h2>
    <label className="path-picker">Highlight a workflow
      <select value={route} onChange={event => change(event.target.value as Path)}>
        {Object.entries(labels).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
      </select>
    </label>
    <div className="diagram" aria-label="Answer workflow">
      {stage('question')}<span aria-hidden="true">↓</span>{stage('router')}
      <div className="branch-grid">
        <div><p>Missing a decision or evidence?</p>{stage('clarify')}{stage('unsupported')}<p>Return directly</p></div>
        <div><p>Recorded facts</p>{stage('sql')}<p>SQL only → Generate answer</p>
          {stage('filter')}<p>Mixed → Conversation search</p></div>
        <div><p>Conversation search</p>{stage('queries')}<span className="edge" aria-hidden="true">↙ ↘</span>
          <div className="rank-pair">{stage('keyword')}{stage('dense')}</div><span className="edge" aria-hidden="true">↘ ↙</span>
          {stage('hybrid')}<span className="edge" aria-hidden="true">↓</span>{stage('rerank')}
          <p>Or jump to cited dialogue</p>{stage('open')}<p>↓ Select evidence</p></div>
      </div>
      {stage('evidence')}<span aria-hidden="true">↓</span>{stage('answer')}<span aria-hidden="true">↓</span>{stage('check')}
    </div>
    <p className="path-text"><strong>{labels[route]}</strong> · {active.map(id => stages.find(s => s[0] === id)?.[1]).join(' → ')}</p>
    <div className="node-note" aria-live="polite"><strong>{node?.[1]}</strong><p>{node?.[2]}</p></div>
  </section>;
}
export type { Path };
