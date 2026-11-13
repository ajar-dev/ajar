import { leisureState,simulationFrame,resultFrame,doorCenters,choreography } from './motion.js';
import { buildTimeline,progressAt } from './timeline.js';
import { seesawMarkup,entryPropsMarkup,groundMarkup } from './props.js';
import { layoutFor,houseTransform,sceneBounds } from './geometry.js';
import { placeWorld,freeRegion } from './stage-fit.js';
import { SpritePlayer,loadBank } from './sprite-player.js';
import { AnimationClock } from './animation-clock.js';
import { placeTags } from './tags.js';
const names=['claude','chatgpt','gemini'],labels=['Claude','GPT','Gemini'];
const colors=['#E8916A','#93A3F0','#86ACF2'],roles=['Read','Triage','Write','Maintain'];
// How a place is marked once a visit reports on it: a reached place gets a soft golden
// glow, an unconfirmed one shows an amber "?", a closed one dims a little.
const litRank={no:0,unknown:1,gated:2,yes:3};
const lockSVG='<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="4" y="9" width="12" height="8" rx="1"/><path d="M6 9V6a4 4 0 0 1 8 0v3m-4 3v2"/></svg>';
const style=(el,key,value)=>{if(el.style[key]!==value)el.style[key]=value;};
const attr=(el,key,value)=>{if(el.getAttribute(key)!==value)el.setAttribute(key,value);};
const data=(el,key,value)=>{if(el.dataset[key]!==value)el.dataset[key]=value;};
export class Scene {
  constructor(hero) {
    this.hero=hero;this.bg=document.querySelector('#world');this.layout=layoutFor(innerWidth);
    this.clock=new AnimationClock();this.lastPaint=0;this.idleMs=0;this.resultMs=0;this.generation=0;
    this.ready=false;this.inView=true;this.scale=1;
    this.structure=document.createElement('div');this.structure.className='house-structure';
    this.bg.querySelector('img[src$="park.webp"]').insertAdjacentHTML('afterend',groundMarkup(this.layout));
    this.structure.append(this.bg.querySelector('img[src$="house.webp"]'));this.bg.append(this.structure);
    this.structure.style.transform=houseTransform(this.layout);this.structure.insertAdjacentHTML('beforeend',entryPropsMarkup());
    this.entries=[...this.structure.querySelectorAll('[data-entry-id]')].map(group=>({id:group.dataset.entryId,kind:group.dataset.entryKind,group,panel:group.querySelector('[data-entry-panel]')}));
    this.ladders=Object.fromEntries([['left','left-ladder'],['right','right-ladder'],['leftRoof','left-roof-ladder'],['rightRoof','right-roof-ladder']].map(([k,id])=>[k,this.structure.querySelector(`[data-prop="${id}"]`)]));
    // The vault glows when the check reaches it.
    this.vault=document.createElement('div');this.vault.className='vault-light';this.structure.append(this.vault);this.lit=new Map();
    this.fg=document.createElement('div');this.fg.className='world foreground-world';this.fg.setAttribute('aria-hidden','true');hero.append(this.fg);
    this.fg.innerHTML=seesawMarkup(this.layout);this.beam=this.fg.querySelector('[data-prop="seesaw-beam"]');
    this.markers=document.createElement('div');this.markers.className='house-markers';this.markers.style.transform=houseTransform(this.layout);this.fg.append(this.markers);
    this.reduce=matchMedia('(prefers-reduced-motion:reduce)');
    this.actors=names.map((name,i)=>{
      const anchor=document.createElement('div');anchor.className='actor-anchor';anchor.dataset.actor=name;anchor.dataset.route=['door','window','roof'][i];
      const body=document.createElement('div');body.className='actor';
      const sprite=document.createElement('div');sprite.className='sprite';
      const image=new Image();image.alt='';image.decoding='async';sprite.append(image);
      const label=document.createElement('span');label.className='actor-label';label.style.setProperty('--actor-color',colors[i]);label.textContent=labels[i];
      body.append(sprite,label);anchor.append(body);this.fg.append(anchor);
      return{anchor,body,sprite,image,label,player:new SpritePlayer(image,name),size:new Map()};
    });
    this.doorItems=doorCenters.map((center,i)=>{
      // A soft golden glow around each door, shown when a visit reaches it.
      const light=document.createElement('div');light.className='door-light';light.style.left=`${(center-70)/28.8}%`;light.style.width=`${140/28.8}%`;this.structure.append(light);
      const image=new Image();image.alt='';image.className='door-image';image.style.left=`${(center-65)/28.8}%`;image.style.width=`${130/28.8}%`;image.src=`assets/scene/door-closed.webp`;this.structure.append(image);
      const marker=document.createElement('div');marker.className='door-button';marker.style.left=`${center/28.8}%`;
      const caption=document.createElement('span');caption.textContent=roles[i];
      const symbol=document.createElement('div');symbol.className='door-symbol';symbol.innerHTML=lockSVG+'<span hidden>?</span>';
      marker.append(caption,symbol);this.markers.append(marker);
      return{image,light,marker,symbol,lock:symbol.querySelector('svg'),question:symbol.querySelector('span'),open:false,sign:'',center};
    });
    this.reset();
    this.normal=loadBank('normal').then(()=>{
      this.ready=true;this.fg.classList.add('scene-ready');this.paintCurrent();this.start();
      // Load the alert sprites in the background too: a check sent with Enter or a tap
      // would otherwise wait for them before the first line.
      setTimeout(()=>this.warmRed(),1200);
    }).catch(error=>{this.ready=false;throw error;});this.normal.catch(()=>{});
    this.reduce.addEventListener('change',()=>{
      if(this.reduce.matches&&this.active)this.skip();
      else{this.paintCurrent();this.start();}
    });
    this.viewport=matchMedia('(max-width:600px)');this.viewport.addEventListener('change',()=>this.reflow());
    this.resize=new ResizeObserver(()=>{this.scale=this.fg.clientWidth/2880;this.actors.forEach(a=>a.size.clear());this.captions=null;this.paintCurrent();});this.resize.observe(this.fg);
    this.frame=hero.querySelector('.scene-frame');this.wide=matchMedia('(min-width:761px)');
    this.fitParts=[hero,hero.querySelector('.hero-panel'),hero.querySelector('.site-header'),hero.querySelector('.hero-footer')];
    this.fitObserver=new ResizeObserver(()=>this.fit());this.fitParts.forEach(el=>this.fitObserver.observe(el));this.fitParts[1]?.addEventListener('transitionend',()=>this.fit());
    this.wide.addEventListener('change',()=>this.fit());addEventListener('resize',()=>this.fit());document.fonts?.ready.then(()=>{this.actors.forEach(a=>a.size.clear());this.captions=null;this.fit();this.paintCurrent();});this.fit();
    this.intersection=new IntersectionObserver(([entry])=>{this.inView=entry.isIntersecting;if(this.inView)this.start();else this.stop();});this.intersection.observe(hero);
    document.addEventListener('visibilitychange',()=>{if(document.hidden)this.stop();else this.start();});
    const check=document.querySelector('#check-button');
    for(const event of ['pointerenter','focus'])check.addEventListener(event,()=>this.warmRed(),{once:true});
  }
  // Keep the protected part of the scene inside the area the card and footer leave free.
  fit() {
    const [hero,panel,header,footer]=this.fitParts;if(!panel||!header||!footer)return;
    const region=freeRegion(hero,panel,header,footer,this.wide.matches);
    const w=placeWorld(sceneBounds(layoutFor(innerWidth)),region,{w:hero.clientWidth,h:hero.clientHeight});
    for(const world of [this.bg,this.fg]){
      style(world,'left',`${w.left.toFixed(2)}px`);style(world,'top',`${w.top.toFixed(2)}px`);style(world,'width',`${w.width.toFixed(2)}px`);
      style(world,'bottom','auto');style(world,'transform','none');
    }
    // The tiled backdrop continues the same sky and park beyond the world's edges.
    for(const [key,value] of [['--world-x',w.left],['--world-y',w.top],['--world-w',w.width],['--world-h',w.height]])this.frame.style.setProperty(key,`${value.toFixed(2)}px`);
    this.hero.dataset.fit='true';
  }
  warmRed(){
    if(!this.red)this.red=loadBank('red').catch(error=>{this.red=null;throw error;});
    if(!this.openDoorImage){this.openDoorImage=new Image();this.openDoorImage.src=`assets/scene/door-ajar.webp`;}
    this.red.catch(()=>{});return this.red;
  }
  setActor(i,a) {
    const item=this.actors[i],pixel=1/((this.scale||1)*(devicePixelRatio||1));
    const x=Math.round(a.x/pixel)*pixel,y=Math.round(a.y/pixel)*pixel;
    // Small anchors rather than three full-screen compositing surfaces.
    style(item.anchor,'transform',`translate3d(${(x/160*100).toFixed(4)}%,${(y/144*100).toFixed(4)}%,0)`);
    style(item.body,'opacity',String(a.opacity??1));
    style(item.sprite,'transform',`scale(${a.scale??1})`);
    data(item.anchor,'expression',a.red?'angry':['sit','laugh','wave'].includes(a.pose)?'happy':'neutral');data(item.anchor,'action',a.pose);
    data(item.anchor,'inside',String(Boolean(a.inside)));
    data(item.anchor,'target',a.target||'');
    item.player.draw(a.red?'red':'normal',a.pose,this.clock.elapsed,this.reduce.matches);
  }
  // Name tags never overlap (js/tags.js): measured once per state, placed every paint.
  setTags(actors) {
    const scale=this.scale||1,items=actors.map((a,i)=>{
      const item=this.actors[i],key=String(Boolean(a.inside));
      if(!item.size.has(key))item.size.set(key,{w:item.label.offsetWidth,h:item.label.offsetHeight});
      const {w,h}=item.size.get(key);
      return{x:a.x*scale,y:a.y*scale,w,h,opacity:a.opacity??1,moving:Boolean(a.moving),head:126*scale*(a.scale??1)};
    });
    // Door captions, in the same px as the characters (measured once per layout).
    if(!this.captions){const f=this.fg.getBoundingClientRect();this.captions=this.doorItems.map(d=>{const r=d.marker.firstChild.getBoundingClientRect();return{x0:r.left-f.left,x1:r.right-f.left,y0:r.top-f.top,y1:r.bottom-f.top};});}
    placeTags(items,this.captions).forEach((tag,i)=>{
      const label=this.actors[i].label;
      style(label,'opacity',tag.alpha.toFixed(3));
      style(label,'transform',tag.up?`translate(-50%,${(tag.top-3).toFixed(1)}px)`:'translateX(-50%)');
      data(this.actors[i].anchor,'tag',tag.up?'up':'');
    });
  }
  setDoor(i,open,sign='') {
    const d=this.doorItems[i];
    if(open!==d.open){d.open=open;d.image.src=`assets/scene/door-${open?'ajar':'closed'}.webp`;d.image.style.width=`${(open?94:130)/28.8}%`;d.image.style.left=`${(d.center-65)/28.8}%`;data(d.light,'open',String(open));}
    if(sign!==d.sign){
      d.sign=sign;d.symbol.classList.toggle('is-shown',Boolean(sign));style(d.lock,'display',sign==='?'?'none':'');d.question.hidden=sign!=='?';
    }
  }
  setEntries(f) {
    const shake=this.reduce.matches?0:Math.sin(this.clock.elapsed/1200*Math.PI*2)*2,touch=f.touch||[];
    for(const entry of this.entries){
      const open=f.openSites?.includes(entry.id)||false,trying=touch.includes(entry.id);
      const transform=open?(entry.kind==='window'?'translate(9 0) scale(.25 1)':'rotate(-65 4 4)'):trying?(entry.kind==='window'||entry.kind==='hatch'?`translate(${shake.toFixed(2)} 0)`:`translate(0 ${(Math.abs(shake)*.3).toFixed(2)})`):'';
      attr(entry.panel,'transform',transform);data(entry.group,'active',String(trying));data(entry.group,'open',String(open));
    }
    for(const [i,d] of this.doorItems.entries())style(d.image,'transform',touch.includes(`door-${i}`)?`translateX(${(shake*.4).toFixed(2)}px)`:'');
    const ladders=f.ladders||{};for(const [k,el] of Object.entries(this.ladders))attr(el,'opacity',ladders[k]?'.95':'0');
  }
  // Light up the place a narration line reports on (key: 'door-N' or a site id).
  light(step) {
    if(step.site==='vault'){data(this.vault,'lit',step.status);return;}
    if(!step.key)return;
    const before=this.lit.get(step.key);
    if(before!==undefined&&litRank[before]>=litRank[step.status])return;
    this.lit.set(step.key,step.status);
    const target=step.key.startsWith('door-')?this.doorItems[Number(step.key.slice(5))].light:this.entries.find(e=>e.id===step.key)?.group;
    if(target)data(target,'lit',step.status);
  }
  clearLights() {
    this.lit.clear();delete this.vault.dataset.lit;
    for(const d of this.doorItems){delete d.light.dataset.lit;}for(const e of this.entries)delete e.group.dataset.lit;
  }
  renderLeisure() {
    this.frozen=leisureState(this.idleMs/1000,this.reduce.matches,this.layout);
    attr(this.beam,'transform',`translate(1440 1450) rotate(${this.frozen.angle.toFixed(3)})`);
    this.frozen.actors.forEach((a,i)=>this.setActor(i,a));this.setTags(this.frozen.actors);data(this.hero,'sceneStage','playing-together');
  }
  prepare(){if(this.mode==='idle')this.renderLeisure();this.mode='prepared';this.stop();data(this.hero,'sceneStage','preparing');}
  reset() {
    this.generation++;this.active=null;this.mode='idle';this.resultMs=0;this.skipPending=false;this.lastMessage='';this.stop();
    data(this.hero,'tone','normal');this.hero.classList.remove('is-running');
    this.setEntries({});this.clearLights();this.doorItems.forEach((d,i)=>{this.setDoor(i,false);d.marker.removeAttribute('aria-pressed');});this.renderLeisure();this.start();
  }
  selectRole(index){this.doorItems.forEach((d,i)=>attr(d.marker,'aria-pressed',String(i===index)));}
  reflow() {
    this.layout=layoutFor(innerWidth);this.captions=null;this.structure.style.transform=this.markers.style.transform=houseTransform(this.layout);
    this.bg.querySelector('.ground-layer').outerHTML=groundMarkup(this.layout);
    this.fg.querySelector('.playground-layer').remove();this.fg.insertAdjacentHTML('afterbegin',seesawMarkup(this.layout));this.beam=this.fg.querySelector('[data-prop="seesaw-beam"]');
    this.frozen=leisureState(this.idleMs/1000,this.reduce.matches,this.layout);attr(this.beam,'transform',`translate(1440 1450) rotate(${this.frozen.angle.toFixed(3)})`);this.paintCurrent();
  }
  paintCurrent() {
    if(this.active)this.drawProgress(progressAt(this.active.timeline,this.active.elapsed),this.active.elapsed);
    else if(this.mode==='result'&&this.lastModel)this.drawResult();
    else if(this.mode==='idle')this.renderLeisure();
    else if(this.frozen){this.frozen.actors.forEach((a,i)=>this.setActor(i,a));this.setTags(this.frozen.actors);}
  }
  start(){if(!this.raf&&this.ready&&!document.hidden&&this.inView&&this.mode!=='prepared'&&!this.reduce.matches){this.clock.pause();this.lastPaint=this.clock.elapsed;this.raf=requestAnimationFrame(now=>this.tick(now));}}
  stop(){cancelAnimationFrame(this.raf);this.raf=null;this.clock.pause();this.lastPaint=this.clock.elapsed;}
  tick(now) {
    this.raf=null;
    if(!this.ready||document.hidden||!this.inView||this.reduce.matches||this.mode==='prepared')return;
    if(this.clock.step(now,this.mode==='result'?12:30)) {
      const delta=this.clock.elapsed-this.lastPaint;this.lastPaint=this.clock.elapsed;
      if(this.mode==='idle'){this.idleMs+=delta;this.renderLeisure();}
      else if(this.active){
        const a=this.active;a.elapsed+=delta;
        if(a.elapsed>=a.timeline.total){this.drawProgress(1,Infinity);this.finish();}
        else this.drawProgress(progressAt(a.timeline,a.elapsed),a.elapsed);
      }else if(this.mode==='result'){this.resultMs+=delta;this.drawResult();}
    }
    if(!this.raf&&this.mode!=='prepared')this.raf=requestAnimationFrame(next=>this.tick(next));
  }
  play(model,onPhase,onFinish,onError=()=>{}) {
    if(this.mode!=='prepared')this.prepare();const generation=++this.generation;this.lastModel=model;this.resultMs=0;this.skipPending=false;this.selectRole(model.rank);
    // Lines are released by the simulation clock only (the opening one too), so waiting
    // for sprites never holds a line on screen longer than the others.
    this.step=-1;this.clearLights();
    Promise.all([this.normal,this.warmRed()]).then(()=>{
      if(generation!==this.generation)return;
      this.mode='playing';this.hero.classList.add('is-running');data(this.hero,'tone','checking');
      this.active={model,elapsed:0,onPhase,onFinish,timeline:buildTimeline(model.steps?.length?model.steps:[{p:0,ms:0}],choreography(model).total)};this.lastMessage='';this.drawProgress(0,0);
      if(this.reduce.matches||model.outcome==='unavailable'||this.skipPending){this.skipPending=false;this.skip();}else this.start();
    }).catch(()=>{if(generation===this.generation)onError('The animation assets could not load. Reload the page and try again.');});
  }
  applyFrame(f) {
    data(this.hero,'sceneStage',f.stage);const actors=f.actors.map((a,i)=>({...a,inside:f.inside,target:f.locations?.[i]}));actors.forEach((a,i)=>this.setActor(i,a));this.setTags(actors);
    this.doorItems.forEach((_,i)=>this.setDoor(i,Boolean(f.openDoor&&i===this.lastModel.rank),['blocked','approval','unknown'].includes(f.stage)&&i===this.lastModel.rank?f.stage==='unknown'?'?':'lock':''));this.setEntries(f);
  }
  // p: choreography progress; ms: elapsed simulation time (narration lines are released by time).
  drawProgress(p,ms=Infinity) {
    if(!this.active)return;const f=simulationFrame(this.active.model,p,this.frozen,this.layout);this.applyFrame(f);
    if(f.inside)data(this.hero,'tone','alert');
    // One narration line per checked spot, released when a character reaches it.
    const steps=this.active.model.steps||[];const times=this.active.timeline.times;
    while(this.step+1<steps.length&&times[this.step+1]<=ms){const step=steps[++this.step];this.light(step);this.active.onPhase(step);}
  }
  drawResult(){this.applyFrame(resultFrame(this.lastModel,this.resultMs/1000,this.layout,this.frozen));}
  skip(){if(this.active){this.drawProgress(1,Infinity);this.finish();}else if(this.mode==='prepared'){this.skipPending=true;}}
  finish() {
    const a=this.active;if(!a)return;this.active=null;this.mode='result';this.resultMs=0;
    const m=a.model;data(this.hero,'tone',m.outcome==='reachable'?'alert':m.outcome==='unknown'?'unknown':'normal');this.hero.classList.remove('is-running');
    this.drawResult();a.onFinish(m);this.start();
  }
}
