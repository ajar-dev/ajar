// Waits for GET /api/health, giving a sleeping server time to wake up.
// The first try is short (healthTimeoutMs). If it fails, onWaking() runs once and the page keeps
// trying until wakeTotalMs have passed since the start; then it gives up (false).
// A 404 is a final answer (a plain static host with no Ajar server), not a server waking up.
// stop() lets the caller end the wait early (the visitor chose a source by hand).
export async function waitForServer({ url, fetch, healthTimeoutMs, wakeTotalMs, wakeRetryMs, wakeAttemptMs,
  now = () => Date.now(), sleep = ms => new Promise(resolve => setTimeout(resolve, ms)),
  timeout = ms => AbortSignal.timeout(ms), onWaking = () => {}, stop = () => false }) {
  const start = now();
  let waking = false;
  for (let attempt = 0; ; attempt++) {
    const left = wakeTotalMs - (now() - start);
    const limit = attempt === 0 ? healthTimeoutMs : Math.min(wakeAttemptMs, left);
    if (stop() || limit <= 0) return false;
    let final = false;
    try {
      const response = await fetch(url, { headers: { Accept: 'application/json' }, signal: timeout(limit) });
      if (response.ok && (await response.json())?.status === 'ok') return true;
      final = response.status === 404;
    } catch { /* Timeout or no connection: the server may still be starting. */ }
    if (final || stop()) return false;
    if (!waking) { waking = true; onWaking(); }
    const pause = Math.min(wakeRetryMs, wakeTotalMs - (now() - start));
    if (pause <= 0) return false;
    await sleep(pause);
  }
}
