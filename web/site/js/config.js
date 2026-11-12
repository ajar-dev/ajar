// mode: 'auto' uses the live API when this page is served by the Ajar server (GET /api/health
// answers, waiting up to wakeTotalMs for a sleeping server), and the saved demo otherwise
// (offline, or a plain static server). 'api' and 'mock'
// force one source. The header switch still changes source for the current page session.
export const config = Object.freeze({
  mode: 'auto',
  apiBase: '',
  intent: 'prepare-release',
  timeoutMs: 25000,
  healthTimeoutMs: 3000,
  // A free-plan server may be asleep: after a failed first try, keep trying for up to
  // wakeTotalMs in all (each try up to wakeAttemptMs, wakeRetryMs apart) before the saved demo.
  wakeTotalMs: 25000,
  wakeAttemptMs: 8000,
  wakeRetryMs: 1500,
  defaultRepo: 'ajar-dev/demo-autorelease',
});
