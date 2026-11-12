// Choreography of the access simulation.
// The plan (choreography) is built once per model and is the same on every screen:
// a list of visits, one per checked capability, each at its own moment (TIMING.gap
// apart). Visits run through the house from left to right and rotate between the
// three characters, so each of them checks doors, windows and the roof. Who takes
// which visit depends on the role and on the check result (a seed made from them),
// never on chance: the same data always gives the same scene.
// Frames are sampled from the plan at a time; positions come from the layout.
import { layoutFor,housePoint,doorCenters,windowEntry,roofEntry,inspectionSites } from './geometry.js';
import { doorChecks,doorEntryCheck,siteChecks,wayIn } from './checks.js';
export { doorCenters } from './geometry.js';
export const clamp=x=>Math.max(0,Math.min(1,x));
// Every move speeds up gently, keeps an even pace and brakes before it stops
// (a trapezoid speed profile: the top speed is only 1.43 times the average).
const ACCEL=.3,VMAX=1/(1-ACCEL);
const ease=x=>{x=clamp(x);return x<ACCEL?.5*VMAX*x*x/ACCEL:x<=1-ACCEL?.5*VMAX*ACCEL+VMAX*(x-ACCEL):1-.5*VMAX*(1-x)*(1-x)/ACCEL;};
const lerp=(a,b,t)=>({x:a.x+(b.x-a.x)*t,y:a.y+(b.y-a.y)*t});
const actor=(pos,pose,extra={})=>({x:pos.x,y:pos.y,pose,red:true,opacity:1,scale:1,...extra});
export function leisureState(seconds,reduced=false,layout=layoutFor(1280)) {
  const t=reduced?0:seconds, play=layout.playground, cycle=t%24;
  const angle=reduced?0:Math.sin(t*Math.PI*2/5.6)*7;
  const rad=angle*Math.PI/180,dx=play.half*Math.cos(rad),dy=play.half*Math.sin(rad);
  let poses=['sit','sit','idle'];
  if(!reduced) {
    if(cycle>=4&&cycle<6)poses=['wave','look','greet'];
    else if(cycle>=8&&cycle<11)poses=['laugh','laugh','happy'];
    else if(cycle>=13&&cycle<15)poses=['look','wave','look'];
    else if(cycle>=18&&cycle<20)poses=['sit-blink','sit-blink','blink'];
    else if(cycle>=21&&cycle<23)poses=['look','look','think'];
  }
  return{angle,actors:[
    actor({x:play.x-dx,y:play.y-dy+24},poses[0],{red:false}),
    actor({x:play.x+dx,y:play.y+dy+12},poses[1],{red:false}),
    actor({x:play.x+Math.sin(t*.65)*20,y:play.y-125+Math.sin(t*1.1)*8},poses[2],{red:false}),
  ]};
}

// Milliseconds. gap: between two narration lines. first: from the opening line to the
// first visit (the characters notice, leave the seesaw and cross the courtyard).
// contact: how long a character stays in its contact pose. stagger: one character
// after the other at the ways in; through: the same way in, once the one before is through. walk/fly: calm travel speed in grid units per ms.
export const TIMING=Object.freeze({gap:1400,first:2100,react:500,contact:900,stagger:450,through:600,enter:420,inside:300,settle:1000,walk:.3,fly:.36,minMove:700});

// Places, in the 2880 x 1800 house grid. A chain runs from the ground up to the place,
// so walkers use the ladders and the roof instead of floating through the facade. The
// roof has a ladder on each side; a walker takes whichever way is shorter, over the ridge
// when needed.
const GROUND=1400,RIDGE={x:1440,y:862};
const base=x=>({x,y:GROUND});
const rightRoof=[base(1960),{x:1960,y:1266},{x:1960,y:1080},roofEntry];
const leftRoof=[base(926),{x:926,y:1266},{x:926,y:1080},{x:960,y:1066},RIDGE];
const chains={
  'side-hatch':[[inspectionSites['side-hatch'].point]],
  'left-window':[[base(926),{x:926,y:1266},inspectionSites['left-window'].point]],
  'right-window':[[base(1960),{x:1960,y:1266},windowEntry]],
  'roof-hatch':[rightRoof,[...leftRoof,inspectionSites.skylight.point,roofEntry]],
  skylight:[[...rightRoof,inspectionSites.skylight.point],[...leftRoof,inspectionSites.skylight.point]],
  chimney:[[inspectionSites.chimney.point]],
};
// 'hold:X:Y': a spot beside a place where a character waits out of someone's way.
const holdPoint=key=>{const [,x,y]=key.split(':').map(Number);return{x,y};};
const chainsOf=key=>key.startsWith('door-')?[[base(doorCenters[Number(key.slice(5))])]]:key.startsWith('hold:')?[[holdPoint(key)]]:chains[key];
export const placePoint=key=>chainsOf(key)[0].at(-1);
// Which ladder a vertical stretch uses: window ladders reach 1266, roof ladders go higher.
const ladderFor=(a,b)=>Math.abs(a.x-b.x)>1e-6||Math.abs(a.y-b.y)<1e-6?null:(a.x<1440?'left':'right')+(Math.min(a.y,b.y)<1266-1e-6?'-roof':'');
// Only Gemini flies; the top of the chimney is out of reach for the two walkers.
export const canReach=(i,key)=>i===2||key!=='chimney';
const same=(a,b)=>a.x===b.x&&a.y===b.y;
// House-grid points from one place to another for a walker: down its own chain to where
// the two chains meet (or to the ground), along the ground, and up the other chain.
function walkPoints(from,to) {
  let best=null;
  for(const a of chainsOf(from))for(const b of chainsOf(to)){
    let k=0;while(k<a.length&&k<b.length&&same(a[k],b[k]))k++;
    const pts=k?[...a.slice(k-1).reverse(),...b.slice(k)]:[...[...a].reverse(),...b];
    let len=0;for(let j=1;j<pts.length;j++)len+=Math.hypot(pts[j].x-pts[j-1].x,pts[j].y-pts[j-1].y)*(ladderFor(pts[j-1],pts[j])?1.5:1);
    if(!best||len<best.len-1e-9)best={pts,len};
  }
  return best.pts;
}
const insideX=[1332,1440,1548];

// A stable number from the role and the check result (FNV-1a), for the visit order and rotation.
function hash(text) {
  let h=2166136261;for(let i=0;i<text.length;i++){h^=text.charCodeAt(i);h=Math.imul(h,16777619)>>>0;}
  return h;
}
const seedOf=model=>hash([model.role,model.outcome,...Object.keys(model.caps||{}).sort().map(id=>`${id}:${model.caps[id]?.status}`)].join('|'));
const siteX={'left-window':980,'side-hatch':980,chimney:1260,skylight:1532,'roof-hatch':1840,'right-window':1900};
const rotations=[[0,1,2],[0,2,1],[1,0,2],[1,2,0],[2,0,1],[2,1,0]];
// Every capability the scene checks, in the order the visits happen (left to right through
// the house, with small seeded shifts), and the character for each.
function visitOrder(model,seed) {
  const route=model.route?.length?model.route:[model.rank];
  const items=route.map(d=>({key:`door-${d}`,site:'doors',door:d,check:doorChecks[d],x:doorCenters[d]}));
  const top=route.at(-1);
  items.push({key:`door-${top}`,site:'doors',door:top,check:doorEntryCheck,x:doorCenters[top]+120});
  Object.keys(siteChecks).forEach((site,i)=>items.push({key:site,site,door:null,check:siteChecks[site],x:siteX[site]+((seed>>>(i*3))%5-2)*40}));
  return items.sort((a,b)=>a.x-b.x||((seed>>>7)&1?1:-1)*a.key.localeCompare(b.key));
}
// Candidates: a few seeded orders times the rotations of the three characters. Kept: the
// chimney falls to Gemini, and (when possible) each character gets a door and another
// place. Preferred: the calmest plans (lowest top travel speed); near-ties go to the seed.
function orderVisits(model,cost) {
  const seed=seedOf(model),candidates=[];
  for(let v=0;v<6;v++){
    const items=visitOrder(model,hash(`${seed}:${v}`));
    for(const rot of rotations){
      if(!items.every((it,k)=>canReach(rot[k%3],it.key)))continue;
      // A walker's first stop is on the ground: no ladder straight off the seesaw.
      if(items.slice(0,3).some((it,k)=>rot[k]!==2&&placePoint(it.key).y<1300))continue;
      const mixed=[0,1,2].every(a=>{const mine=items.filter((_,k)=>rot[k%3]===a);return mine.some(it=>it.site==='doors')&&mine.some(it=>it.site!=='doors');});
      const visits=items.map((it,k)=>({key:it.key,site:it.site,door:it.door,check:it.check,actor:rot[k%3],at:TIMING.first+k*TIMING.gap}));
      candidates.push({visits,mixed,cost:cost(visits)});
    }
  }
  const pool=candidates.some(c=>c.mixed)?candidates.filter(c=>c.mixed):candidates;
  const low=Math.min(...pool.map(c=>c.cost)),calm=pool.filter(c=>c.cost<=low*1.03+1e-9);
  // In order of preference: the calm plans starting from the seeded one, then the rest
  // from calmest up (buildPlan keeps the first one where nobody crowds anyone).
  const rest=pool.filter(c=>!calm.includes(c)).sort((a,b)=>a.cost-b.cost);
  return[...calm.slice(seed%calm.length),...calm.slice(0,seed%calm.length),...rest].map(c=>c.visits);
}
// The ways in that the result opened, in a fixed order (door, right window, roof hatch).
export function openPaths(model) {
  if(model.outcome!=='reachable')return[];
  return wayIn.filter(w=>model.caps?.[w.check]?.status==='yes').map(w=>({check:w.check,key:w.place==='door'?`door-${model.rank}`:w.place}));
}

// Travel: a list of segments in world coordinates.
function segmentsFor(i,from,to,layout,start) {
  const hp=v=>housePoint(v,layout),target=hp(placePoint(to));
  const here=from==='seat'?start.actors[i]:hp(placePoint(from));
  if(i===2){
    // Gemini flies in a low arc that never rises above the top of the chimney.
    const d=Math.hypot(target.x-here.x,target.y-here.y),ceiling=hp(inspectionSites.chimney.point).y-10;
    return[{a:here,b:target,pose:'fly',hop:Math.max(0,Math.min(90,d*.22,(here.y+target.y)/2-ceiling)),w:1}];
  }
  const segs=[],raw=from==='seat'?[null,...bestFromGround(to)]:walkPoints(from,to);
  let pts=raw.slice(from==='seat'?1:0).map(hp);
  if(from==='seat'){
    const ground={x:here.x+(i===0?-22:22),y:layout.playground.floor};
    segs.push({a:here,b:ground,pose:'enter',hop:40,w:1,ladder:null});
    pts=[ground,...pts];
  }
  for(let j=1;j<pts.length;j++){
    const a=pts[j-1],b=pts[j],ladder=raw[j-1]?ladderFor(raw[j-1],raw[j]):null;
    segs.push({a,b,pose:ladder?'climb':'walk',hop:0,w:ladder?1.5:1,ladder});
  }
  return segs;
}
// From the courtyard: the chain of a place that starts closest to the courtyard (left).
function bestFromGround(to) {
  return chainsOf(to).reduce((best,c)=>c[0].x<best[0].x?c:best);
}
const lengthOf=segs=>segs.reduce((s,g)=>s+Math.hypot(g.b.x-g.a.x,g.b.y-g.a.y)*g.w,0);
function along(segs,u) {
  const total=lengthOf(segs);let s=u*total;
  for(const g of segs){
    const len=Math.hypot(g.b.x-g.a.x,g.b.y-g.a.y)*g.w;
    if(s<=len||g===segs.at(-1)){const t=len?clamp(s/len):1,p=lerp(g.a,g.b,t);p.y-=Math.sin(t*Math.PI)*g.hop;return{...p,pose:g.pose};}
    s-=len;
  }
  return{...segs[0].a,pose:segs[0].pose};
}

// The plan, cached per model object.
const plans=new WeakMap();
export function choreography(model) {
  if(!plans.has(model))plans.set(model,buildPlan(model));
  return plans.get(model);
}
function buildPlan(model) {
  if(model.outcome==='unavailable')return{visits:[],legs:[[],[],[]],vaultAt:0,total:TIMING.settle,paths:[],assigned:[],insideAt:null};
  const L0=layoutFor(1280),S0=leisureState(0,false,L0);
  const duration=(i,from,to)=>lengthOf(segmentsFor(i,from,to,L0,S0))/(i===2?TIMING.fly:TIMING.walk);
  // How much faster than the calm pace the busiest move of a plan has to be.
  const cost=visits=>{
    const at=['seat','seat','seat'],ready=[TIMING.react,TIMING.react,TIMING.react];let worst=0;
    for(const v of visits){worst=Math.max(worst,duration(v.actor,at[v.actor],v.key)/Math.max(1,v.at-ready[v.actor]));at[v.actor]=v.key;ready[v.actor]=v.at+TIMING.contact;}
    return worst;
  };
  // Two characters never stand at the same place, or so close that their name tags
  // touch: a character that has finished at a place moves on right after its contact
  // (and waits at its next place) whenever staying would crowd someone else. Repeated
  // until no two stays crowd each other; a plan where that does not work gives way to
  // the next preferred one.
  let first=null;
  for(const visits of orderVisits(model,cost)){
    const modes=new Map();let built,clash;
    for(let round=0;round<12;round++){
      built=placeLegs(model,visits,modes,duration);clash=crowdedStay(built.legs);
      if(!clash||!makeRoom(clash,built.legs,modes))break;
    }
    if(!clash)return built;
    first??=built;
  }
  return first;
}
// Where two characters standing still would be too close, in house-grid units: on a
// laptop screen the widest pair of name tags needs about 150 units side by side, and on
// a phone 85 units one above the other. Neighbouring doors (230 apart) are not crowded;
// on a phone their tags can still touch, and js/tags.js lifts one above its head.
export const CROWD=Object.freeze({x:200,y:85});
export const crowded=(a,b)=>Math.abs(a.x-b.x)<CROWD.x&&Math.abs(a.y-b.y)<CROWD.y;
// Every still stay of each character: [from arrival to departure] at a place. An ending
// stay lasts until the character has faded through its way in.
export function stays(legs) {
  return legs.map((list,i)=>list.map((l,k)=>({i,k,n:l.n,hold:Boolean(l.hold),key:l.to,point:placePoint(l.to),from:l.t1,to:list[k+1]?.t0??(l.end?l.at+150+TIMING.enter:Infinity)})));
}
// The first pair of stays that overlap in time at crowded places, earlier one first.
function crowdedStay(legs) {
  const all=stays(legs);
  for(let i=0;i<3;i++)for(let j=i+1;j<3;j++)for(const A of all[i])for(const B of all[j]){
    if(Math.min(A.to,B.to)<=Math.max(A.from,B.from)||!crowded(A.point,B.point))continue;
    return A.from<=B.from?[A,B]:[B,A];
  }
  return null;
}
// One fix for a crowded pair (A was there first, B came): A moves on right after its
// contact ('early'); if B only came because it left its last place early, or A leaving
// early is not enough, that character steps aside instead and waits there ('aside').
// Returns false when nothing more can be done.
function makeRoom([A,B],legs,modes) {
  const aside=(i,n,from)=>{
    const m=modes.get(`${i}:${n}`),p=placePoint(legs[i].find(l=>l.n===n&&!l.hold).to);
    if(m?.kind!=='early')return false;
    let point;
    if(i===2)point={x:p.x,y:p.y-CROWD.y-40};
    else if(p.y>=1390)point={x:from.x+(p.x<=from.x?-1:1)*CROWD.x,y:GROUND};
    else return false;
    modes.set(`${i}:${n}`,{kind:'aside',point});return true;
  };
  const before=B.hold||B.n===undefined?undefined:modes.get(`${B.i}:${B.n-1}`);
  if(before?.kind==='early')return aside(B.i,B.n-1,before.from);
  if(A.hold||A.n===undefined||A.k+1>=legs[A.i].length)return false;
  const m=modes.get(`${A.i}:${A.n}`);
  if(!m){modes.set(`${A.i}:${A.n}`,{kind:'early',from:B.point});return true;}
  return aside(A.i,A.n,m.from);
}
function placeLegs(model,visits,modes,duration) {
  const legs=[[],[],[]],cur=['seat','seat','seat'],free=[TIMING.react,TIMING.react,TIMING.react],count=[0,0,0];
  const L0=layoutFor(1280),S0=leisureState(0,false,L0);
  // at: the scheduled moment (contact, or going in). An early move (soon) leaves right
  // after the last contact at calm speed and arrives before at; the character waits there.
  function move(i,to,at,extra,soon=false) {
    const need=Math.max(TIMING.minMove,duration(i,cur[i],to));
    let t0=Math.max(free[i],at-need),t1=at;
    if(cur[i]===to)t0=at;else if(soon){t0=Math.min(free[i],at);t1=Math.min(at,t0+need);}
    // Ladders this move uses; walking along the roof keeps the ladder it came up by.
    const used=i===2?[]:[...new Set(segmentsFor(i,cur[i],to,L0,S0).map(g=>g.ladder).filter(Boolean))];
    const prev=legs[i].at(-1),raised=k=>k!=='seat'&&placePoint(k).y<1300;
    const ladders=used.length||!raised(cur[i])?used:prev?.ladders||[];
    legs[i].push({from:cur[i],to,t0,t1,at,ladders,...extra});cur[i]=to;free[i]=at+TIMING.contact;
  }
  // Right after a contact, a few steps aside to wait out of the way.
  function hold(i,point,n) {
    const key=`hold:${point.x}:${point.y}`,t0=free[i],t1=t0+Math.max(TIMING.minMove,duration(i,cur[i],key));
    move(i,key,t1,{hold:true,n},true);legs[i].at(-1).t0=t0;free[i]=t1;
  }
  const leaving=i=>modes.get(`${i}:${count[i]-1}`)?.kind==='early';
  for(const v of visits){
    const i=v.actor,n=count[i];
    move(i,v.key,v.at,{visit:v,n,doorN:legs[i].filter(l=>l.visit?.site==='doors').length},leaving(i));count[i]++;
    const m=modes.get(`${i}:${n}`);if(m?.kind==='aside')hold(i,m.point,n);
  }
  const vaultAt=(visits.at(-1)?.at??TIMING.first)+TIMING.gap;
  const paths=openPaths(model);
  if(!paths.length)return{visits,legs,vaultAt,total:vaultAt+TIMING.settle,paths,assigned:[],insideAt:null};
  // Each character goes in through a way the result opened. Whoever checked a way leads
  // it; every open way gets someone when there are enough characters; the rest take the
  // nearest open way. With one way open, all three use it, one after the other.
  const assigned=[null,null,null];
  for(const p of paths){const lead=visits.find(v=>v.check===p.check)?.actor;if(lead!==undefined&&assigned[lead]===null)assigned[lead]=p;}
  for(const p of paths)if(!assigned.includes(p)){const i=[0,1,2].find(a=>assigned[a]===null);if(i!==undefined)assigned[i]=p;}
  for(const i of [0,1,2])if(assigned[i]===null)assigned[i]=paths.reduce((best,p)=>duration(i,cur[i],p.key)<duration(i,cur[i],best.key)?p:best);
  const leads=new Set(paths.map(p=>visits.find(v=>v.check===p.check)?.actor));
  const order=[0,1,2].sort((a,b)=>(leads.has(b)-leads.has(a))||paths.indexOf(assigned[a])-paths.indexOf(assigned[b])||duration(a,cur[a],assigned[a].key)-duration(b,cur[b],assigned[b].key)||a-b);
  // Two in a row through the same way: the second waits until the first is through,
  // unless swapping the last two keeps the ways apart.
  if(assigned[order[1]]===assigned[order[2]]&&assigned[order[0]]!==assigned[order[1]])[order[0],order[1]]=[order[1],order[0]];
  let at=vaultAt;
  order.forEach((i,j)=>{
    if(j)at+=assigned[i]===assigned[order[j-1]]?TIMING.through:TIMING.stagger;
    move(i,assigned[i].key,at,{end:true,order:j},leaving(i));
  });
  const insideAt=at+150+TIMING.enter+30;
  return{visits,legs,vaultAt,total:insideAt+TIMING.inside,paths,assigned,insideAt};
}

function contactPose(i,leg,local) {
  const key=leg.to,door=key.startsWith('door-');
  if(i===0){
    if(door)return leg.visit.check===doorEntryCheck?'handle':leg.doorN%2?'push':'knock';
    return key==='side-hatch'?'push':'knock';
  }
  if(i===1)return local<.35?'inspect':'push';
  return local<.35?'inspect':'probe';
}
// One character at time t (ms).
function actorAt(i,t,plan,model,start,layout) {
  const hp=v=>housePoint(v,layout),legs=plan.legs[i];
  let k=-1;for(let j=0;j<legs.length;j++)if(legs[j].t0<=t)k=j;
  const seatPose=i===2?'alert':'ready';
  if(k<0)return{a:actor(start.actors[i],seatPose),touch:null,at:'seat'};
  const leg=legs[k];
  if(t<leg.t1&&leg.t1>leg.t0){
    const segs=segmentsFor(i,leg.from,leg.to,layout,start),u=ease((t-leg.t0)/(leg.t1-leg.t0||1));
    const p=along(segs,u);
    return{a:actor(p,p.pose,{moving:true}),touch:null,at:leg.to,moving:true,ladders:new Set(leg.ladders)};
  }
  // Standing at a raised place keeps the ladder it came up by.
  const spot=hp(placePoint(leg.to)),ladders=new Set(i!==2&&placePoint(leg.to).y<1300?leg.ladders:[]);
  if(leg.end){
    const enterStart=leg.at+150,gone=clamp((t-enterStart)/TIMING.enter);
    if(plan.insideAt!==null&&t>=plan.insideAt){
      const o=clamp((t-plan.insideAt)/TIMING.inside);
      return{a:actor(hp({x:insideX[i],y:1088}),'celebrate',{scale:.86,opacity:o}),touch:null,at:'inside',inside:true};
    }
    if(t<leg.at)return{a:actor(spot,'idle'),touch:null,at:leg.to,ladders};
    return{a:actor({x:spot.x,y:spot.y},t<enterStart&&leg.order===0?'signal':'enter',{opacity:1-gone,scale:1-gone*.18}),touch:null,at:leg.to,ladders:gone<1?ladders:new Set()};
  }
  const local=(t-leg.at)/TIMING.contact;
  if(leg.visit&&local>=0&&local<1){
    const pose=contactPose(i,leg,local),p={...spot};
    if(pose==='handle')p.y-=Math.sin(clamp(local)*Math.PI)*Math.max(0,111*layout.house.scale-88);
    return{a:actor(p,pose),touch:leg.to,at:leg.to,ladders};
  }
  let pose='idle';
  if(t>=plan.vaultAt&&!plan.paths.length)pose=model.outcome==='blocked'?'blocked':'puzzled';
  return{a:actor(spot,pose),touch:null,at:leg.to,ladders};
}
export function simulationFrame(model,progress,start=leisureState(0),layout=layoutFor(1280)) {
  if(model.outcome==='unavailable')return{actors:start.actors,stage:'unavailable',attempts:[false,false,false],touch:[null,null,null],locations:[null,null,null],openDoor:false,openWindow:false,openRoof:false,openSites:[],inside:false,ladders:{left:false,right:false,leftRoof:false,rightRoof:false},paths:[]};
  const plan=choreography(model),t=clamp(progress)*plan.total;
  const states=[0,1,2].map(i=>actorAt(i,t,plan,model,start,layout));
  const used=new Set(states.flatMap(s=>[...(s.ladders||[])]));
  // A way in opens when the first character arrives at it, and stays open.
  const opened=new Set();
  plan.legs.forEach(legs=>legs.forEach(l=>{if(l.end&&t>=l.at)opened.add(l.to);}));
  let stage;
  if(t<TIMING.react)stage='reacting';
  else if(t<TIMING.first)stage='leaving-play';
  else if(t<plan.vaultAt)stage='trying-entries';
  else if(plan.paths.length)stage=t>=plan.insideAt?'inside':'entering';
  else stage=model.outcome==='approval'?'approval':model.outcome==='unknown'?'unknown':'blocked';
  return{stage,actors:states.map(s=>s.a),attempts:states.map(s=>Boolean(s.touch)),touch:states.map(s=>s.touch),locations:states.map(s=>s.at==='seat'||s.at==='inside'?null:s.at),
    inside:stage==='inside',paths:plan.paths.map(p=>p.key),
    openDoor:[...opened].some(k=>k.startsWith('door-')),openWindow:opened.has('right-window'),openRoof:opened.has('roof-hatch'),
    openSites:['right-window','roof-hatch'].filter(k=>opened.has(k)),
    ladders:{left:used.has('left')&&!used.has('left-roof'),right:used.has('right')&&!used.has('right-roof'),leftRoof:used.has('left-roof'),rightRoof:used.has('right-roof')}};
}
export function resultFrame(model,seconds,layout=layoutFor(1280),start=leisureState(0,false,layout)) {
  const f=simulationFrame(model,1,start,layout);
  if(model.outcome==='unavailable')return f;
  f.actors=f.actors.map((a,i)=>({...a,y:a.y+(i===2?Math.sin(seconds*1.1)*3:0),pose:model.outcome==='reachable'?(seconds<2?'celebrate':seconds%7>5.6?'blink':'idle'):model.outcome==='blocked'?'blocked':'puzzled'}));
  return f;
}
