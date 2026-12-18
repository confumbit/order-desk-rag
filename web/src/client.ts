export type Citation = { ref: number; quote: string; example?: number; message_index?: number | null };
export type ConversationMessage = { text: string; speaker: string; sent_at?: string | null };
export type SqlEvidence = { summary: string; columns: string[]; rows: (string | number | null)[][]; truncated?: boolean };
export type Step = { tool: string; status: 'completed' | 'failed'; detail?: string; elapsed_ms?: number };
export type Answer = {
  history_question?: string;
  conversations?: ConversationMessage[][];
  answer: string; citations: Citation[]; scope: { start?: string; end?: string; retrieved_episodes?: number };
  limitations: string[]; tools: string[]; steps?: Step[]; elapsed_ms?: number;
  sql?: SqlEvidence; example_token?: string | null; outcome?: 'answered' | 'clarify' | 'unsupported' | 'incomplete';
};
export type Exchange = { question: string; result: Answer };
export type Availability = 'ready' | 'invite_required' | 'disabled' | 'offline' | 'region_unavailable';

export class DemoError extends Error {
  constructor(public reason: string, public retryAfter?: number) { super(reason); }
}

async function json<T>(response: Response): Promise<T> {
  if (response.ok) return response.json() as Promise<T>;
  const body = await response.json().catch(() => ({})) as {error?: string};
  const seconds = response.headers.get('Retry-After');
  throw new DemoError(body.error ?? 'assistant_unavailable',
    seconds && /^\d+$/.test(seconds) ? Number(seconds) : undefined);
}

export async function availability(): Promise<Availability> {
  const response = await fetch('/demo-status', { cache: 'no-store', signal: AbortSignal.timeout(5000) });
  return (await json<{state: Availability}>(response)).state;
}
export async function unlock(invite: string) {
  await json(await fetch('/demo-session', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ invite }),
  }));
}
export async function ask(question: string, turns: Exchange[], signal: AbortSignal): Promise<Answer> {
  const history = turns.filter(turn => turn.result.outcome !== 'incomplete').slice(-3).map(({question, result}) => ({
    question: result.history_question ?? question,
    answer: Array.from(result.answer).slice(0, 1800).join(''), example_token: result.example_token,
  }));
  const response = await fetch('/ask', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, signal,
    body: JSON.stringify({ question, history }),
  });
  const result = await json<Answer>(response);
  if (typeof result.answer !== 'string' || !Array.isArray(result.citations) ||
      !Array.isArray(result.limitations) || !Array.isArray(result.tools) || !result.scope) {
    throw new DemoError('assistant_unavailable');
  }
  return result;
}
