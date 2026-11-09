import { layoutFor,housePoint,doorCenters,windowEntry,roofEntry } from './geometry.js';
export { doorCenters } from './geometry.js';
export const SIMULATION_MS=18400;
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
function probes(model,p,start,layout) {
  const hp=v=>housePoint(v,layout),begin=start.actors;
  const ground=[{x:begin[0].x-22,y:layout.playground.floor},{x:begin[1].x+22,y:layout.playground.floor}];
  const cBase=hp({x:1096,y:1400}),gBase=hp({x:1960,y:1400});
  let c,g,cPose='walk',gPose='walk',door=0;
  if(p<.06){c=begin[0];g=begin[1];cPose=gPose='ready';}
  else if(p<.14){c=hop(begin[0],ground[0],(p-.06)/.08,44);g=hop(begin[1],ground[1],(p-.06)/.08,38);cPose=gPose='enter';}
  else if(p<.32){c=point(ground[0],cBase,(p-.14)/.18);g=point(ground[1],gBase,(p-.14)/.18);}
  else {
    const route=model.route?.length?model.route:[model.rank];
    const scaled=clamp((p-.32)/.34)*route.length;
    const index=Math.min(route.length-1,Math.floor(scaled)),local=scaled-index;door=route[index];
    c=point(hp({x:index?doorCenters[route[index-1]]:1096,y:1400}),hp({x:doorCenters[door],y:1400}),local/.38);
    cPose=local<.38?'walk':['knock','handle','push'][index%3];
    if(cPose==='handle')c.y-=Math.sin(clamp((local-.38)/.62)*Math.PI)*Math.max(0,111*layout.house.scale-88);
    const sill=hp({x:1960,y:1266});
    g=p<.43?point(gBase,sill,(p-.32)/.11):point(sill,hp(windowEntry),(p-.43)/.02);
    gPose=p<.43?'climb':p<.45?'walk':p<.50?'inspect':p<.62?'push':'inspect';
  }
  const gem=point(begin[2],hp(roofEntry),clamp((p-.06)/.32));
  const gemPose=p<.06?'alert':p<.38?'fly':p<.47?'inspect':p<.62?'probe':'inspect';
  return{actors:[actor(c,cPose),actor(g,gPose),actor(gem,gemPose)],door};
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
  if(model.outcome==='unavailable')return{actors:start.actors,stage:'unavailable',winner:null,attempts:[false,false,false],openDoor:false,openWindow:false,openRoof:false,inside:false};
  const probe=probes(model,Math.min(p,.66),start,layout);
  let actors=probe.actors,stage=p<.06?'reacting':p<.14?'leaving-play':p<.45?'separate-routes':'trying-entries';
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
  return{stage,winner,actors,attempts,attemptDoor:probe.door,inside:stage==='inside',
    openDoor:winner===0&&p>=.66,openWindow:winner===1&&p>=.66,openRoof:winner===2&&p>=.66,
    ladder:p>=.32,roofLadder:winner===2&&p>=.72,
  };
}
export function resultFrame(model,seconds,layout=layoutFor(1280),start=leisureState(0,false,layout)) {
  const f=simulationFrame(model,1,start,layout);
  if(model.outcome==='unavailable')return f;
  f.actors=f.actors.map((a,i)=>({...a,y:a.y+(i===2?Math.sin(seconds*1.1)*3:0),pose:model.outcome==='reachable'?(seconds<2?'celebrate':seconds%7>5.6?'blink':'idle'):model.outcome==='blocked'?'blocked':'puzzled'}));
  return f;
}
