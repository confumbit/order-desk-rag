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
export type Availability = 'ready' | 'disabled' | 'offline' | 'region_unavailable';

export class DemoError extends Error {
  constructor(public reason: string, public retryAfter?: number) { super(reason); }
}

async function json<T>(response: Response): Promise<T> {
  if (response.ok) return response.json().catch(() => { throw new DemoError('invalid_response'); }) as Promise<T>;
  const body = await response.json().catch(() => ({})) as {error?: string};
  const seconds = response.headers.get('Retry-After');
  const fallback = response.status === 429 ? 'provider_limit' :
    [408, 504].includes(response.status) ? 'assistant_timeout' : 'assistant_unavailable';
  throw new DemoError(body?.error ?? fallback,
    seconds && /^\d+$/.test(seconds) ? Number(seconds) : undefined);
}

export async function availability(): Promise<Availability> {
  const response = await fetch('/demo-status', { cache: 'no-store', signal: AbortSignal.timeout(5000) });
  return (await json<{state: Availability}>(response)).state;
}
const progressText: Record<string, string> = {
  routing: 'Understanding your question…',
  sql: 'Analysing records with read-only SQL…',
  search: 'Searching conversations…',
  reranking: 'Identifying the most relevant evidence…',
  writing: 'Writing the answer and checking citations…',
  provider_limit: 'Gemini reached a usage limit. Checking available capacity…',
  provider_error: 'Gemini returned a temporary error. Checking whether the request can continue…',
  switching_model: 'Switching to another Gemini model after a limit or temporary error…',
  switching_connection: 'Trying the backup Gemini connection after repeated temporary errors…',
  retrying: 'Retrying the search request after a temporary error…',
};

type Progress = (message: string, draft: string) => void;

async function streamedAnswer(response: Response, progress: Progress): Promise<Answer> {
  const reader = response.body?.getReader();
  if (!reader) throw new DemoError('stream_interrupted');
  const decoder = new TextDecoder();
  let pending = '';
  let draft = '';
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) throw new DemoError('stream_interrupted');
      pending += decoder.decode(value, {stream: true});
      let end = pending.indexOf('\n');
      while (end !== -1) {
        const event = JSON.parse(pending.slice(0, end));
        pending = pending.slice(end + 1);
        if (typeof event.status === 'number') {
          if (event.status >= 400) throw new DemoError(event.body?.error ?? 'assistant_unavailable',
            /^\d+$/.test(event.retry_after ?? '') ? Number(event.retry_after) : undefined);
          return event.body;
        }
        if (Object.hasOwn(progressText, event.progress)) {
          draft = '';
          progress(progressText[event.progress], draft);
        } else if (typeof event.claim === 'string') {
          draft = draft ? draft + '\n' + event.claim : event.claim;
          progress(progressText.writing, draft);
        }
        end = pending.indexOf('\n');
      }
    }
  } catch (error) {
    if (error instanceof DemoError) throw error;
    throw new DemoError(error instanceof SyntaxError ? 'invalid_response' : 'stream_interrupted');
  } finally {
    await reader.cancel().catch(() => undefined);
  }
}

export async function ask(question: string, turns: Exchange[], signal: AbortSignal,
                          progress: Progress): Promise<Answer> {
  const history = turns.filter(turn => turn.result.outcome !== 'incomplete').slice(-3).map(({question, result}) => ({
    question: result.history_question ?? question,
    answer: Array.from(result.answer).slice(0, 1800).join(''), example_token: result.example_token,
  }));
  const response = await fetch('/ask', {
    method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/x-ndjson' }, signal,
    body: JSON.stringify({ question, history }),
  });
  const result = response.ok && response.headers.get('Content-Type')?.startsWith('application/x-ndjson')
    ? await streamedAnswer(response, progress) : await json<Answer>(response);
  if (!result || typeof result.answer !== 'string' || !Array.isArray(result.citations) ||
      !Array.isArray(result.limitations) || !Array.isArray(result.tools) || !result.scope) {
    throw new DemoError('invalid_response');
  }
  return result;
}
