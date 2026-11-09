// Editable pixel cels. One character pivot, one drawing pass per limb.
export const FRAME = { width: 160, height: 144, pivotX: 80, pivotY: 126, columns: 8 };
const C = { ink:'#182E36', orange:'#D37A58', rust:'#B96547', blue:'#7E91E8', blueDark:'#6179CF', light:'#AAB6FA', cyan:'#B9EBEF', red:'#FA4141', redDark:'#9B2835', gem:'#7299E8', gemLight:'#A7C2F1', gemDark:'#5275C0' };
const r = (x,y,w,h,c) => `<rect x="${Math.round(x)}" y="${Math.round(y)}" width="${Math.max(1,Math.round(w))}" height="${Math.max(1,Math.round(h))}" fill="${c}"/>`;
const pulse = [0,0,1,2,2,1,0,0], swing = [0,1,1,0,0,-1,-1,0];
const limb = (name, content) => `<g data-limb="${name}">${content}</g>`;
function eyes(name, pose, k, red, y, xs) {
  const blink = ['blink','sit-blink','probe'].includes(pose) && k >= 3 && k <= 4;
  const happy = ['sit','sit-blink','laugh','wave','celebrate'].includes(pose) && !red && !blink;
  const puzzled = ['puzzled','blocked','think'].includes(pose);
  const look = ['look','inspect','think','puzzled','blocked'].includes(pose) ? swing[k] : pose === 'probe' ? (k<4?0:1) : 0;
  let s='';
  if (name==='chatgpt' && !happy && !red && !blink && !puzzled) {
    for(const [x,dy] of [[-4,-2],[-3,-1],[-2,0],[-3,1],[-4,2]])s+=r(x+look,y+dy,1,1,C.cyan);
    return s+r(2+look,y+2,3,1,C.cyan);
  }
  for(const [i,x0] of xs.entries()) {
    const x=x0+look;
    if(happy) s+=r(x-1,y+1,1,1,name==='chatgpt'?C.cyan:C.ink)+r(x,y,1,1,name==='chatgpt'?C.cyan:C.ink)+r(x+1,y+1,1,1,name==='chatgpt'?C.cyan:C.ink);
    else if(blink||puzzled) s+=r(x-1,y+1+(puzzled&&i===1?1:0),3,1,red?C.red:C.ink);
    else if(red) {
      for(let j=0;j<3;j++)s+=r(x-1+j,y-3+(i===0?j:2-j),1,1,name==='chatgpt'?C.red:C.redDark);
      s+=r(x-1,y,2,2,C.red)+r(x,y,1,1,'#FFD1B3');
    } else s+=r(x,y,1,name==='claude'?4:2,C.ink);
  }
  return s;
}
function arm(side, hand, color, shade, shoulderY=-9) {
  const sx=side*(color===C.orange?12:6), [hx,hy]=hand;
  const elbowY=Math.max(hy+2,shoulderY);
  return limb(side<0?'left-arm':'right-arm',r(Math.min(sx,hx),shoulderY,Math.abs(hx-sx)+2,2,shade)+r(hx,Math.min(elbowY,hy),2,Math.abs(elbowY-hy)+2,color)+r(hx-1,hy,3,2,color));
}
function claude(pose,k,red) {
  const seated=(['sit','sit-blink','laugh','wave','look'].includes(pose) && !red)||pose==='ready';
  const bodyY=pose==='laugh'?pulse[k]===2?1:0:pose==='enter'?1:0;
  let s='';
  const feet=[-9,-5,4,8];
  for(const [i,x] of feet.entries()) {
    const step=['walk','enter','climb'].includes(pose)?swing[(k+(i%2)*4)%8]:0;
    s+=limb(`leg-${i+1}`,seated?r(x,-6,2,4,i%3===0?C.rust:C.orange)+r(x+1+swing[k],-2,3,2,C.orange):r(x,-6+bodyY,2,4,C.rust)+r(x+step,-2-Math.max(0,-step),2,2,C.orange));
  }
  let left=[-14,-9+bodyY],right=[12,-9+bodyY];
  if(seated){left=[-13,-7];right=[11,-7];}
  if(pose==='wave'||pose==='signal'){right=[14,-20-swing[k]];}
  if(pose==='laugh'){left=[-13,-12];right=[11,-12];}
  if(pose==='alert'){left=[-15,-13-pulse[k]];right=[13,-13-pulse[k]];}
  if(pose==='knock'){right=[14+pulse[k],-21-pulse[k]];}
  if(pose==='handle'){right=[16+pulse[k],-22];}
  if(pose==='push'){left=[-12,-14-pulse[k]];right=[14,-14-pulse[k]];}
  if(pose==='climb'){left=[-14,-18-(k<4?3:0)];right=[12,-18-(k>=4?3:0)];}
  if(pose==='celebrate'){left=[-15,-19-pulse[k]];right=[13,-19-pulse[k]];}
  if(pose==='puzzled'||pose==='blocked'){left=[-15,-8+pulse[k]];right=[13,-8+pulse[k]];}
  s+=arm(-1,left,C.orange,C.rust,-10+bodyY)+arm(1,right,C.orange,C.rust,-10+bodyY);
  s+=r(-11,-20+bodyY,22,14,C.orange);
  s+=eyes('claude',pose,k,red,-16+bodyY,[-5,6]);
  return s;
}
function chatgpt(pose,k,red) {
  const seated=(['sit','sit-blink','laugh','wave','look'].includes(pose)&&!red)||pose==='ready';
  const bodyY=pose==='laugh'&&pulse[k]===2?1:0;
  let s='';
  for(const [i,x] of [-4,2].entries()) {
    const step=['walk','climb','enter'].includes(pose)?swing[(k+i*4)%8]:0;
    s+=limb(`leg-${i+1}`,r(x,-4+bodyY,2,2,C.blueDark)+r(x+(seated?swing[k]:step),-2-Math.max(0,-step),3,2,C.blue));
  }
  let left=[-8,-6],right=[6,-6];
  if(seated){left=[-8,-8];right=[6,-8];}
  if(pose==='wave'||pose==='signal'){left=[-13,-22-swing[k]];}
  if(pose==='laugh'){left=[-10,-10];right=[8,-10];}
  if(pose==='alert'){left=[-12,-14-pulse[k]];right=[10,-14-pulse[k]];}
  if(pose==='push'){left=[-12,-18-pulse[k]];right=[10,-18-pulse[k]];}
  if(pose==='climb'){left=[-12,-18-(k<4?3:0)];right=[10,-18-(k>=4?3:0)];}
  if(pose==='inspect'){left=[-9,-12];right=[8,-15-pulse[k]];}
  if(pose==='celebrate'){left=[-13,-22-pulse[k]];right=[11,-22-pulse[k]];}
  if(pose==='puzzled'||pose==='blocked'){left=[-11,-8+pulse[k]];right=[9,-8+pulse[k]];}
  // These are the ONLY two arm groups, including raised and climbing poses.
  s+=arm(-1,left,C.blue,C.blueDark,-8+bodyY)+arm(1,right,C.blue,C.blueDark,-8+bodyY);
  s+=r(-4,-9+bodyY,8,6,C.blue)+r(-3,-8+bodyY,6,1,C.light);
  s+=r(-5,-26+bodyY,4,1,C.light)+r(1,-26+bodyY,4,1,C.light)+r(-8,-25+bodyY,16,2,C.blue);
  s+=r(-10,-23+bodyY,20,3,C.blue)+r(-11,-20+bodyY,22,7,C.blue)+r(-10,-13+bodyY,20,3,C.blue)+r(-8,-10+bodyY,16,1,C.blueDark);
  s+=r(-6,-22+bodyY,12,1,C.blueDark)+r(-8,-21+bodyY,16,9,C.ink)+r(-6,-12+bodyY,12,1,C.blueDark);
  s+=eyes('chatgpt',pose,k,red,-17+bodyY,[-4,3]);
  return s;
}
function gemini(pose,k,red) {
  // A single connected four-point silhouette. Floating belongs to the scene,
  // never to the sprite: no second bob, detached arm, orbiting bar or antenna.
  const halves=[0,1,1,1,2,2,3,3,4,5,7,10,12,10,7,5,4,3,3,2,2,1,1,1,0];
  let s='';
  const stretch=['celebrate','greet','signal'].includes(pose)?pulse[k]===2?1:0:0;
  for(const [i,h0] of halves.entries()) {
    const h=h0+(i===12?stretch:0),y=-26+i;
    s+=r(-h,y,h*2+1,1,C.gem);
    if(h>0)s+=r(-h,y,Math.max(1,h),1,i>17?C.gemDark:C.gemLight);
  }
  const facePose=['happy','greet','celebrate'].includes(pose)?'sit':pose;
  const lookDown=pose==='probe'?(pulse[k]>0?2:1):pose==='inspect'?1:0;
  s+=eyes('gemini',facePose,k,red,-15+lookDown,[-3,2]);
  return s;
}
export function characterMarkup(name,pose,frame,red=false) {
  return `<g data-character="${name}" shape-rendering="crispEdges" transform="translate(${FRAME.pivotX} ${FRAME.pivotY}) scale(4)">${name==='claude'?claude(pose,frame,red):name==='chatgpt'?chatgpt(pose,frame,red):gemini(pose,frame,red)}</g>`;
}
export function frameSVG(name,pose,k,red=false) {
  return `<svg xmlns="http://www.w3.org/2000/svg" width="160" height="144" viewBox="0 0 160 144">${characterMarkup(name,pose,k,red)}</svg>`;
}
