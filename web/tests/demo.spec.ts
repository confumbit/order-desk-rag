import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
import type { Answer } from '../src/client';

test.beforeEach(async ({page}) => {
  await page.route('http://demo.test/', route => route.fulfill({path: 'dist/index.html'}));
  await page.route(/^http:\/\/demo\.test\/assets\/index-[\w-]+\.(?:css|js)$/, route =>
    route.fulfill({path: 'dist' + new URL(route.request().url()).pathname}));
});

async function ready(page: Page) {
  await page.route('**/demo-status', route => route.fulfill({json: {state: 'ready'}}));
}

function answer(overrides: Partial<Answer> = {}): Answer {
  return {answer: 'A result. [1] Again [1]. Missing [9]. <img src=x>', citations: [{ref: 1, quote: 'Reviewed example.'}],
    tools: ['retrieve_conversations'], outcome: 'answered', scope: {retrieved_episodes: 1}, limitations: [], ...overrides};
}

test('six offline walkthroughs, evidence focus, and diagram paths', async ({page}, info) => {
  const apiRequests: string[] = [];
  await page.route('**/demo-status', route => route.abort());
  await page.route('**/ask', route => { apiRequests.push(route.request().url()); return route.abort(); });
  await page.goto('/');
  await expect(page.getByText('Live API offline')).toBeVisible();
  const accordions = page.locator('#examples details').filter({has: page.locator('summary .example-question')});
  await expect(accordions).toHaveCount(6);
  const repo = 'https://github.com/confumbit/order-desk-rag';
  const github = page.getByRole('link', {name: 'GitHub', exact: true});
  const worked = page.getByRole('link', {name: 'Open a worked example'});
  await expect(github).toHaveAttribute('href', repo);
  await expect(page.getByRole('link', {name: 'Retrieval methodology and limitations', exact: false}))
    .toHaveAttribute('href', repo + '#retrieval-benchmark');
  for (const item of [github, page.getByRole('heading', {name: 'Pharmacy Intelligence Assistant Demo', exact: true}),
    page.getByText('Explore pharmacy sales and multilingual customer conversations with hybrid RAG.', {exact: true}),
    worked, page.getByLabel('Your question')]) {
    await expect(item).toBeInViewport({ratio: 1});
  }
  expect(await page.evaluate(() => scrollY)).toBe(0);
  await page.screenshot({path: info.outputPath('first-screen.png')});
  await worked.press('Enter');
  await expect(accordions.first().locator(':scope > summary')).toBeFocused();
  await expect(accordions.first().locator('.answer-text')).toBeInViewport();
  await expect(accordions.first().getByText('Saved example · Synthetic illustration')).toBeVisible();
  await accordions.first().locator(':scope > summary').click();
  for (const row of await accordions.all()) {
    const toggle = row.locator(':scope > summary');
    await toggle.focus();
    await page.keyboard.press('Enter');
    await expect(row.getByText('Saved example · Synthetic illustration')).toBeVisible();
  }
  const message = accordions.first().getByRole('button', {name: 'View message 1'});
  await message.focus();
  await page.keyboard.press('Enter');
  const dialog = page.getByRole('dialog');
  await expect(dialog.locator('li')).toHaveCount(3);
  await expect(dialog.locator('[aria-current="true"]')).toContainText('Rejunet plain tablet, 10 chahiye.');
  await expect(dialog.getByText('We can arrange it by tomorrow.')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(message).toBeFocused();
  await accordions.first().getByRole('link', {name: 'Show workflow'}).click();
  await expect(page.getByLabel('Highlight a workflow')).toHaveValue('combined');
  for (const option of ['sql', 'search', 'combined', 'clarify', 'unsupported', 'filtered', 'reopen']) {
    await page.getByLabel('Highlight a workflow').selectOption(option);
    await expect(page.locator('.path-text')).toBeVisible();
  }
  await page.getByRole('button', {name: 'BM25 keyword search'}).focus();
  await page.keyboard.press('Enter');
  await expect(page.getByText('Lexical search ranks')).toBeVisible();
  expect(apiRequests).toEqual([]);
  expect(await page.locator('body').evaluate(body => body.scrollWidth)).toBeLessThanOrEqual(info.project.use.viewport!.width);
  for (const row of await accordions.all()) await row.locator(':scope > summary').click();
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({path: info.outputPath('portfolio.png'), fullPage: true});
  if (info.project.name === 'desktop') {
    await page.setViewportSize({width: 1440, height: 1470});
    await accordions.first().locator(':scope > summary').evaluate(summary => (summary as HTMLElement).click());
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({path: info.outputPath('portfolio-preview.png'), animations: 'disabled'});
  }
});

test('memory eviction, explicit reset, repeated citations, and an independent example thread', async ({page}) => {
  await ready(page);
  const requests: {question: string; history: {question: string}[]}[] = [];
  await page.route('**/ask', route => {
    requests.push(route.request().postDataJSON());
    return route.fulfill({json: answer({
      citations: [{ref: 1, quote: 'Reviewed example.', example: 1, message_index: 1}],
      conversations: [[{speaker: 'Customer', text: 'Earlier message'},
        {speaker: 'Pharmacy', text: 'Reviewed example.', sent_at: '2026-08-10T05:12:00Z'},
        {speaker: 'Customer', text: 'Later message'}]],
    })});
  });
  await page.goto('/');
  await expect(page.getByText('Live questions available')).toBeVisible();
  expect(requests).toHaveLength(0);
  const composer = page.getByRole('textbox', {name: 'Your question'});
  for (const i of [1, 2, 3, 4, 5]) {
    await composer.fill('Question ' + i);
    await composer.press('Enter');
    await expect(page.getByRole('heading', {name: 'Question ' + i})).toBeVisible();
  }
  expect(requests[4].history.map(turn => turn.question)).toEqual(['Question 2', 'Question 3', 'Question 4']);
  const current = page.locator('.live-turn').first();
  await expect(page.locator('.live-turn')).toHaveCount(5);
  const pane = page.getByRole('complementary', {name: 'Source evidence'});
  await expect(current.getByRole('button', {name: 'View message 1'})).toHaveCount(2);
  await expect(current.locator('img')).toHaveCount(0);
  await current.getByRole('button', {name: 'View message 1'}).first().click();
  await expect(pane.getByRole('listitem')).toHaveCount(3);
  await expect(pane.locator('[aria-current="true"]')).toContainText('Reviewed example.');
  const timestamp = pane.locator('[aria-current="true"] time');
  await expect(timestamp).toHaveAttribute('datetime', '2026-08-10T05:12:00Z');
  await expect(timestamp).toContainText('10:42');
  await expect(pane.locator('time')).toHaveCount(1);
  await pane.getByRole('button', {name: 'Close evidence'}).click();
  await current.getByRole('button', {name: 'View message 9'}).click();
  await expect(pane.getByText('This reference is unavailable', {exact: false})).toBeVisible();
  await page.getByRole('button', {name: 'Close evidence'}).click();
  const first = page.locator('#examples > .examples > details').first();
  await first.locator(':scope > summary').click();
  await first.getByRole('button', {name: 'Run live'}).click();
  const conversation = page.getByRole('combobox', {name: 'Conversation', exact: true});
  await expect(conversation).toHaveValue('1');
  await expect(page.locator('.live-turn')).toHaveCount(1);
  expect(requests.at(-1)?.history).toEqual([]);
  await conversation.selectOption('0');
  await expect(page.getByRole('heading', {name: 'Question 5'})).toBeVisible();
  await page.getByRole('button', {name: 'New Chat'}).click();
  await expect(page.locator('.live-turn')).toHaveCount(0);
  await expect(composer).toBeFocused();
  await composer.fill('After reset');
  await composer.press('Enter');
  await expect(page.getByRole('heading', {name: 'After reset'})).toBeVisible();
  expect(requests.at(-1)?.history).toEqual([]);
  await page.reload();
  await expect(page.locator('.live-turn')).toHaveCount(0);
});

test('long answer and open citation keep the composer accessible', async ({page}, info) => {
  await ready(page);
  const line = 'The reviewed messages describe an availability check and a later response.';
  await page.route('**/ask', route => route.fulfill({json: answer({
    answer: 'One customer asked about availability. [1]\n\n' + Array(24).fill(line).join('\n\n'),
    citations: [{ref: 1, quote: 'Reviewed example.', example: 1, message_index: 9}],
    conversations: [Array.from({length: 24}, (_, index) => ({
      text: index === 9 ? 'Reviewed example.' : line,
      speaker: index % 2 ? 'Pharmacy' : 'Customer',
    }))],
  })}));
  await page.goto('/');
  const composer = page.getByRole('textbox', {name: 'Your question'});
  await expect(composer).toBeInViewport();
  await expect(page.getByText('Live questions available')).toBeVisible();
  await composer.fill('What did customers ask about availability?');
  await composer.press('Enter');
  const chat = page.locator('.chat-transcript');
  const source = page.locator('.evidence-scroll');
  const citation = page.getByRole('button', {name: 'View message 1'});
  await expect(citation).toBeInViewport();
  await citation.click();
  await expect(source.locator('[aria-current="true"]')).toBeInViewport();
  expect(await source.evaluate(node => node.scrollTop)).toBeGreaterThan(0);
  await expect(page.getByText('Cited message [1]')).toBeVisible();
  if (info.project.name === 'desktop') {
    const evidenceOffset = await source.evaluate(node => node.scrollTop);
    await chat.evaluate(node => { node.scrollTop = node.scrollHeight; });
    await expect(composer).toBeInViewport();
    expect(await source.evaluate(node => node.scrollTop)).toBe(evidenceOffset);
    await chat.evaluate(node => { node.scrollTop = 0; });
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({path: info.outputPath('long-answer-citation.png'), fullPage: true});
  await page.getByRole('button', {name: 'Close evidence'}).click();
  await expect(citation).toBeFocused();
});

test('carry resolved choices through eviction while displaying the buyer’s words', async ({page}) => {
  await ready(page);
  const script = [
    ['Rank sales', 'Rank sales', 'Which measure?'],
    ['Revenue', 'Rank sales by revenue', 'Which period?'],
    ['First week', 'Rank first-week sales by revenue', 'Which category?'],
    ['Tablets', 'Rank first-week tablet sales by revenue', 'How many?'],
    ['Three', 'Top three tablets by first-week revenue', 'Ranking returned'],
    ['How many chats had no reply?', 'How many chats had no reply?', 'Count returned'],
    ['What was total revenue?', 'What was total revenue?', 'Total returned'],
  ];
  const histories: string[][] = [];
  await page.route('**/ask', route => {
    const [, history_question, reply] = script[histories.length];
    histories.push(route.request().postDataJSON().history.map((turn: {question: string}) => turn.question));
    return route.fulfill({json: answer({history_question, answer: reply,
      outcome: reply.endsWith('?') ? 'clarify' : 'answered'})});
  });
  await page.goto('/');
  await expect(page.getByText('Live questions available')).toBeVisible();
  const composer = page.getByRole('textbox', {name: 'Your question'});
  for (const [index, [question]] of script.entries()) {
    await composer.fill(question);
    await composer.press('Enter');
    await expect(page.locator('.live-turn h3')).toHaveText(script.slice(0, index + 1).reverse().map(row => row[0]));
    expect(histories[index]).toEqual(script.slice(Math.max(0, index - 3), index).map(row => row[1]));
  }
});

test('a new question appears at the top immediately even when reading older answers', async ({page}) => {
  await ready(page);
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/ask', async route => {
    const {question} = route.request().postDataJSON();
    if (question === 'Newest') await hold;
    await route.fulfill({json: answer({answer: question === 'Newest' ? 'Latest answer' : 'Long answer. '.repeat(300)})});
  });
  await page.goto('/');
  const chat = page.locator('.chat-transcript');
  const composer = page.getByLabel('Your question');
  await expect(page.getByText('Live questions available')).toBeVisible();
  for (const question of ['Older', 'Previous', 'Newest']) {
    await composer.fill(question);
    await composer.press('Enter');
    if (question === 'Newest') break;
    await expect(chat.locator('.answer-text').first()).toContainText('Long answer');
    await expect(chat.locator('.pending')).toHaveCount(0);
    await chat.evaluate(node => { node.scrollTop = node.scrollHeight; });
    expect(await chat.evaluate(node => node.scrollTop)).toBeGreaterThan(0);
  }
  await expect(chat.locator('h3')).toHaveText(['Newest', 'Previous', 'Older']);
  await expect(chat.locator('.pending')).toBeInViewport();
  expect(await chat.evaluate(node => node.scrollTop)).toBe(0);
  release();
  await expect(chat.locator('.answer-text').first()).toHaveText('Latest answer');
  await expect(chat.locator('h3').first()).toBeInViewport();
  expect(await chat.evaluate(node => node.scrollTop)).toBe(0);
});

test('streamed claims reset during fallback and final citations open', async ({page}) => {
  await ready(page);
  await page.addInitScript(result => {
    const fetchRequest = window.fetch.bind(window);
    window.fetch = (input, init) => {
      if (input !== '/ask') return fetchRequest(input, init);
      const encoder = new TextEncoder();
      const stream = new ReadableStream({
        start(controller) {
          controller.enqueue(encoder.encode('{"progress":"routing"}\n'));
          window.addEventListener('frame', event => {
            const bytes = encoder.encode(JSON.stringify((event as CustomEvent).detail) + '\n');
            for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
          });
          window.addEventListener('finish-test-answer', () => {
            controller.enqueue(encoder.encode(JSON.stringify({status: 200, body: result}) + '\n'));
            controller.close();
          }, {once: true});
        },
      });
      return Promise.resolve(new Response(stream, {headers: {'Content-Type': 'application/x-ndjson'}}));
    };
  }, answer({answer: 'Recovered answer [1]'}));
  await page.goto('/');
  await page.getByRole('textbox', {name: 'Your question'}).fill('Show sales');
  await page.getByRole('button', {name: 'Ask live'}).click();
  const send = (detail: object) => page.evaluate(value =>
    window.dispatchEvent(new CustomEvent('frame', {detail: value})), detail);
  const pending = page.locator('.pending');
  await expect(pending).toContainText('Understanding');
  for (const [progress, label] of [['sql', 'Analysing'], ['search', 'Searching'],
    ['reranking', 'Identifying'], ['writing', 'Writing']]) {
    await send({progress});
    await expect(pending).toContainText(label);
  }
  const draft = page.getByLabel('Answer in progress');
  await send({claim: '₹50 [SQL]'});
  await expect(draft).toContainText('₹50 [SQL]');
  await send({claim: 'First attempt [1]'});
  await expect(draft).toContainText('₹50 [SQL] First attempt [1]');
  await expect(draft.getByRole('button')).toHaveCount(0);
  await send({progress: 'provider_error'});
  await expect(draft).toHaveCount(0);
  await send({progress: 'switching_model'});
  await expect(pending).toContainText('Switching to another Gemini model');
  await send({progress: 'switching_connection'});
  await expect(pending).toContainText('backup');
  await send({claim: 'Recovered answer [1]'});
  await expect(draft).toContainText('Recovered answer [1]');
  await page.evaluate(() => window.dispatchEvent(new Event('finish-test-answer')));
  await expect(draft).toHaveCount(0);
  await expect(page.locator('.live-turn')).toHaveCount(1);
  await page.locator('.live-turn .citation').click();
  await expect(page.getByRole('complementary', {name: 'Source evidence'})).toContainText('Reviewed example.');
});

test('an interrupted draft cannot enter follow-up history', async ({page}) => {
  await ready(page);
  await page.addInitScript(() => {
    const original = window.fetch.bind(window);
    let first = true;
    window.fetch = (input, init) => {
      if (input !== '/ask' || !first) return original(input, init);
      first = false;
      return Promise.resolve(new Response('{"claim":"Interrupted [1]"}\n', {
        headers: {'Content-Type': 'application/x-ndjson'},
      }));
    };
  });
  await page.goto('/');
  const composer = page.getByLabel('Your question');
  await composer.fill('Show sales');
  await composer.press('Enter');
  await expect(page.getByRole('alert')).toContainText('answer stream was interrupted');
  await expect(page.locator('.live-turn')).toHaveCount(0);
  await page.route('**/ask', route => route.fulfill({json: answer()}));
  const next = page.waitForRequest('**/ask');
  await composer.press('Enter');
  expect((await next).postDataJSON().history).toEqual([]);
});

test('quota, outages, evidence shapes, and reset during a pending request', async ({page}) => {
  await ready(page);
  await page.goto('/');
  const composer = page.getByRole('textbox', {name: 'Your question'});
  const send = async (question: string) => {
    await composer.fill(question);
    await page.getByRole('button', {name: 'Ask live'}).click();
  };
  for (const [error, status, copy] of [
    ['provider_unavailable', 503, 'Gemini is temporarily unavailable'],
    ['records_unavailable', 503, 'pharmacy records could not be loaded'],
    ['assistant_timeout', 503, 'took too long'],
    ['invalid_response', 503, 'unreadable response'],
    ['provider_limit', 429, 'Gemini reached its usage limit'], ['daily_limit', 429, 'Today’s free demo allowance'],
    ['assistant_unavailable', 503, 'Live answers are temporarily unavailable'],
    ['invalid_dates', 422, 'Choose dates within'],
  ] as const) {
    await page.route('**/ask', route => route.fulfill({status, json: {error}}), {times: 1});
    await send('Keep this draft');
    await expect(page.getByRole('alert')).toContainText(copy);
    await expect(composer).toHaveValue('Keep this draft');
  }
  const shapes: Partial<Answer>[] = [
    {answer: 'Which measure?', outcome: 'clarify', tools: [], citations: []},
    {answer: 'Outside scope.', outcome: 'unsupported', tools: [], citations: []},
    {answer: 'No supporting evidence.', outcome: 'incomplete', tools: [], citations: []},
    {answer: '1. Product ₹1,000.50 [SQL]', tools: ['execute_sql'], citations: [],
      sql: {summary: 'Net sales', columns: ['INR'], rows: [['₹1,000.50']], truncated: true}},
    {answer: 'Mixed evidence [SQL] [1]', tools: ['execute_sql', 'retrieve_conversations']},
  ];
  for (const shape of shapes) {
    await page.route('**/ask', route => route.fulfill({json: answer(shape)}), {times: 1});
    await send('Test ' + shape.answer);
    await expect(page.locator('.live-turn').first().locator('.answer-text')).toContainText(shape.answer!.split(' [')[0]);
  }
  let release!: () => void;
  const delay = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/ask', async route => {
    await delay;
    await route.fulfill({json: answer({answer: 'Late answer'})}).catch(() => {});
  }, {times: 1});
  await send('Pending question');
  await expect(page.getByText('Waiting for an answer…')).toBeVisible();
  await page.getByRole('button', {name: 'New Chat'}).click();
  release();
  await expect(page.locator('.live-turn')).toHaveCount(0);
  await expect(composer).toHaveValue('');
  await page.route('**/ask', route => route.fulfill({status: 429, headers: {'Retry-After': '60'},
    json: {error: 'minute_limit'}}), {times: 1});
  await send('Quota question');
  await expect(page.getByRole('alert')).toContainText('remaining.');
});
