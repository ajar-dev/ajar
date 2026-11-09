// Change mode to "api" when the separately supplied server is available.
export const config = Object.freeze({
  mode: 'mock',
  apiBase: '',
  intent: 'prepare-release',
  timeoutMs: 25000,
  defaultRepo: 'ajar-dev/demo-autorelease',
});
