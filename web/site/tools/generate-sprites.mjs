import { mkdir,writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { resolve,dirname,join } from 'node:path';
import { catalog,frame } from '../js/animation-catalog.js';
import { characterMarkup,frameSVG } from './character-art.mjs';
const require=createRequire(import.meta.url);
const renderer=process.argv.indexOf('--renderer');
const {Resvg}=require(renderer>=0?resolve(process.argv[renderer+1]):'@resvg/resvg-js');
const outputFlag=process.argv.indexOf('--output');
const site=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const output=outputFlag>=0?resolve(process.argv[outputFlag+1]):join(site,'.sprite-build');
await mkdir(output,{recursive:true});
const masters=join(site,'assets/actors/masters');await mkdir(masters,{recursive:true});
const inventory=[];
for(const [name,banks] of Object.entries(catalog)) for(const [bank,sheet] of Object.entries(banks)) {
  let content='';
  for(const pose of Object.values(sheet.poses)) for(let k=0;k<8;k++) {
    content+=`<g transform="translate(${k*frame.width} ${pose.row*frame.height})">${characterMarkup(name,pose.id,k,bank==='red')}</g>`;
    if(k===0)await writeFile(join(masters,`${name}-${bank}-${pose.id}.svg`),frameSVG(name,pose.id,k,bank==='red'));
  }
  const svg=`<svg xmlns="http://www.w3.org/2000/svg" width="${frame.width*8}" height="${frame.height*sheet.rows}">${content}</svg>`;
  await writeFile(join(output,`${name}-${bank}.png`),new Resvg(svg,{font:{loadSystemFonts:false}}).render().asPng());
  inventory.push({name,bank,rows:sheet.rows,frames:sheet.rows*8,width:frame.width*8,height:frame.height*sheet.rows});
}
await writeFile(join(output,'inventory.json'),JSON.stringify(inventory,null,2)+'\n');
console.log(`Rendered ${inventory.reduce((n,s)=>n+s.frames,0)} cels in ${inventory.length} atlases to ${output}`);
