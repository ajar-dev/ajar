import { element } from './report.js';
import { signalTitles } from './analysis.js';
let dataPromise;
// The site's AI results: web/site/data/panel.json, built by tools/build_site_panel.py from the saved
// 3-AI panel. Nothing here calls an AI.
async function savedPanel() {
  if (!dataPromise) dataPromise = fetch('data/panel.json').then(async r => {
    if (!r.ok) throw new Error('Saved panel results could not be loaded.');
    const data = await r.json();
    if (data.format !== 'ajar.site-panel/1' || !Array.isArray(data.examples) || !Array.isArray(data.history)) throw new Error('Saved panel results have an unsupported format.');
    return data;
  }).catch(error => { dataPromise = null; throw error; });
  return dataPromise;
}
function tabs(labels, target, render) {
  const bar = element('div', 'tabs'); bar.setAttribute('role', 'tablist'); bar.setAttribute('aria-label', 'Example selection');
  const buttons = labels.map((text, i) => {
    const b = element('button', '', text); b.type = 'button'; b.id = `example-tab-${i}`; b.setAttribute('role', 'tab'); b.setAttribute('aria-controls', target.id);
    b.addEventListener('click', () => select(i)); bar.append(b); return b;
  });
  function select(index, focus = false) {
    buttons.forEach((b, i) => { b.setAttribute('aria-selected', String(i === index)); b.tabIndex = i === index ? 0 : -1; });
    target.setAttribute('role', 'tabpanel'); target.setAttribute('aria-labelledby', buttons[index].id); render(index);
    if (focus) buttons[index].focus();
  }
  bar.addEventListener('keydown', event => {
    const current = buttons.indexOf(document.activeElement); if (current < 0) return;
    let next; if (event.key === 'ArrowRight') next = (current + 1) % buttons.length; else if (event.key === 'ArrowLeft') next = (current - 1 + buttons.length) % buttons.length; else if (event.key === 'Home') next = 0; else if (event.key === 'End') next = buttons.length - 1; else return;
    event.preventDefault(); select(next, true);
  });
  select(0); return bar;
}
export const PANEL_NOTICE = 'Pre-computed. Each AI answered on its own; the result shows what at least 2 agreed on.';
export const PANEL_CAUTION = 'Agreement is not proof. Ajar flags patterns in the request, never the person.';
const levelWords = { low: 'Low', medium: 'Medium', high: 'High' };
const verdictWords = { ...levelWords, no_agreement: 'No agreement', not_enough_answers: 'Not enough answers' };
// What a provider that did not analyze is shown as. Shown as it is, never hidden or counted as a vote.
export const statusWords = {
  declined: 'Declined to answer. Not counted as a vote.',
  invalid_format: 'Answered in an invalid format. Not counted as a vote.',
  truncated: 'Answer was cut off. Not counted as a vote.',
  model_mismatch: 'Answered by a different model than requested. Not counted as a vote.',
  error: 'No answer (error). Not counted as a vote.',
  not_run: 'Not run for this request. Not counted as a vote.',
};
const avatars = { claude: 'claude', gpt: 'chatgpt', gemini: 'gemini' };
const shortNames = { claude: 'Claude', gpt: 'GPT', gemini: 'Gemini' };
function levelBadge(level, prefix = '') {
  const badge = element('span', 'attention', `${prefix}${verdictWords[level] || 'Not analyzed'}`); badge.dataset.level = level || 'none'; return badge;
}
function voteLine(record) {
  const votes = record.attention_votes || {}, ids = Object.keys(votes), total = ids.length || 3;
  if (levelWords[record.verdict]) {
    const same = ids.filter(id => votes[id] === record.verdict).length;
    return `${same} of ${total} AIs gave ${levelWords[record.verdict]}.`;
  }
  if (record.verdict === 'no_agreement') return `No level got 2 votes: ${ids.map(id => `${shortNames[id] || id} ${verdictWords[votes[id]] || 'did not analyze'}`).join(', ')}.`;
  return 'Fewer than 2 AIs analyzed this request, so nothing is combined.';
}
function panelResult(record) {
  const box = element('section', 'panel-result'); box.dataset.level = record.verdict;
  box.setAttribute('aria-label', 'Panel result');
  const head = element('div', 'review-heading');
  const label = element('span', 'case-label', record.label);
  head.append(element('h4', '', 'Panel result'), label, levelBadge(record.verdict, 'Review attention: '));
  box.append(head, element('p', 'panel-votes', voteLine(record)));
  const signals = record.signals || [];
  if (signals.length) {
    const list = element('ul', 'panel-signals');
    for (const s of signals) {
      const li = element('li'); li.dataset.type = s.type;
      li.append(element('strong', '', signalTitles[s.type] || 'Pattern worth reviewing'), element('span', 'signal-votes', `${s.providers.length} of 3 AIs · ${s.providers.map(p => shortNames[p] || p).join(', ')}`));
      list.append(li);
    }
    box.append(list);
  } else box.append(element('p', 'empty-note', 'No pressure signal was reported by at least 2 AIs. That is not a guarantee about a person or a future access decision.'));
  return box;
}
export function aiCard(provider) {
  const card = element('article', 'ai-card'); card.dataset.provider = provider.id; card.dataset.status = provider.status;
  const head = element('header', 'ai-card-head');
  const avatar = element('img', 'ai-avatar'); avatar.src = `assets/actors/masters/${avatars[provider.id] || 'claude'}-normal-idle.svg`; avatar.alt = ''; avatar.width = 56; avatar.height = 50;
  const who = element('div', 'ai-who'); who.append(element('h5', '', provider.name), element('p', 'model-id', provider.answered_by || provider.model_requested || 'no model answered'));
  head.append(avatar, who);
  if (provider.status === 'analyzed') head.append(levelBadge(provider.attention));
  else { const badge = element('span', 'attention', provider.status === 'declined' ? 'Declined' : 'No vote'); badge.dataset.level = 'none'; head.append(badge); }
  card.append(head);
  if (provider.status !== 'analyzed') {
    card.append(element('p', 'ai-status', statusWords[provider.status] || statusWords.error));
    return card;
  }
  const signals = provider.signals || [];
  if (signals.length) {
    const list = element('ul', 'ai-signals');
    for (const s of signals) { const li = element('li'); li.dataset.type = s.type; li.append(element('strong', '', signalTitles[s.type] || 'Pattern worth reviewing'), element('span', '', s.reason)); list.append(li); }
    card.append(list);
    const quotes = element('details', 'ai-quotes'); quotes.append(element('summary', '', 'Quoted lines'));
    for (const s of signals) quotes.append(element('blockquote', '', s.excerpt));
    card.append(quotes);
  } else {
    card.append(element('p', 'ai-none', 'No pressure signals.'));
    if (provider.looks_normal?.length) { const list = element('ul', 'normal-list'); provider.looks_normal.forEach(t => list.append(element('li', '', t))); card.append(list); }
  }
  if (provider.dropped_signals) card.append(element('p', 'fine-print', `${provider.dropped_signals} signal(s) removed: the quoted line was not in the request.`));
  return card;
}
export function panelReview(record) {
  const box = element('div', 'panel-review');
  box.append(panelResult(record));
  const notice = element('p', 'panel-notice'); notice.append(element('span', '', PANEL_NOTICE), element('span', '', PANEL_CAUTION)); box.append(notice);
  box.append(element('h4', 'ai-cards-title', 'How each AI answered'));
  const cards = element('div', 'ai-cards'); (record.providers || []).forEach(p => cards.append(aiCard(p))); box.append(cards);
  if (record.request) {
    const d = element('details'); d.append(element('summary', '', 'Read the example request'), element('div', 'request-text', record.request)); box.append(d);
  }
  const provenance = element('details'); provenance.append(element('summary', '', 'Show where these answers come from'));
  provenance.append(element('p', 'case-provider', `Source: ${record.provenance.path} (sha256 ${record.provenance.sha256.slice(0, 12)}…)`));
  for (const p of record.providers || []) provenance.append(element('p', 'case-provider', `${p.name}: requested ${p.model_requested}, answered by ${p.answered_by || 'none'}, recorded ${p.recorded_at || 'unknown'}`));
  box.append(provenance);
  return box;
}
function sourceLink(url, text) { const a = element('a', '', text); a.href = url; a.target = '_blank'; a.rel = 'noopener noreferrer'; return a; }
export async function openExamples(kind) {
  const dialog = document.querySelector('#examples-dialog'), content = document.querySelector('#examples-content');
  document.querySelector('#examples-title').textContent = kind === 'history' ? 'Trust builds. Access follows.' : 'The request matters, too.';
  document.querySelector('#examples-kicker').textContent = kind === 'history' ? 'XZ · A HISTORICAL REPLAY' : 'PRE-COMPUTED EXAMPLES';
  document.querySelector('#examples-deck').textContent = kind === 'history' ? 'A short 2021–2024 timeline, focused on access decisions. The 3 AIs read the 2022 discussions.' : 'Two example requests, each read in advance by 3 AIs on their own. Look at the wording, never judge the person.';
  content.replaceChildren(element('p', 'empty-note', 'Loading saved examples…'));
  if (!dialog.open) dialog.showModal();
  try {
    const data = await savedPanel(); if (!dialog.open) return;
    const panel = element('div', 'case-panel'); panel.id = 'case-panel';
    let bar;
    if (kind === 'requests') {
      bar = tabs(['A scoped request', 'A pressured request'], panel, i => {
        const record = data.examples[i]; panel.replaceChildren(element('span', 'case-badge', 'PRE-COMPUTED EXAMPLE'), element('h3', '', i === 0 ? 'A specific way to help.' : 'More access, under a deadline.'), panelReview(record));
      });
    } else {
      const history = [
        { year: '2021', title: 'Contributions begin.', text: 'A contributor began submitting patches. Contributions and familiarity built trust over time.', source: 'https://research.swtch.com/xz-timeline' },
        { year: '2022', title: 'Pressure enters the conversation.', text: 'Public discussions include repeated pressure to hand over maintainership. Below, 3 AIs read that wording on their own, without judging anyone.' },
        { year: '2023', title: 'Responsibility grows.', text: 'The contributor was involved in maintaining and releasing the project. Trust now came with the ability to affect what others received.', source: 'https://research.swtch.com/xz-timeline' },
        { year: '2024', title: 'A compromise becomes public.', text: 'A backdoor was publicly reported in March 2024. The lesson here is about access decisions and project stewardship.', source: 'https://cert.europa.eu/publications/security-advisories/2024-032/' },
      ];
      bar = tabs(history.map(item => item.year), panel, i => {
        const year = history[i]; panel.replaceChildren(element('p', 'case-year', year.year), element('h3', '', year.title), element('p', '', year.text));
        if (i === 1) {
          const select = element('select', 'case-select'); select.setAttribute('aria-label', 'Saved historical review');
          const records = data.history;
          records.forEach((r, index) => { const option = element('option', '', r.id.includes('both-threads') ? 'Both discussions, in date order' : r.id.includes('java-thread') ? 'Maintainer-access discussion' : 'Contribution discussion'); option.value = String(index); select.append(option); });
          const result = element('div'); result.append(panelReview(records[0]));
          select.addEventListener('change', () => result.replaceChildren(panelReview(records[Number(select.value)])));
          panel.append(element('p', 'history-context', 'Saved 2022 analyses, historical. The signals describe patterns in the request, not a person’s identity or intent. Personal details and attack mechanics are not shown.'), select, result);
        } else {
          panel.append(element('p', 'history-context', 'Historical context only. No AI reading is supplied for this year.'));
          const p = element('p', 'history-links'); p.append(sourceLink(year.source, 'Read the historical source ↗')); panel.append(p);
        }
        const note = element('p', 'history-links'); note.append(sourceLink('https://openssf.org/blog/2024/04/15/open-source-security-openssf-and-openjs-foundations-issue-alert-for-social-engineering-takeovers-of-open-source-projects/', 'OpenSSF / OpenJS: recognizing pressure patterns ↗')); panel.append(note);
      });
    }
    content.replaceChildren(bar, panel);
  } catch {
    content.replaceChildren(element('p', 'form-error', 'Saved panel results could not be loaded. No analysis was generated. Close this panel and try again.'));
  }
}
