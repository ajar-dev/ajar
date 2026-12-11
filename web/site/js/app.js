import { config } from './config.js';
import { parseRepo, validateResult, modelFor, roles, sourceLine } from './analysis.js';
import { endCard, confirmedSummary } from './story.js';
import { Scene } from './scene.js';
import { renderReport } from './report.js';
import { openExamples } from './examples.js';
import { narrationSteps, logLines } from './narration.js';
import { waitForServer } from './wake.js';
import { followJob, JobError } from './poll.js';


const $ = id => document.getElementById(id);
const hero = $('home'), scene = new Scene(hero), repoInput = $('repo');
const roleButtons = [...document.querySelectorAll('button[data-role]')];
let source = config.mode === 'api' ? 'api' : 'mock', sourceChosen = config.mode !== 'auto', role = 'write', busy = false, result = null, controller = null, requestId = 0;
const examples = ['ajar-dev/demo-autorelease', 'ajar-dev/demo-manual-release'];
repoInput.value = config.defaultRepo;
function setBusy(value) {
  busy = value; $('check-button').disabled = value; $('source-toggle').disabled = value; repoInput.readOnly = value;
  roleButtons.forEach(button => button.disabled = value);
  const demo = $('demo-switch'); if (demo) demo.disabled = value;
  $('check-button').querySelector('span').textContent = value ? 'Checking…' : 'Check';
}
function updateSource() {
  $('source-label').textContent = source === 'mock' ? 'Saved demo' : 'Live API';
  $('source-line').textContent = sourceLine(source);
  $('source-toggle').setAttribute('aria-label', source === 'mock' ? 'Use the live API instead of saved demo data' : 'Use saved demo data instead of the live API');
  // Saved demo: a quiet icon in the field switches between the two demo repositories.
  const slot = $('demo-slot'); slot.replaceChildren();
  if (source === 'mock') {
    const demo = document.createElement('button'); demo.type = 'button'; demo.id = 'demo-switch'; demo.className = 'demo-switch';
    const manual = repoInput.value.toLowerCase() === examples[1];
    const label = manual ? 'Try the auto-release demo' : 'Try the manual-release demo';
    demo.setAttribute('aria-label', label); demo.title = label;
    demo.innerHTML = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 7h11l-3-3m4 9H5l3 3"/></svg>';
    demo.addEventListener('click', () => { if (busy) return; clearResult(); repoInput.value = manual ? examples[0] : examples[1]; updateSource(); });
    slot.append(demo);
  }
}
// The narration: the card shows one line at a time, large, with a small counter ("3 of 12")
// that counts the lines as they appear in the card, one per step, from 1 to the number of
// steps; the whole list goes to the report ("What we checked", where unknowns fold). The
// status mark is drawn next to the line ("?" for unknown, never a safe-looking mark); the
// text alone is announced.
const statusMarks = { yes: '!', gated: '◐', no: '–', unknown: '?', info: '›' };
// In the report list, consecutive "Couldn’t confirm" steps share one line (see logLines).
let shownSteps = [], totalLines = 0;
const markFor = status => { const mark = document.createElement('span'); mark.className = 'step-mark'; mark.setAttribute('aria-hidden', 'true'); mark.textContent = statusMarks[status] || '›'; return mark; };
function clearLog(phase, steps = []) {
  shownSteps = []; totalLines = steps.length;
  $('checked-list').replaceChildren(); $('simulation-count').textContent = ''; $('simulation-copy').dataset.phase = phase;
  delete $('simulation-message').dataset.status;
}
function logStep(step) {
  shownSteps.push(step);
  const lines = logLines(shownSteps, role), line = lines.at(-1), message = $('simulation-message');
  $('checked-list').replaceChildren(...lines.map(l => {
    const item = document.createElement('li'); item.dataset.status = l.status;
    item.append(markFor(l.status), document.createTextNode(l.text)); return item;
  }));
  message.dataset.status = line.status; message.replaceChildren(markFor(line.status), document.createTextNode(line.text));
  $('simulation-count').textContent = totalLines ? `${shownSteps.length} of ${Math.max(totalLines, shownSteps.length)}` : '';
}
function selectRole(next) {
  if (!roles.includes(next) || busy) return;
  role = next; roleButtons.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.role === role)));
  scene.selectRole(roles.indexOf(role));
  if (result) runSimulation(result, false);
}
function clearResult() {
  result = null; requestId++; controller?.abort(); controller = null;
  scene.reset(); scene.selectRole(roles.indexOf(role));
  hero.dataset.result = 'idle';
  document.body.classList.remove('has-result'); document.body.classList.add('scroll-locked');
  clearLog('idle'); $('report').hidden = true; $('simulation-copy').hidden = true; $('shortcuts').hidden = false; $('view-report').hidden = true; $('skip-animation').hidden = true;
  $('form-error').hidden = true; repoInput.removeAttribute('aria-invalid');
  setBusy(false);
}
function showError(message, invalidInput = false, offerExamples = false) {
  scene.reset(); scene.selectRole(roles.indexOf(role)); setBusy(false);
  hero.dataset.result = 'error';
  $('simulation-copy').hidden = true; $('shortcuts').hidden = false; $('skip-animation').hidden = true;
  const error = $('form-error'); error.textContent = message; error.hidden = false;
  if (offerExamples) {
    // Never switch to saved data silently: the maintainer chooses, and the report is labeled as saved.
    const offer = document.createElement('button'); offer.type = 'button'; offer.className = 'inline-button';
    offer.textContent = 'Open a saved demo check instead (not this repository) ↗';
    offer.addEventListener('click', () => {
      if (busy) return; clearResult(); sourceChosen = true; source = 'mock'; repoInput.value = examples[0]; updateSource();
      $('check-form').requestSubmit();
    });
    error.append(document.createTextNode(' '), offer);
  }
  repoInput.setAttribute('aria-invalid', String(invalidInput));
  if (invalidInput) repoInput.focus(); else { error.tabIndex = -1; error.focus({ preventScroll: true }); }
}
function checkError(kind, status) {
  const messages = {
    not_found: 'This repository was not found or is private. Check the spelling and use a public repository.',
    forbidden: 'The server could not read this repository. No access conclusion was drawn.',
    rate_limited: 'GitHub’s API limit was reached. Try again later; no access conclusion was drawn.',
    network: 'The repository check could not connect. Check your connection and try again.',
    gh_not_logged_in: 'The analysis server needs its GitHub connection configured. No token is requested in this page.',
    gh_missing: 'The analysis server is not ready yet. Try a saved demo or contact the project maintainer.',
    gh_outdated: 'The analysis server needs an update. Try a saved demo for now.',
    invalid_repository: 'Use a repository as owner/repo.',
    invalid_intent: 'The analysis server did not accept this request. No access conclusion was drawn.',
    too_many_requests: 'Too many checks in the last minute. Wait a minute and try again; no access conclusion was drawn.',
    server_busy: 'The analysis server is busy with other checks. Try again in a minute; no access conclusion was drawn.',
    job_lost: 'This check was lost: the server restarted or the result expired. Start it again; no access conclusion was drawn.',
    busy: 'The analysis server reached its hourly check limit. Try again later; no access conclusion was drawn.',
    daily_limit: 'The analysis server reached its daily check limit. Try again tomorrow (UTC); no access conclusion was drawn.',
    github_unreachable: 'The analysis server could not reach GitHub. Try again later; no access conclusion was drawn.',
    timeout: 'The check took too long on the server. No access conclusion was drawn. Please try again.',
    internal_error: 'The check could not finish on the server. No access conclusion or recommendation was produced.',
    no_default_branch: 'This repository has no default branch to analyze.',
  };
  return messages[kind] || (status === 429 ? messages.rate_limited : status === 404 ? 'The live check is not available on this host. Switch to Saved demo, or connect the Ajar API server.' : status === 403 ? messages.forbidden : 'The check could not finish. No access conclusion or recommendation was produced.');
}
async function fetchCheck(repo, signal, onProgress = () => {}) {
  let url;
  if (source === 'mock') {
    const index = examples.indexOf(repo.toLowerCase());
    if (index === -1) throw new Error('Saved demo mode contains ajar-dev/demo-autorelease and ajar-dev/demo-manual-release. Choose one, or switch to Live API for another public repository.');
    url = `mock/${index === 0 ? 'demo-autorelease' : 'demo-manual-release'}.json`;
  } else {
    const params = new URLSearchParams({ repo, intent: config.intent });
    url = `${config.apiBase.replace(/\/$/, '')}/api/check?${params}`;
  }
  let response;
  try { response = await fetch(url, { signal, headers: { Accept: 'application/json' } }); }
  catch (error) { if (error.name === 'AbortError') throw error; throw new Error(checkError('network')); }
  if (source === 'api' && response.status === 202) {
    // The server started the check in the background: ask for the answer until it is ready.
    try { response = await followJob(response, { base: config.apiBase.replace(/\/$/, ''), fetch: (...args) => fetch(...args), signal, pollMs: config.pollMs, maxFailures: config.pollFailures, onProgress }); }
    catch (error) { if (error instanceof JobError) throw new Error(checkError(error.kind)); throw error; }
  }
  if (!response.ok) {
    let kind; try { kind = (await response.json())?.error?.kind; } catch { /* Plain HTTP error pages are not reports. */ }
    throw new Error(checkError(kind, response.status));
  }
  let data; try { data = await response.json(); } catch { throw new Error('The server returned a page instead of an Ajar report. Check the API connection or use a saved demo.'); }
  validateResult(data);
  if (!data.ok) throw new Error(checkError(data.error?.kind));
  if (data.repository.visibility !== 'public') throw new Error('This repository is private, or its visibility could not be confirmed. Use a public repository.');
  return data;
}
// What the card says while a check runs on the server: it can take a minute on a large repository.
function progressText({ elapsedMs, state }) {
  if (state === 'queued') return 'Waiting for the server to start this check…';
  const seconds = Math.floor(elapsedMs / 1000);
  return seconds < 8 ? 'Reading permissions and protections…' : `Still reading: large repositories take longer… ${seconds} s`;
}
function runSimulation(data, whatIf) {
  const model = modelFor(data, role, whatIf); model.steps = narrationSteps(model, data);
  setBusy(true); $('form-error').hidden = true;
  $('report').hidden = true; document.body.classList.add('scroll-locked'); document.body.classList.remove('has-result');
  window.scrollTo({ top: 0, behavior: 'instant' });
  $('shortcuts').hidden = true; $('simulation-copy').hidden = false; $('view-report').hidden = true;
  $('simulation-kind').textContent = whatIf ? 'What-if · nothing applied' : source === 'mock' ? 'Saved demo' : 'Live check';
  $('simulation-detail').textContent = ''; $('simulation-confirmed').textContent = '';
  $('skip-animation').hidden = false; $('skip-animation').textContent = 'Skip animation';
  clearLog('steps', model.steps); $('simulation-message').textContent = '';
  hero.dataset.result = 'running';
  scene.play(model, logStep, finished => {
    hero.dataset.result = finished.outcome; $('simulation-copy').dataset.phase = 'done';
    // The result stands out, with one line for the chain when there is one.
    const card = endCard(finished), message = $('simulation-message'); delete message.dataset.status; message.textContent = card.line;
    $('simulation-count').textContent = '';
    $('simulation-detail').textContent = card.chain; $('simulation-confirmed').textContent = whatIf ? '' : confirmedSummary(data, finished.role);
    $('skip-animation').hidden = true; $('view-report').hidden = false;
    document.body.classList.remove('scroll-locked'); document.body.classList.add('has-result');
    renderReport(data, finished, selectRole, simulatedRole => {
      role = simulatedRole; roleButtons.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.role === role)));
      runSimulation(data, true);
    }, { mock: source === 'mock', whatIf });
    $('report').hidden = false; setBusy(false);
    if (!document.querySelector('dialog[open]')) $('view-report').focus({ preventScroll: true });
  }, message => showError(message));
}
$('check-form').addEventListener('submit', async event => {
  event.preventDefault(); if (busy) return;
  if (!sourceChosen) await sourceReady; if (busy) return;
  let repo; try { repo = parseRepo(repoInput.value); } catch (error) { showError(error.message, true); return; }
  clearResult(); const token = requestId; repoInput.value = repo; updateSource(); setBusy(true); scene.prepare();
  $('shortcuts').hidden = true; clearLog('loading'); $('simulation-copy').hidden = false; $('simulation-kind').textContent = source === 'mock' ? 'Saved demo' : 'Live check';
  $('simulation-message').textContent = source === 'mock' ? 'Loading the saved check…' : 'Reading permissions and protections…';
  $('simulation-detail').textContent = ''; $('simulation-confirmed').textContent = '';
  $('skip-animation').hidden = false; $('skip-animation').textContent = 'Cancel';
  const request = new AbortController(); controller = request; let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; request.abort(); }, config.timeoutMs);
  try {
    const data = await fetchCheck(repo, request.signal, progress => { if (token === requestId) $('simulation-message').textContent = progressText(progress); });
    if (token !== requestId) return;
    result = data; controller = null; runSimulation(data, false);
  } catch (error) {
    if (token !== requestId) return;
    result = null;
    const cancelled = error.name === 'AbortError' && !timedOut;
    showError(error.name === 'AbortError' ? timedOut ? 'The check took too long. No access conclusion was drawn. Please try again.' : 'Check cancelled. No result was produced.' : error.message, false, source === 'api' && !cancelled);
  } finally { clearTimeout(timer); if (controller === request) controller = null; }
});
roleButtons.forEach(button => button.addEventListener('click', () => selectRole(button.dataset.role)));
repoInput.addEventListener('input', () => { if (result && !busy) clearResult(); $('form-error').hidden = true; repoInput.removeAttribute('aria-invalid'); });
$('source-toggle').addEventListener('click', () => { if (busy) return; clearResult(); sourceChosen = true; source = source === 'mock' ? 'api' : 'mock'; if (source === 'mock') repoInput.value = examples[0]; updateSource(); });
$('skip-animation').addEventListener('click', () => { if (controller) controller.abort(); else scene.skip(); });
$('new-check').addEventListener('click', () => { window.scrollTo({ top: 0, behavior: 'instant' }); clearResult(); repoInput.focus(); });
$('view-report').addEventListener('click', event => { event.preventDefault(); $('report').scrollIntoView({ behavior: scene.reduce.matches ? 'instant' : 'smooth', block: 'start' }); $('report-title').focus({ preventScroll: true }); });
document.querySelectorAll('[data-open]').forEach(button => button.addEventListener('click', () => {
  if (button.dataset.open === 'about') $('about-dialog').showModal(); else openExamples(button.dataset.open);
}));
document.querySelectorAll('dialog [data-close]').forEach(button => button.addEventListener('click', () => button.closest('dialog').close()));
document.querySelectorAll('dialog').forEach(dialog => dialog.addEventListener('click', event => {
  if (event.target !== dialog) return; const rect = dialog.getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
}));
// 'auto': use the live API only when this page is served by the Ajar server. A sleeping server
// gets up to config.wakeTotalMs to answer; meanwhile the badge says so instead of a mode.
async function detectSource() {
  if (config.mode !== 'auto') return;
  let waking = false;
  const live = await waitForServer({
    url: `${config.apiBase.replace(/\/$/, '')}/api/health`, fetch: (...args) => fetch(...args),
    healthTimeoutMs: config.healthTimeoutMs, wakeTotalMs: config.wakeTotalMs,
    wakeAttemptMs: config.wakeAttemptMs, wakeRetryMs: config.wakeRetryMs,
    stop: () => sourceChosen,
    onWaking: () => { if (sourceChosen) return; waking = true; $('source-label').textContent = 'Waking up the server…'; },
  });
  if (live && !sourceChosen && !busy) source = 'api';
  // No server here: stay on the saved demo, which is labeled as such.
  if (live || waking) updateSource();
}
const sourceReady = detectSource();
updateSource(); scene.selectRole(roles.indexOf(role));
