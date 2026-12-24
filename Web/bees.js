
'use strict';
// 40 × 36 original sprites. Each row is made of integer spans so the shared
// window, timeline and Dock artwork can be scaled without smoothing the pixels.
const honeyInk = {
 k:'#38202a', m:'#5b3340', n:'#824443', l:'#99573a',
 g:'#ffcd36', y:'#ffdc53', a:'#ffa526', o:'#ef7b25', h:'#fff595',w:'#fffefa',
 b:'#ff8285',r:'#e25262', i:'#532f3e',
 d:'#50415b', f:'#92cce0',t:'#c6f4fb',s:'#f3fdff',
 p:'#8262e0',v:'#c39bff',u:'#5e419a',
 j:'#2e996a',q:'#89de6b',e:'#bdfe85',z:'#157368',
 c:'#fb6b47',x:'#ffad68',C:'#378bf6',B:'#204994',S:'#87edff'
};
function beePixels(style, raised=false, expression='') {
 const cells=Array.from({length:36},()=>Array(40).fill(' '));
 const rect=(x,y,w,h,c)=>{for(let j=y;j<y+h;j++)if(cells[j])for(let i=Math.max(x,0);i<Math.min(40,x+w);i++)cells[j][i]=c};
 const stamp=(x,y,art)=>art.forEach((line,v)=>[...line].forEach((c,u)=>{if(c!=='.')rect(x+u,y+v,1,1,c)}));
 // Wings, stinger and boots sit behind the body.
 if(!raised){
  stamp(19,2,[
   '...dddddd','..dsssssdd','.dswwwssstd','.dswwsttttd','dsswtttttfd','dsttttttffd','dttttttffdd','.dtttfffdd','.dfffffdd','..ddddd'
  ]);
  stamp(26,6,[
   '....ddddddd','..ddsssssssdd','.dswwwssstttd','dswwsssttttfd','dssttttttfffd','dtttttttfffd','dtttttfffdd','dfffffddd','ddddd'
  ]);
 } else {
  stamp(19,0,[
   '...ddddd','..dsssssd','.dswwwstd','.dswssttd','dsswstttd','dssstttfd','dsttttffd','dttttffd','.dttfffd','.dffffd','..dffd','...ddd'
  ]);
  stamp(24,2,[
   '......ddddd','....ddsssssd','...dswwwsssd','..dswwsssttd','.dswsstttttd','dssstttttffd','dsttttttffd','dtttttfffdd','dtffffffdd','dfffffdd','dddddd'
  ]);
 }
 stamp(33,18,['.kkk','kkkkkk','kmmmkk','kkmkk','kkkk','kk']);
 stamp(9,30,['kkkkk.......kkkkk','knnkk.......kmnnk','kmmkk.......kmmkk','kmmkk.......kmmkk','.kkk.........kkk']);
 // Rounded abdomen. Both bands curve around the belly.
 const rows=[
  [12,23],[9,26],[8,28],[6,29],[5,30],[5,31],[4,32],[4,32],
  [3,33],[3,33],[3,34],[3,34],[3,34],[3,34],[3,34],[4,33],
  [4,33],[5,32],[5,32],[6,31],[7,30],[8,29],[9,27],[11,25],[14,22]
 ];
 const arc=[-5,-4,-3,-2,-1,-1,0,0,1,1,1,1,1,1,1,1,1,0,0,-1,-1,-2,-3,-4,-5];
 for(let v=0;v<rows.length;v++){
   const [lo,hi]=rows[v], y=9+v, prev=rows[v-1], next=rows[v+1];
   for(let x=lo;x<=hi;x++){
     const outline=!prev||!next||x===lo||x===hi||x<prev[0]||x>prev[1]||x<next[0]||x>next[1];
     const stripe=x-arc[v], black=(stripe>=21&&stripe<=25)||(stripe>=31);
     const depth=Math.max(v,23-(x-lo)*2);
     let col=black?(v<4?'n':v<18?'m':'k'):(v<4?'y':'g');
     if(!black&&depth>=18) col=depth>=22?'o':(depth>=20?'a':'g');
     if(!black&&v>=5&&v<18&&x<21)col='y';
     if(!black&&stripe===26&&v>4)col='a';
     if(black&&stripe===21)col='k';
     if(outline)col='k';
     rect(x,y,1,1,col);
   }
 }
 stamp(5,11,['.....hhhhhh','...hhhhh','..hhh','.hh','hh','h']);
 stamp(22,12,['nn','..n','..nn','...n']);
 // Soft cheeks and a smiling mouth.
 rect(4,23,4,2,'b');rect(17,23,4,2,'b');rect(5,23,2,1,'x');rect(18,23,2,1,'x');
 if(expression==='sleep'){
   stamp(6,19,['....k......k','k..kk......kk..k','.kkk........kkk']);
 }else{
   for (const x of [6,16]) {
     stamp(x,17,['.kk.','kkkk','kwkk','kkkk','kkkk','.kk.']);
   }
 }
 if(expression==='waiting')stamp(11,23,['.kk.','kxxk','.kk.']);
 else stamp(10,22,['k...k','kkkkk','.krk.','..k..']);
 // Little feelers.
 stamp(3,4,['.kkk','knnk','kkkk','...kk','....kk','.....k','.....k','.....k']);
 stamp(14,3,['...kkk','..knnk','..kkkk','..kk','.kk','kk','kk']);
 switch(style){
 case -1:
   stamp(6,0,[
    '.......kk','......kyyk','kk....kyyk....kk','kyk..kyhhyk..kyk','khykkgygggykkghk',
    '.kyygghhhhhggyk.','.kyggggccggggyk.','.kagggcrrcgggak.','..kaaggccggaak..','..kyyyyyyyyyyk..','..kkkkkkkkkkkk..'
   ]);break;
 case 0:
   stamp(12,3,[
    '.kkk.....kkk','kvvvk...kvvvk','kvhvvkkkvvhvk','kvvpkuvukpvvk','kvppkpppkppvk','kuupkuvvkpuuk',
    '.kpppkkkpppk','.kkku...ukkk'
   ]);break;
 case 1:
   stamp(9,0,[
    '..........kkk','........kkqqqk','.kkkk..kkeqqqk','keeeqkkkqqjjk','kqqqqjkqqjjk',
    '.kjqqqkjjkk','..kkjjjkk','....kkjk','......kk','......kk'
   ]);break;
 case 2:
   stamp(11,3,[
    '....kkk','...kxxxk','.kkkxxckkk','kxxccccccxk','kxcccggccck','kcccgwhgcck',
    '.kcccgggcck.','.kkcccccckk','..kxckccxk','..kcckkcck','...kk..kk'
   ]);break;
 case 3:
   stamp(8,2,['....kkkkk','..kkvvvvvkk','.kvhvvvpvppk','kvhvvvpppppk','kvvvppppuppk','kpppppuuuukk','kpppuuuuuukk','kkkkkkkkkkkk']);break;
 case 4:
   stamp(6,2,['......kkk','....kkSSSkk','...kSSSCCCCk','..kSSCCCCCCCk','..kCCCCCwBCCk','.kkkkCCCCCCCk','kSSCCCCCCCBBk','kkkkkkkkkkkk']);break;
 default:
   stamp(12,2,['.kkk..kkk','kbbbkkrbbk','kbhbbrrbbk','kbbrrrrrrk','.krrrrrrk','..krrrrk','...krrk','....kk']);
 }
 return cells.map(row=>row.join(''));
}
const beeCache=new Map();
function beeFrame(style,raised,expression){
 const key=style+':'+raised+':'+expression;
 if(!beeCache.has(key)){
   const paint={};
   for(const [y,line] of beePixels(style,raised,expression).entries()){
     let i=0;
     while(i<40){
       let c=line[i], x=i++;
       while(i<40&&line[i]===c)i++;
       if(c===' ')continue;
       paint[c]=(paint[c]||'')+`M${x} ${y}h${i-x}v1H${x}Z`;
     }
   }
   beeCache.set(key,Object.keys(paint).map(c=>`<path fill="${honeyInk[c]}" d="${paint[c]}"/>`).join(''));
 }
 return beeCache.get(key);
}
// Many event rows share the same pixel art. Let WebKit reuse the original
// paths so an incoming token never reparses the whole sprite hundreds of times.
function frameReference(style,raised,expr) {
 const id='honey-'+(style+1)+'-'+(raised?'up':'down')+'-'+(expr||'normal');
 if(!document.getElementById(id)){
   const atlas=document.getElementById('beeFrames');
   atlas.insertAdjacentHTML('beforeend',`<g id="${id}">${beeFrame(style,raised,expr)}</g>`);
 }
 return `<use href="#${id}"/>`;
}
function bee(index, status='') {
 const style=index<0?-1:index%6;
 const moving=status==='running';
 const expr=status==='waiting'?'waiting':(['stopped','sleep'].includes(status)?'sleep':'');
 const down=frameReference(style,false,expr);
 // A second reference to the shared sprite opens the eyes on interaction.
 // Only sleeping canvas characters need it. The agent state never changes.
 const alternate=moving?`<g class="up">${frameReference(style,true,expr)}</g>`:
   status==='sleep'?`<g class="awake" display="none">${frameReference(style,false,'')}</g>`:'';
 return `<svg class="bee${moving?' flying':''}" viewBox="0 0 40 36" shape-rendering="crispEdges" aria-hidden="true"><g class="down">${down}</g>${alternate}</svg>`;
}
if(typeof module!=='undefined')module.exports={beePixels,honeyInk};

