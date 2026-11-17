// A check that runs on the server. GET /api/check answers at once with 202 and a job id; this asks
// GET /api/job/<id> every pollMs until the server gives the final answer (the same Response a
// check would have given: the report, or an error with its kind). Nothing here reads the report.
// - A 202 with `pending` means "not yet"; `state` is "queued" (waiting its turn) or "running".
// - A request that fails is tried again; maxFailures in a row end the wait with kind 'network'.
// - A job the server no longer has (restart, expired) comes back as a 410 error with kind
//   'job_lost': it is returned like any final answer, and the page says it clearly.
// - signal ends the wait at any moment (Cancel, or the page's own time limit) with an AbortError.
const abortError = () => new DOMException('The check was cancelled.', 'AbortError');

export function pause(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal.aborted) { reject(abortError()); return; }
    const stop = () => { clearTimeout(timer); reject(abortError()); };
    const timer = setTimeout(() => { signal.removeEventListener('abort', stop); resolve(); }, ms);
    signal.addEventListener('abort', stop, { once: true });
  });
}

async function pending(response) {
  if (response.status !== 202) return null;
  let body; try { body = await response.json(); } catch { return null; }
  return body?.pending === true && typeof body.job === 'string' ? body : null;
}

export class JobError extends Error {
  constructor(kind) { super(kind); this.kind = kind; }
}

export async function followJob(first, { base = '', fetch, signal, pollMs, maxFailures = 3, onProgress = () => {}, now = () => Date.now() }) {
  const start = now();
  let job = await pending(first), failures = 0;
  if (!job) return first;
  for (;;) {
    onProgress({ elapsedMs: now() - start, state: job.state });
    await pause(pollMs, signal);
    let response;
    try { response = await fetch(`${base}/api/job/${encodeURIComponent(job.job)}`, { signal, headers: { Accept: 'application/json' } }); }
    catch (error) {
      if (error.name === 'AbortError') throw error;
      if (++failures >= maxFailures) throw new JobError('network');
      continue;
    }
    failures = 0;
    const next = await pending(response);
    if (!next) return response;
    job = next;
  }
}
