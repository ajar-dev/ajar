import { atlasVersions } from './atlas-versions.js';
export const frame = Object.freeze({ width:160,height:144,pivotX:80,pivotY:126,columns:8 });
const base = [
  ['idle','Parado',1200],['blink','Piscando',1200],['sit','Gangorra',1200],
  ['laugh','Rindo',1100],['wave','Acenando',1400],['look','Olhando para o amigo',1400],['sit-blink','Piscando na gangorra',1200],
];
const threat = [
  ['idle','Vigilante',1600],
  ['blink','Piscando depois da tentativa',1400],
  ['ready','Pausa na brincadeira',1200],['alert','Preparando a tentativa',1000],['walk','Passos curtos',900],
  ['signal','Chamando os amigos',1300],['celebrate','Comemorando juntos',1300],
  ['puzzled','Pensando no próximo passo',1500],['blocked','Parou na barreira',1600],
  ['enter','Entrando',1100],
];
const definitions = {
  claude:{normal:base,red:[...threat,['knock','Batendo na porta',1200],['handle','Testando a maçaneta',1400],['push','Empurrando a porta',1500],['climb','Subindo para acompanhar',1200]]},
  chatgpt:{normal:base,red:[...threat,['climb','Subindo a escada',1200],['inspect','Olhando a janela',1600],['push','Puxando a janela',1500]]},
  gemini:{normal:[['idle','Flutuando',1400],['blink','Piscando',1200],['greet','Cumprimentando',1400],['happy','Divertindo-se',1400],['look','Acompanhando os amigos',1600],['think','Curioso',1800]],red:[...threat,['fly','Voando até o telhado',1400],['inspect','Espiando a abertura',1700],['probe','Tentando pelo telhado',1500]]},
};
export const catalog = Object.fromEntries(Object.entries(definitions).map(([name,banks])=>[name,Object.fromEntries(Object.entries(banks).map(([bank,list])=>[bank,{
  src:`assets/actors/atlas/${name}-${bank}.webp?v=${atlasVersions[`${name}-${bank}`]}`,rows:list.length,
  poses:Object.fromEntries(list.map(([id,label,duration],row)=>[id,{id,label,duration,row,frames:['idle','ready'].includes(id)||(name==='gemini'&&['happy','fly','walk','enter','alert'].includes(id))?1:8}]))
}]))]));
export function spriteCell(name,bank,pose,time=0,reduced=false) {
  const sheet=catalog[name][bank], animation=sheet.poses[pose]||sheet.poses.idle||sheet.poses.alert;
  const column=reduced?0:Math.floor(Math.max(0,time)%animation.duration/animation.duration*animation.frames);
  return { column,row:animation.row,pose:animation.id,src:sheet.src,rows:sheet.rows,
    x:-column*100/frame.columns,y:-animation.row*100/sheet.rows };
}
