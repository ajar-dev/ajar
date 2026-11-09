// All positions share the 2880 x 1800 scene grid. House art, entries and
// characters use the same transform so feet and hands stay at their targets.
export const doorCenters = [1096, 1326, 1556, 1785];
export const windowEntry = { x: 1900, y: 1266 };
export const roofEntry = { x: 1840, y: 1010 };
export const inspectionSites = Object.freeze({
  'left-window': { actor:1,label:'the left window',point:{x:980,y:1266} },
  'side-hatch': { actor:1,label:'the side hatch',point:{x:980,y:1414} },
  'right-window': { actor:1,label:'the right window',point:windowEntry },
  chimney: { actor:2,label:'the chimney',point:{x:1260,y:824} },
  skylight: { actor:2,label:'the skylight',point:{x:1532,y:912} },
  'roof-hatch': { actor:2,label:'the roof hatch',point:roofEntry },
});
export function layoutFor(width) {
  return width <= 600
    ? { house: { scale: .82, x: 379.2, y: 82 }, playground: { x: 1160, y: 1320, half: 188, floor: 1405 } }
    : { house: { scale: 1.25, x: 150, y: -460 }, playground: { x: 660, y: 1210, half: 188, floor: 1295 } };
}
export function housePoint(point, layout) {
  const h = layout.house;
  return { x: point.x * h.scale + h.x, y: point.y * h.scale + h.y };
}
export function houseTransform(layout) {
  const h = layout.house;
  return `translate(${h.x / 28.8}%,${h.y / 18}%) scale(${h.scale})`;
}
