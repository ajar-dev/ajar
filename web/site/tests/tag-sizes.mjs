// Shared by tests/tags.test.mjs (every frame, pure) and tests/layout.test.mjs (Chromium
// checks that the page draws tags no larger, and the world no smaller, than these).
// Tag sizes in px [Claude, GPT, Gemini] and height; inside the vault a phone draws smaller tags.
export const TAGS = {
  wide: { w: [68, 48, 65], h: 20, inside: { w: [68, 48, 65], h: 20 } },
  narrow: { w: [64, 44, 61], h: 18, inside: { w: [47, 28, 44], h: 17 } },
};
// Screen size and the world scale (px per grid unit) on the start screen, during a check
// and on the result, measured in Chromium.
export const SCREENS = [
  [1280, 720, .35, .35, .35], [1366, 768, .374, .374, .374], [1440, 900, .396, .396, .396], [1528, 698, .428, .428, .428],
  [1920, 1080, .609, .609, .609], [360, 740, .095, .29, .137], [390, 844, .315, .315, .307], [430, 932, .348, .348, .348],
];
