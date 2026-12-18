import type { Answer } from './client';

export type Walkthrough = {
  question: string; label: string;
  route: 'combined' | 'filtered' | 'search' | 'clarify' | 'sql';
  result: Answer;
};
const scope = {start: '2026-08-01', end: '2026-08-31'};
type Message = [speaker: string, text: string, ref?: number];
const result = (answer: string, threads: Message[][], tools: string[], sql?: Answer['sql']): Answer => ({
  answer, tools, sql, limitations: [], scope,
  conversations: threads.map(thread => thread.map(([speaker, text]) => ({speaker, text}))),
  citations: threads.flatMap((thread, example) => thread.flatMap(([, quote, ref], message_index) =>
    ref === undefined ? [] : [{ref, quote, example: example + 1, message_index}])),
});

// Illustrations are authored for UI development. Quotes and amounts below are fictional.
export const examples: Walkthrough[] = [
  {
    question: 'How well did Rejunet tablets sell, and did customers have to wait for them?',
    label: 'SQL + hybrid RAG', route: 'combined',
    result: result('In August, the plain tablets recorded 24 net tablets sold and the SR variant recorded 9. [SQL]\n\nOne customer asked for 10 plain tablets and staff said they could have them the next day. The conversation ends there. [1] [2]',
      [[['Customer', 'Hello, do you have these in stock?'],
        ['Customer', 'Rejunet plain tablet, 10 chahiye.', 1],
        ['Pharmacy', 'We can arrange it by tomorrow.', 2]]],
      ['execute_sql', 'retrieve_conversations'],
      {summary: 'Net recorded units after returns, grouped by variant.', columns: ['Variant', 'Net tablets'], rows: [['Rejunet plain', 24], ['Rejunet SR', 9]]}),
  },
  {
    question: 'What were customers asking for in conversations we never replied to?',
    label: 'Filtered hybrid RAG', route: 'filtered',
    result: result('In this illustration, 14 conversations had no recorded staff reply. The two selected examples show an availability check and an estimate request. [SQL]\n\nOne customer asked whether a syrup was available. Another wanted the price of two packs of gauze. [1] [2]',
      [[['Customer', 'Hello.'], ['Customer', 'Is the sample syrup available?', 1]],
        [['Customer', 'Two packs of gauze ka estimate bhej do please.', 2]]],
      ['execute_sql', 'retrieve_conversations'],
      {summary: 'Distinct conversations with customer messages and zero staff replies in the reporting window.', columns: ['Matching conversations'], rows: [[14]]}),
  },
  {
    question: 'Have customers mentioned buying elsewhere because we took too long to respond?',
    label: 'Conversation search', route: 'search',
    result: result('One customer said they bought the item at another shop while waiting for a reply. The message supports that customer’s account. [1]',
      [[['Customer', 'Can you check if you have it?'],
        ['Pharmacy', 'Sorry for the delay. Do you still need it?'],
        ['Customer', 'Reply ka wait kiya, phir next shop se le liya.', 1]]], ['retrieve_conversations']),
  },
  {
    question: 'How do customers negotiate prices or ask for discounts?',
    label: 'Multilingual retrieval', route: 'search',
    result: result('One customer asked for a lower price on two boxes. The pharmacy offered ₹20 off. [1] [2]\n\nAnother compared the quoted price with an online listing. The exchange ends with the customer’s question. [3]',
      [[['Customer', 'Two boxes teesukunte discount istara?', 1], ['Pharmacy', 'We can reduce it by ₹20.', 2]],
        [['Pharmacy', 'It comes to ₹200.'], ['Customer', 'Online ₹180 dikha raha hai. Can you match?', 3]]],
      ['retrieve_conversations']),
  },
  {
    question: 'What are our best-selling medicines?',
    label: 'Clarification', route: 'clarify',
    result: result('Should I rank medicines by net units sold or net revenue after returns? How many products would you like to see?', [], []),
  },
  {
    question: 'Which three products brought in the most revenue in August after returns, and how much did each bring in?',
    label: 'Sales analytics', route: 'sql',
    result: result('For August 1–31, 2026, these three products led by net revenue after returns. [SQL]\n\n1. Sample tablets — ₹12,450.00\n2. Sample syrup — ₹10,820.50\n3. Sample capsules — ₹9,312.75',
      [], ['execute_sql'],
      {summary: 'Recorded POS net sales after returns, in INR.', columns: ['Product', 'Net revenue'], rows: [['Sample tablets', '₹12,450.00'], ['Sample syrup', '₹10,820.50'], ['Sample capsules', '₹9,312.75']]}),
  },
];
