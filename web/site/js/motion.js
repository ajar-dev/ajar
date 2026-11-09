import { layoutFor,housePoint,doorCenters,windowEntry,roofEntry,inspectionSites } from './geometry.js';
export { doorCenters } from './geometry.js';
export const SIMULATION_MS=24000;
export const clamp=x=>Math.max(0,Math.min(1,x));
const ease=x=>{x=clamp(x);return x*x*(3-2*x);};
const point=(a,b,t)=>{t=ease(t);return{x:a.x+(b.x-a.x)*t,y:a.y+(b.y-a.y)*t};};
const actor=(pos,pose,extra={})=>({...pos,pose,red:true,opacity:1,scale:1,...extra});
const hop=(a,b,t,height)=>{const p=point(a,b,t);p.y-=Math.sin(clamp(t)*Math.PI)*height;return p;};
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
export function entryForModel(model) {
  if(model.outcome!=='reachable')return null;
  const ids={run_release_automation:0,read_repo_secrets:1,run_credentialed_workflow:2};
  if(model.selected?.status==='yes'&&ids[model.selected.id]!==undefined)return ids[model.selected.id];
  for(const id of Object.keys(ids))if(model.caps?.[id]?.status==='yes')return ids[id];
  return null;
}
function gptPatrol(p,begin,ground,hp,scale) {
  const left=hp(inspectionSites['left-window'].point),hatch=hp(inspectionSites['side-hatch'].point),right=hp(windowEntry);
  const leftBase=hp({x:926,y:1400}),leftSill=hp({x:926,y:1266}),rightBase=hp({x:1960,y:1400}),rightSill=hp({x:1960,y:1266});
  let position,pose,site=p<.33?'left-window':p<.44?'side-hatch':'right-window';
  if(p<.06){position=begin;pose='ready';}
  else if(p<.14){position=hop(begin,ground,(p-.06)/.08,38);pose='enter';}
  else if(p<.22){position=point(ground,leftBase,(p-.14)/.08);pose='walk';}
  else if(p<.26){position=point(leftBase,leftSill,(p-.22)/.04);pose='climb';}
  else if(p<.28){position=point(leftSill,left,(p-.26)/.02);pose='walk';}
  else if(p<.33){position=left;pose=p<.295?'inspect':'push';}
  else if(p<.35){position=point(left,leftSill,(p-.33)/.02);pose='walk';}
  else if(p<.38){position=point(leftSill,leftBase,(p-.35)/.03);pose='climb';}
  else if(p<.395){position=point(leftBase,hatch,(p-.38)/.015);pose='walk';}
  else if(p<.44){position=hatch;pose='push';}
  else if(p<.575){
    const u=(p-.44)/.135;position=point(hatch,rightBase,u);position.y+=Math.sin(clamp(u)*Math.PI)*28*scale;pose='walk';
  }
  else if(p<.615){position=point(rightBase,rightSill,(p-.575)/.04);pose='climb';}
  else if(p<.625){position=point(rightSill,right,(p-.615)/.01);pose='walk';}
  else{position=right;pose='push';}
  return{actor:actor(position,pose),site,ladderSide:p>=.22&&p<.38?'left':p>=.575?'right':null};
}
function geminiPatrol(p,begin,hp) {
  const chimney=hp(inspectionSites.chimney.point),skylight=hp(inspectionSites.skylight.point),hatch=hp(roofEntry);
  let position,pose,site=p<.30?'chimney':p<.48?'skylight':'roof-hatch';
  if(p<.06){position=begin;pose='alert';}
  else if(p<.22){position=hop(begin,chimney,(p-.06)/.16,44);pose='fly';}
  else if(p<.30){position=chimney;pose=p<.235?'inspect':'probe';}
  else if(p<.40){position=hop(chimney,skylight,(p-.30)/.10,38);pose='fly';}
  else if(p<.48){position=skylight;pose=p<.415?'inspect':'probe';}
  else if(p<.58){position=hop(skylight,hatch,(p-.48)/.10,32);pose='fly';}
  else{position=hatch;pose=p<.595?'inspect':'probe';}
  return{actor:actor(position,pose),site};
}
function probes(model,p,start,layout) {
  const hp=v=>housePoint(v,layout),begin=start.actors;
  const ground=[{x:begin[0].x-22,y:layout.playground.floor},{x:begin[1].x+22,y:layout.playground.floor}];
  const cBase=hp({x:1096,y:1400});let c,cPose='walk',door=0;
  if(p<.06){c=begin[0];cPose='ready';}
  else if(p<.14){c=hop(begin[0],ground[0],(p-.06)/.08,44);cPose='enter';}
  else if(p<.32)c=point(ground[0],cBase,(p-.14)/.18);
  else {
    const route=model.route?.length?model.route:[model.rank];
    const scaled=clamp((p-.32)/.34)*route.length;
    const index=Math.min(route.length-1,Math.floor(scaled)),local=scaled-index;door=route[index];
    c=point(hp({x:index?doorCenters[route[index-1]]:1096,y:1400}),hp({x:doorCenters[door],y:1400}),local/.38);
    cPose=local<.38?'walk':['knock','handle','push'][index%3];
    if(cPose==='handle')c.y-=Math.sin(clamp((local-.38)/.62)*Math.PI)*Math.max(0,111*layout.house.scale-88);
  }
  const gpt=gptPatrol(p,begin[1],ground[1],hp,layout.house.scale),gem=geminiPatrol(p,begin[2],hp);
  return{actors:[actor(c,cPose),gpt.actor,gem.actor],door,locations:[null,gpt.site,gem.site],ladderSide:gpt.ladderSide};
}
function path(points,u,poses) {
  const scaled=clamp(u)*(points.length-1),i=Math.min(points.length-2,Math.floor(scaled));
  return{...point(points[i],points[i+1],scaled-i),pose:poses[i]};
}
function followers(at,winner,entry,u,layout) {
  const hp=v=>housePoint(v,layout),base=hp({x:1960,y:1400}),sill=hp({x:1960,y:1266}),roof=hp({x:1960,y:1090});
  const follow=(points,poses)=>{const next=path(points,u,poses);return actor(next,next.pose);};
  return at.map((a,i)=>{
    if(i===winner)return actor(entry,u>.9?'enter':'signal');
    if(i===2)return actor(hop(a,entry,u,75),'fly');
    if(winner===0)return follow([a,sill,base,entry],['walk','climb','walk']);
    if(winner===1)return follow([a,base,sill,entry],['walk','climb','walk']);
    return follow(i===0?[a,base,roof,entry]:[a,sill,roof,entry],['walk','climb','walk']);
  });
}
export function simulationFrame(model,progress,start=leisureState(0),layout=layoutFor(1280)) {
  const p=clamp(progress),winner=entryForModel(model),hp=v=>housePoint(v,layout);
  if(model.outcome==='unavailable')return{actors:start.actors,stage:'unavailable',winner:null,attempts:[false,false,false],openDoor:false,openWindow:false,openRoof:false,inside:false,locations:[null,null,null],openSites:[]};
  const probe=probes(model,Math.min(p,.66),start,layout);
  let actors=probe.actors,stage=p<.06?'reacting':p<.14?'leaving-play':p<.28?'separate-routes':'trying-entries';
  let attempts=actors.map(a=>['knock','handle','push','probe'].includes(a.pose));
  if(p>=.66) {
    attempts=[false,false,false];
    if(winner===null) {
      stage=model.outcome==='unknown'?'unknown':model.outcome==='approval'?'approval':'blocked';
      actors=actors.map(a=>({...a,pose:stage==='blocked'?'blocked':'puzzled'}));
    } else {
      const entry=hp(winner===0?{x:doorCenters[model.rank],y:1400}:winner===1?windowEntry:roofEntry);
      if(p<.72){stage='route-confirmed';actors=actors.map((a,i)=>({...a,pose:i===winner?'signal':i===2?'inspect':'alert'}));}
      else if(p<.90){stage='joining';actors=followers(actors,winner,entry,(p-.72)/.18,layout);}
      else if(p<.96){
        const order=[winner,...[0,1,2].filter(i=>i!==winner)];
        stage='entering';actors=actors.map((a,i)=>actor({x:entry.x+(i-1)*6,y:entry.y},'enter',{
          opacity:1-clamp((p-.90-order.indexOf(i)*.008)/.04),scale:1-clamp((p-.90)/.06)*.18,
        }));
      } else {
        stage='inside';actors=[1332,1440,1548].map((x,i)=>actor(hp({x,y:1088}),'celebrate',{
          scale:.86,opacity:clamp((p-.96-i*.003)/.028),
        }));
      }
    }
  }
  return{stage,winner,actors,attempts,attemptDoor:probe.door,inside:stage==='inside',locations:probe.locations,
    openSites:winner===1&&p>=.66?['right-window']:winner===2&&p>=.66?['roof-hatch']:[],
    openDoor:winner===0&&p>=.66,openWindow:winner===1&&p>=.66,openRoof:winner===2&&p>=.66,
    ladder:Boolean(probe.ladderSide),ladderSide:p>=.72&&winner!==null?'right':probe.ladderSide,roofLadder:winner===2&&p>=.72,
  };
}
export function resultFrame(model,seconds,layout=layoutFor(1280),start=leisureState(0,false,layout)) {
  const f=simulationFrame(model,1,start,layout);
  if(model.outcome==='unavailable')return f;
  f.actors=f.actors.map((a,i)=>({...a,y:a.y+(i===2?Math.sin(seconds*1.1)*3:0),pose:model.outcome==='reachable'?(seconds<2?'celebrate':seconds%7>5.6?'blink':'idle'):model.outcome==='blocked'?'blocked':'puzzled'}));
  return f;
}
