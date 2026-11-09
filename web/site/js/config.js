// mode: 'auto' uses the live API when this page is served by the Ajar server (GET /api/health
// answers), and the saved demo otherwise (offline, or a plain static server). 'api' and 'mock'
// force one source. The header switch still changes source for the current page session.
export const config = Object.freeze({
  mode: 'auto',
  apiBase: '',
  intent: 'prepare-release',
  timeoutMs: 25000,
  healthTimeoutMs: 3000,
  defaultRepo: 'ajar-dev/demo-autorelease',
});
