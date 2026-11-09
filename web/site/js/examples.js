import { element } from './report.js';
import { signalTitles } from './analysis.js';
let dataPromise;
async function savedReviews() {
  if (!dataPromise) dataPromise = fetch('data/reviews.json').then(async r => {
    if (!r.ok) throw new Error('Saved reviews could not be loaded.');
    const data = await r.json();
    if (!Array.isArray(data.examples) || !Array.isArray(data.history)) throw new Error('Saved reviews have an unsupported format.');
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
function review(record, historical = false) {
  const box = element('div');
  const head = element('div', 'review-heading'); head.append(element('h4', '', 'Saved Claude review'));
  const attention = element('span', 'attention', `Review attention: ${record.analysis.attention}`); attention.dataset.level = record.analysis.attention; head.append(attention); box.append(head);
  box.append(element('p', 'case-provider', 'Pre-computed example · One provider · No panel consensus'));
  const signals = record.analysis.signals || [];
  if (!signals.length) box.append(element('p', 'empty-note', 'No pressure signals were flagged in this saved review. That is not a guarantee about a person or a future access decision.'));
  for (const signal of signals) {
    const section = element('article', 'signal'); section.append(element('h4', '', signalTitles[signal.type] || 'Pattern worth reviewing'));
    section.append(element('blockquote', '', signal.excerpt), element('p', '', signal.reason)); box.append(section);
  }
  if (!historical && record.analysis.looks_normal?.length) {
    box.append(element('h4', 'fine-print', 'Ordinary parts of the request'));
    const list = element('ul', 'normal-list'); record.analysis.looks_normal.forEach(text => list.append(element('li', '', text))); box.append(list);
  } else if (historical) box.append(element('p', 'history-context', 'The saved review also identifies ordinary project discussion. The signals describe patterns in the request, not a person’s identity or intent.'));
  if (record.request && !historical) {
    const d = element('details'); d.append(element('summary', '', 'Read the example request'), element('div', 'request-text', record.request)); box.append(d);
  }
  const provenance = element('details'); provenance.append(element('summary', '', 'Show saved-review provenance'));
  provenance.append(element('p', 'case-provider', `Source: ${record.provenance.path}`), element('p', 'case-provider', `Provider: ${record.provider.name} · ${record.provider.model}`), element('p', 'case-provider', `Recorded: ${record.recorded_at}`)); box.append(provenance);
  return box;
}
function sourceLink(url, text) { const a = element('a', '', text); a.href = url; a.target = '_blank'; a.rel = 'noopener noreferrer'; return a; }
export async function openExamples(kind) {
  const dialog = document.querySelector('#examples-dialog'), content = document.querySelector('#examples-content');
  document.querySelector('#examples-title').textContent = kind === 'history' ? 'Trust builds. Access follows.' : 'The request matters, too.';
  document.querySelector('#examples-kicker').textContent = kind === 'history' ? 'XZ · A HISTORICAL REPLAY' : 'PRE-COMPUTED EXAMPLES';
  document.querySelector('#examples-deck').textContent = kind === 'history' ? 'A short 2021–2024 timeline, focused on access decisions. Saved reviews cover the 2022 discussions.' : 'Two example requests, reviewed in advance. Look at the wording, never judge the person.';
  content.replaceChildren(element('p', 'empty-note', 'Loading saved examples…'));
  if (!dialog.open) dialog.showModal();
  try {
    const data = await savedReviews(); if (!dialog.open) return;
    const panel = element('div', 'case-panel'); panel.id = 'case-panel';
    let bar;
    if (kind === 'requests') {
      bar = tabs(['A scoped request', 'A pressured request'], panel, i => {
        const record = data.examples[i]; panel.replaceChildren(element('span', 'case-badge', 'PRE-COMPUTED EXAMPLE'), element('h3', '', i === 0 ? 'A specific way to help.' : 'More access, under a deadline.'), review(record));
      });
    } else {
      const history = [
        { year: '2021', title: 'Contributions begin.', text: 'A contributor began submitting patches. Contributions and familiarity built trust over time.', source: 'https://research.swtch.com/xz-timeline' },
        { year: '2022', title: 'Pressure enters the conversation.', text: 'Public discussions include repeated pressure to hand over maintainership. The saved reviews below analyze that wording, without judging anyone.' },
        { year: '2023', title: 'Responsibility grows.', text: 'The contributor was involved in maintaining and releasing the project. Trust now came with the ability to affect what others received.', source: 'https://research.swtch.com/xz-timeline' },
        { year: '2024', title: 'A compromise becomes public.', text: 'A backdoor was publicly reported in March 2024. The lesson here is about access decisions and project stewardship.', source: 'https://cert.europa.eu/publications/security-advisories/2024-032/' },
      ];
      bar = tabs(history.map(item => item.year), panel, i => {
        const year = history[i]; panel.replaceChildren(element('p', 'case-year', year.year), element('h3', '', year.title), element('p', '', year.text));
        if (i === 1) {
          const select = element('select', 'case-select'); select.setAttribute('aria-label', 'Saved historical review');
          const records = [...data.history].sort((a, b) => Number(b.id.includes('both-threads')) - Number(a.id.includes('both-threads')));
          records.forEach((r, index) => { const option = element('option', '', r.id.includes('both-threads') ? 'Both discussions, in date order' : r.id.includes('java-thread') ? 'Maintainer-access discussion' : 'Contribution discussion'); option.value = String(index); select.append(option); });
          const result = element('div'); result.append(review(records[0], true));
          select.addEventListener('change', () => result.replaceChildren(review(records[Number(select.value)], true)));
          panel.append(element('p', 'history-context', 'Pre-computed examples from the project’s saved 2022 analyses. Personal details and attack mechanics are not shown.'), select, result);
        } else {
          panel.append(element('p', 'history-context', 'Historical context only. No pre-computed AI review is supplied for this year.'));
          const p = element('p', 'history-links'); p.append(sourceLink(year.source, 'Read the historical source ↗')); panel.append(p);
        }
        const note = element('p', 'history-links'); note.append(sourceLink('https://openssf.org/blog/2024/04/15/open-source-security-openssf-and-openjs-foundations-issue-alert-for-social-engineering-takeovers-of-open-source-projects/', 'OpenSSF / OpenJS: recognizing pressure patterns ↗')); panel.append(note);
      });
    }
    content.replaceChildren(bar, panel);
  } catch {
    content.replaceChildren(element('p', 'form-error', 'Saved examples could not be loaded. No analysis was generated. Close this panel and try again.'));
  }
}
