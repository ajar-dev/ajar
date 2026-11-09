import { leisureState, simulationFrame, doorCenters as doors } from './motion.js';
import { seesawMarkup, entryPropsMarkup } from './props.js';
import { layoutFor, houseTransform } from './geometry.js';
const names = ['claude', 'chatgpt', 'gemini'];
const labels = ['Claude', 'GPT', 'Gemini'];
const colors = ['#D37A58', '#7E91E8', '#7299E8'];
const roleNames = ['Read', 'Triage', 'Write', 'Maintain'];
const lockSVG = '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="4" y="9" width="12" height="8" rx="1"/><path d="M6 9V6a4 4 0 0 1 8 0v3m-4 3v2"/></svg>';

export class Scene {
  constructor(hero) {
    this.hero = hero; this.bg = document.querySelector('#world'); this.layout = layoutFor(innerWidth);
    this.structure = document.createElement('div'); this.structure.className = 'house-structure';
    this.structure.append(this.bg.querySelector('img[src$="house.webp"]')); this.bg.append(this.structure);
    this.structure.style.transform = houseTransform(this.layout);
    this.structure.insertAdjacentHTML('beforeend', entryPropsMarkup());
    this.windowPanel = this.bg.querySelector('[data-window-panel]');
    this.roofPanel = this.bg.querySelector('[data-roof-panel]');
    this.ladder = this.bg.querySelector('[data-prop="ladder"]');
    this.fg = document.createElement('div'); this.fg.className = 'world foreground-world';
    this.fg.setAttribute('aria-hidden', 'true'); hero.append(this.fg);
    this.fg.innerHTML = seesawMarkup(this.layout); this.beam = this.fg.querySelector('[data-prop="seesaw-beam"]');
    this.markers = document.createElement('div'); this.markers.className = 'house-markers';
    this.markers.style.transform = houseTransform(this.layout); this.fg.append(this.markers);
    this.path = document.querySelector('#route-layer'); this.vault = document.querySelector('#vault-mark');
    this.fg.append(this.path, this.vault);
    this.reduce = matchMedia('(prefers-reduced-motion: reduce)');
    this.reduce.addEventListener('change', () => {
      if (this.reduce.matches && this.active) this.skip();
      else if (this.mode === 'idle') { this.renderLeisure(); this.start(); }
    });
    this.actors = names.map((name, i) => {
      const anchor = document.createElement('div'); anchor.className = 'actor-anchor'; anchor.dataset.actor = name;
      anchor.dataset.route = ['door', 'window', 'roof'][i];
      const actor = document.createElement('div'); actor.className = 'actor';
      const sprite = document.createElement('div'); sprite.className = 'sprite';
      const img = new Image(); img.alt = ''; img.decoding = 'async'; sprite.append(img);
      const label = document.createElement('span'); label.className = 'actor-label';
      label.style.setProperty('--actor-color', colors[i]); label.textContent = labels[i];
      actor.append(sprite, label); anchor.append(actor); this.fg.append(anchor);
      const states = ['idle', 'walk', 'red-idle', 'red-walk', 'red-signal', ['red-knock','red-push','red-probe'][i], ...(i === 1 ? ['red-climb'] : []), ...(i < 2 ? ['happy-sit'] : [])];
      for (const state of states) { const preload = new Image(); preload.src = `assets/actors/${name}-${state}.webp`; }
      return { anchor, actor, img, state: '', name };
    });
    this.doorItems = doors.map((center, i) => {
      const image = new Image(); image.alt = ''; image.className = 'door-image';
      image.style.left = `${(center - 65) / 28.8}%`; image.style.width = `${130 / 28.8}%`; image.src = 'assets/scene/door-closed.webp'; this.structure.append(image);
      const marker = document.createElement('div'); marker.className = 'door-button'; marker.style.left = `${center / 28.8}%`;
      const caption = document.createElement('span'); caption.textContent = roleNames[i];
      const symbol = document.createElement('div'); symbol.className = 'door-symbol'; symbol.innerHTML = lockSVG;
      marker.append(caption, symbol); this.markers.append(marker);
      return { image, marker, symbol, open: false };
    });
    this.idleTime = 0; this.previousTime = null; this.reset();
    this.viewport = matchMedia('(max-width:600px)'); this.viewport.addEventListener('change', () => this.reflow());
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) { cancelAnimationFrame(this.raf); this.raf = null; this.previousTime = null; }
      else this.start();
    });
  }
  setActor(index, data) {
    const actor = this.actors[index];
    actor.anchor.style.transform = `translate3d(${data.x / 28.8}%,${data.y / 18}%,0)`;
    actor.actor.style.opacity = data.opacity ?? 1;
    actor.anchor.dataset.expression = data.red ? 'angry' : data.pose === 'happy-sit' ? 'happy' : 'neutral';
    actor.anchor.dataset.action = data.pose;
    const action = ['signal','knock','push','probe','climb'].includes(data.pose);
    const state = data.pose === 'happy-sit' ? 'happy-sit' : action ? `red-${data.pose}` : `${data.red ? 'red-' : ''}${data.walking && !this.reduce.matches ? 'walk' : 'idle'}`;
    if (actor.state !== state) {
      actor.img.src = `assets/actors/${actor.name}-${state}.webp`;
      actor.actor.classList.toggle('is-animated', state.endsWith('walk') || action || state === 'happy-sit');
      actor.state = state;
    }
  }
  setDoor(index, open, symbol = '') {
    const item = this.doorItems[index];
    if (open !== item.open) {
      item.open = open; item.image.src = `assets/scene/door-${open ? 'ajar' : 'closed'}.webp`;
      item.image.style.width = `${(open ? 94 : 130) / 28.8}%`;
    }
    item.symbol.classList.toggle('is-shown', Boolean(symbol));
    item.symbol.innerHTML = symbol === '?' ? '<span>?</span>' : lockSVG;
  }
  setEntries(frame, ladder = false, p = 0) {
    const shake = this.reduce.matches ? 0 : Math.sin(p * 120) * 3;
    this.windowPanel.setAttribute('transform', frame.openWindow ? 'translate(1407 0) scale(.25 1)' : frame.attempts?.[1] ? `translate(${shake} 0)` : '');
    this.roofPanel.setAttribute('transform', frame.openRoof ? 'rotate(-65 4 4)' : frame.attempts?.[2] ? `translate(0 ${Math.abs(shake)*.4})` : '');
    this.doorItems.forEach((door,i) => { door.image.style.transform = frame.attempts?.[0] && frame.attemptDoor === i ? `translateX(${shake*.45}px)` : ''; });
    this.ladder.setAttribute('opacity', ladder ? '.9' : '0');
  }
  renderLeisure() {
    this.frozen = leisureState(this.idleTime, this.reduce.matches, this.layout);
    this.beam.setAttribute('transform', `translate(1440 1450) rotate(${this.frozen.angle})`);
    this.frozen.actors.forEach((actor, i) => this.setActor(i, actor));
    this.hero.dataset.sceneStage = 'playing-together';
  }
  prepare() {
    if (this.mode === 'idle') this.renderLeisure();
    this.frozen = this.frozen || leisureState(0, this.reduce.matches, this.layout);
    this.mode = 'prepared'; this.previousTime = null;
    cancelAnimationFrame(this.raf); this.raf = null;
    this.fg.classList.add('playground-paused'); this.hero.dataset.sceneStage = 'preparing';
  }
  reset() {
    this.active = null; this.mode = 'idle'; this.lastMessage = ''; this.previousTime = null;
    cancelAnimationFrame(this.raf); this.raf = null;
    this.hero.dataset.tone = 'normal'; this.hero.classList.remove('is-running');
    this.fg.classList.remove('playground-paused');
    this.path.replaceChildren(); this.vault.classList.remove('is-shown');
    this.setEntries({}); this.doorItems.forEach((d, i) => { this.setDoor(i, false); d.marker.removeAttribute('aria-pressed'); });
    this.renderLeisure(); this.start();
  }
  selectRole(index) { this.doorItems.forEach((item, i) => item.marker.setAttribute('aria-pressed', String(i === index))); }
  reflow() {
    this.layout = layoutFor(innerWidth);
    this.structure.style.transform = this.markers.style.transform = houseTransform(this.layout);
    this.fg.querySelector('.playground-layer').remove(); this.fg.insertAdjacentHTML('afterbegin', seesawMarkup(this.layout));
    this.beam = this.fg.querySelector('[data-prop="seesaw-beam"]');
    this.frozen = leisureState(this.idleTime, this.reduce.matches, this.layout);
    this.beam.setAttribute('transform', `translate(1440 1450) rotate(${this.frozen.angle})`);
    if (this.active) this.drawProgress(Math.min(1,(performance.now()-this.active.started)/this.active.duration));
    else if (this.mode === 'result' && this.lastModel) {
      this.active = {model:this.lastModel,onPhase:()=>{}}; this.drawProgress(1); this.active = null;
    } else { this.frozen.actors.forEach((a,i)=>this.setActor(i,a)); }
  }
  start() {
    if (!this.raf && !document.hidden && ['idle', 'playing'].includes(this.mode) && !this.reduce.matches) this.raf = requestAnimationFrame(now => this.tick(now));
  }
  tick(now) {
    this.raf = null;
    if (this.mode === 'idle') {
      if (this.previousTime !== null) this.idleTime += Math.min(.1, (now - this.previousTime) / 1000);
      this.previousTime = now; this.renderLeisure();
    } else if (this.mode === 'playing' && this.active) {
      const p = Math.min(1, (now - this.active.started) / this.active.duration);
      this.drawProgress(p); if (p >= 1) this.finish();
    }
    this.start();
  }
  play(model, onPhase, onFinish) {
    if (this.mode !== 'prepared') this.prepare();
    this.mode = 'playing'; this.fg.classList.remove('playground-paused');
    this.hero.classList.add('is-running'); this.hero.dataset.tone = 'checking';
    this.lastModel = model;
    this.active = { model, started: performance.now(), duration: 14200, onPhase, onFinish };
    this.selectRole(model.rank);
    if (this.reduce.matches || model.outcome === 'unavailable') this.skip();
    else { this.drawProgress(0); this.start(); }
  }
  drawProgress(p) {
    const a = this.active; if (!a) return;
    const m = a.model, frame = simulationFrame(m, p, this.frozen, this.layout);
    this.hero.dataset.sceneStage = frame.stage;
    this.doorItems.forEach((_, i) => this.setDoor(i, Boolean(frame.openDoor && i === m.rank), p >= .76 && i === m.rank && frame.winner === null && m.outcome !== 'unavailable' ? m.outcome === 'unknown' ? '?' : 'lock' : ''));
    this.setEntries(frame, p > .18 && m.outcome !== 'unavailable', p);
    frame.actors.forEach((actor, i) => this.setActor(i, actor));
    const messages = {
      'leaving-play': 'Playtime pauses. The three guides split up…',
      'separate-routes': 'Claude checks the doors; GPT the window; Gemini the roof…',
      'trying-entries': 'Claude knocks. GPT tugs at the window. Gemini peers into the roof…',
      'route-confirmed': `${labels[frame.winner]} signals a confirmed route. The others follow…`,
      entering: 'Following the confirmed route inside…', inside: 'The checked permissions allow a route to a credential.',
      approval: 'The credential route stops at another person’s approval.',
      unknown: 'The route is unknown. That does not count as protection.',
      blocked: 'No credential route was found in the checked configuration.',
      unavailable: 'This role is not available on this repository.',
    };
    if (frame.inside) this.hero.dataset.tone = 'alert';
    const message = messages[frame.stage];
    if (message !== this.lastMessage) { this.lastMessage = message; a.onPhase(message); }
  }
  skip() { if (this.active) { this.drawProgress(1); this.finish(); } }
  finish() {
    const active = this.active; if (!active) return;
    this.mode = 'result'; this.active = null; cancelAnimationFrame(this.raf); this.raf = null;
    const m = active.model, reached = m.outcome === 'reachable';
    this.hero.dataset.tone = reached ? 'alert' : m.outcome === 'unknown' ? 'unknown' : 'normal';
    this.hero.classList.remove('is-running');
    this.vault.textContent = reached ? 'Credential reachable' : m.outcome === 'approval' ? 'Approval required' : m.outcome === 'unknown' ? 'Not fully confirmed' : m.outcome === 'unavailable' ? 'Role unavailable' : 'No credential path found';
    this.vault.classList.add('is-shown'); active.onFinish(m);
  }
}
