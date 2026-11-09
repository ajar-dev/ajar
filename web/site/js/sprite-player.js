import { catalog,spriteCell,frame } from './animation-catalog.js';
const images=new Map();
export function loadBank(bank='normal') {
  return Promise.all(Object.keys(catalog).map(name=>{
    const src=catalog[name][bank].src;
    if(!images.has(src)) {
      const img=new Image();img.decoding='async';img.src=src;
      const ready=img.decode().then(()=>{
        if(img.naturalWidth!==frame.width*frame.columns||img.naturalHeight!==frame.height*catalog[name][bank].rows)throw new Error('Sprite sheet version mismatch. Reload the page.');
        return img;
      }).catch(error=>{images.delete(src);throw error;});
      images.set(src,ready);
    }
    return images.get(src);
  }));
}
export class SpritePlayer {
  constructor(image,name) { this.image=image;this.name=name;this.key='';this.cell='';this.started=0; }
  draw(bank,pose,now,reduced=false,explicitTime=null) {
    const key=`${bank}/${pose}`;
    if(key!==this.key) {this.key=key;this.started=now;}
    const cell=spriteCell(this.name,bank,pose,explicitTime??now-this.started,reduced);
    if(this.src!==cell.src) {
      this.image.src=cell.src;this.image.style.height=`${cell.rows*100}%`;
      this.src=cell.src;
    }
    const position=`${bank}:${cell.row}:${cell.column}`;
    if(position!==this.cell) {
      this.image.style.transform=`translate3d(${cell.x}%,${cell.y}%,0)`;
      this.image.dataset.frame=String(cell.column);this.cell=position;
    }
    return cell;
  }
}
