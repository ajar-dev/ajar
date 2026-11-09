import { catalog } from './animation-catalog.js';
import { SpritePlayer,loadBank } from './sprite-player.js';
import { AnimationClock } from './animation-clock.js';
const $=id=>document.getElementById(id);
const labels={claude:'Claude',chatgpt:'GPT',gemini:'Gemini'},colors={claude:'#D37A58',chatgpt:'#7E91E8',gemini:'#7299E8'};
const presets={
  play:{label:'Brincadeira',bank:'normal',poses:['sit','sit','idle']},
  greet:{label:'Um cumprimento',bank:'normal',poses:['wave','look','greet']},
  laugh:{label:'Rindo juntos',bank:'normal',poses:['laugh','laugh','happy']},
  check:{label:'Tentando entrar',bank:'red',poses:['knock','push','probe']},
  found:{label:'Chamando os amigos',bank:'red',poses:['signal','inspect','inspect']},
  celebrate:{label:'Comemorando',bank:'red',poses:['celebrate','celebrate','celebrate']},
  blocked:{label:'Sem passagem',bank:'red',poses:['blocked','blocked','puzzled']},
};
const clock=new AnimationClock(),order=Object.keys(presets);let running=!matchMedia('(prefers-reduced-motion:reduce)').matches,auto=true,current='play',speed=1,raf=null,elapsed=0,last=0,segment=0,manualFrame=null,generation=0;
const cards=Object.keys(catalog).map((name,i)=>{
  const card=document.createElement('article');card.className='character';card.dataset.name=name;card.style.setProperty('--color',colors[name]);card.style.setProperty('--seat',name==='claude'?'173px':'191px');
  const title=document.createElement('h2');title.textContent=labels[name];
  const stage=document.createElement('div');stage.className='stage';stage.setAttribute('aria-hidden','true');
  const sprite=document.createElement('div');sprite.className='sprite';const image=new Image();image.alt='';sprite.append(image);const seat=document.createElement('div');seat.className='seat';stage.append(seat,sprite);
  const label=document.createElement('label');label.htmlFor=`pose-${name}`;label.textContent=`Movimento do ${labels[name]}`;
  const select=document.createElement('select');select.className='pose';select.id=label.htmlFor;
  for(const [bank,sheet] of Object.entries(catalog[name])) {
    const group=document.createElement('optgroup');group.label=bank==='normal'?'Brincando':'Testando acesso';
    for(const pose of Object.values(sheet.poses)){const option=document.createElement('option');option.value=`${bank}/${pose.id}`;option.textContent=pose.label;group.append(option);}select.append(group);
  }
  const note=document.createElement('p');note.className='frame-note';
  card.append(title,stage,label,select,note);$('cast').append(card);
  const item={name,card,select,note,sprite,player:new SpritePlayer(image,name),bank:'normal',pose:'idle',start:0};
  select.addEventListener('change',async()=>{
    const token=++generation;
    auto=false;updateButtons(null);const [bank,pose]=select.value.split('/');
    try{await loadBank(bank);if(token!==generation)return;Object.assign(item,{bank,pose,start:elapsed});manualFrame=null;$('scene-label').textContent='Movimentos escolhidos por você';draw();}catch{error();}
  });return item;
});
const controls=[...document.querySelectorAll('button,select')];controls.forEach(control=>control.disabled=true);
function error(){$('load-status').textContent='Não foi possível carregar os desenhos. Recarregue a página para tentar novamente.';}
function updateButtons(selected){document.querySelectorAll('[data-preset]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.preset===selected)));}
async function setPreset(key,automatic=false){
  const token=++generation;
  const preset=presets[key];if(!preset)return;
  try{await loadBank(preset.bank);}catch{error();return;}
  if(token!==generation)return;
  current=key;manualFrame=null;segment=elapsed;
  cards.forEach((item,i)=>Object.assign(item,{bank:preset.bank,pose:preset.poses[i],start:elapsed}));
  $('scene-label').textContent=preset.label;
  if(!automatic)updateButtons(auto?'auto':key);draw();
}
function draw(){
  cards.forEach(item=>{
    const pose=catalog[item.name][item.bank].poses[item.pose]||catalog[item.name][item.bank].poses.inspect;
    const time=manualFrame===null?elapsed-item.start:manualFrame/8*pose.duration+.01;
    const cell=item.player.draw(item.bank,pose.id,elapsed,false,time);
    if(item.name==='gemini'){
      const bob=item.bank==='normal'||pose.id==='fly'?Math.sin((elapsed-item.start)/1000*1.1)*3:0;
      const transform=`translate(-50%,${bob.toFixed(2)}px)`;if(item.sprite.style.transform!==transform)item.sprite.style.transform=transform;
    }
    const selected=`${item.bank}/${pose.id}`;if(item.select.value!==selected)item.select.value=selected;
    const seated=String((item.bank==='normal'&&['sit','sit-blink','look','wave','laugh'].includes(pose.id)&&item.name!=='gemini')||pose.id==='ready'&&item.name!=='gemini');
    if(item.card.dataset.seated!==seated)item.card.dataset.seated=seated;
    const text=pose.frames===1?`${pose.label} · pose base`:`${pose.label} · quadro ${cell.column+1} de ${pose.frames}`;
    if(item.note.textContent!==text)item.note.textContent=text;item.lastColumn=cell.column;
  });
}
function updatePlayback(){$('playback').textContent=running?'Pausar':'Reproduzir';$('playback').setAttribute('aria-pressed',String(running));}
function tick(now){
  raf=null;if(document.hidden||!running)return;
  if(clock.step(now,30)){
    elapsed+=(clock.elapsed-last)*speed;last=clock.elapsed;
    if(auto&&elapsed-segment>4000){segment=elapsed;setPreset(order[(order.indexOf(current)+1)%order.length],true);}
    draw();
  }
  raf=requestAnimationFrame(tick);
}
function start(){if(running&&!document.hidden&&!raf){clock.pause();last=clock.elapsed;raf=requestAnimationFrame(tick);}}
document.querySelectorAll('[data-preset]').forEach(button=>button.addEventListener('click',()=>{auto=button.dataset.preset==='auto';setPreset(auto?'play':button.dataset.preset);}));
$('playback').addEventListener('click',()=>{running=!running;if(running&&manualFrame!==null)cards.forEach(item=>{const p=catalog[item.name][item.bank].poses[item.pose];item.start=elapsed-manualFrame/8*p.duration;});manualFrame=null;updatePlayback();if(running)start();else{cancelAnimationFrame(raf);raf=null;clock.pause();}});
$('step').addEventListener('click',()=>{running=false;auto=false;updateButtons(null);updatePlayback();cancelAnimationFrame(raf);raf=null;manualFrame=manualFrame===null?((cards[0].lastColumn??0)+1)%8:(manualFrame+1)%8;draw();});
$('speed').addEventListener('change',()=>{speed=Number($('speed').value);});
document.addEventListener('visibilitychange',()=>{if(document.hidden){cancelAnimationFrame(raf);raf=null;clock.pause();}else start();});
updatePlayback();
await loadBank('normal').then(()=>setPreset('play')).then(()=>{controls.forEach(control=>control.disabled=false);$('load-status').textContent=running?'Escolha uma cena ou pause para examinar os gestos.':'Prévia pausada. Use Próximo quadro para examinar os gestos.';start();}).catch(error);
