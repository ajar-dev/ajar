// Two daylight palettes to choose from, switched with ?palette=a (default) or ?palette=b.
// a: the daylight colors of the approved art (tools/scene-day/, as is).
// b: the same day in warm late-afternoon light (assets/scene/golden/, made by
//    tools/golden-scene.mjs). css/site.css reads data-palette on <html>.
export const palette = (() => {
  try { return new URLSearchParams(location.search).get('palette') === 'b' ? 'b' : 'a'; } catch { return 'a'; }
})();
export const sceneDir = palette === 'b' ? 'assets/scene/golden/' : 'assets/scene/';
export function applyPalette(root) {
  if (root?.dataset) root.dataset.palette = palette;
}
