const { chromium } = require('playwright');
function auditFn(){
  function parse(c){const m=c.match(/rgba?\(([^)]+)\)/);if(!m)return null;const a=m[1].split(',').map(x=>parseFloat(x));return {r:a[0],g:a[1],b:a[2],a:a.length>3?a[3]:1}}
  function over(fg,bg){const a=fg.a;return {r:fg.r*a+bg.r*(1-a),g:fg.g*a+bg.g*(1-a),b:fg.b*a+bg.b*(1-a),a:1}}
  function lum(c){const f=v=>{v/=255;return v<=0.03928?v/12.92:Math.pow((v+0.055)/1.055,2.4)};return 0.2126*f(c.r)+0.7152*f(c.g)+0.0722*f(c.b)}
  function bgOf(el){let n=el,acc=null;while(n&&n.nodeType===1){const c=parse(getComputedStyle(n).backgroundColor);if(c&&c.a>0){acc=acc?over(acc,c):c;if(acc.a>=1)return acc;}n=n.parentElement}return acc||{r:20,g:24,b:21,a:1}}
  const out=[];
  const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
  while(walker.nextNode()){
    const t=walker.currentNode; const s=(t.nodeValue||'').trim(); if(!s) continue;
    const el=t.parentElement; if(!el) continue;
    const cs=getComputedStyle(el); if(cs.visibility==='hidden'||cs.display==='none'||parseFloat(cs.opacity)<0.2) continue;
    const rct=el.getBoundingClientRect(); if(rct.width<2||rct.height<2) continue;
    if(el.closest('.sr-only,[aria-hidden="true"]')) continue;
    const fgc=parse(cs.color); if(!fgc) continue;
    const bg=bgOf(el); const fg=over(fgc,bg);
    const L1=lum(fg),L2=lum(bg); const ratio=(Math.max(L1,L2)+0.05)/(Math.min(L1,L2)+0.05);
    const size=parseFloat(cs.fontSize), bold=parseInt(cs.fontWeight)>=600;
    const need=(size>=24||(size>=18.66&&bold))?3:4.5;
    if(ratio<need-0.05) out.push({t:s.slice(0,26),r:+ratio.toFixed(2),need,size,cls:(el.className||'').toString().slice(0,34)});
  }
  return out;
}
(async()=>{
  const b = await chromium.launch({channel:'msedge'});
  const ctx = await b.newContext({viewport:{width:1280,height:900},deviceScaleFactor:1});
  await ctx.addInitScript(()=>{try{localStorage.setItem('xs_theme','"dark"')}catch(e){}});
  const cases = [
    ['home','#/',null],['todo','#/todo',null],['ask','#/ask',null],
    ['calendar','#/calendar',null],['weekly','#/weekly',null],['me','#/me',null],
    ['about','#/about',null],['detail570','#/n/570',null],['detail289','#/n/289',null],
    ['search','#/search?q=%E5%9B%BE%E4%B9%A6%E9%A6%86',null],
    ['search-none','#/search?q=zzzzqqq',null],['ask-refused','#/ask','refuse']
  ];
  const bad=[];
  for (const [name,hash,act] of cases){
    const p = await ctx.newPage();
    await p.goto('http://127.0.0.1:8765/'+hash,{waitUntil:'domcontentloaded',timeout:45000});
    await p.waitForTimeout(1100);
    if (name==='ask' || name==='ask-refused'){
      await p.fill('#askInput', name==='ask-refused' ? '的' : '奖学金什么时候截止');
      await p.click('#askForm button[type=submit]');
      await p.waitForTimeout(1400);
    }
    const res = await p.evaluate(auditFn);
    const uniq=[...new Map(res.map(x=>[x.t+'|'+x.cls,x])).values()].sort((a,b)=>a.r-b.r);
    bad.push({name, total:uniq.length, worst:uniq.slice(0,5)});
    if(['ask','me','weekly'].includes(name)) await p.screenshot({path:'shots/dark2_'+name+'.png'});
    await p.close();
  }
  // offline states
  const p = await ctx.newPage();
  await p.goto('http://127.0.0.1:8765/',{waitUntil:'domcontentloaded'});
  await p.waitForTimeout(3500);
  await ctx.setOffline(true);
  for (const [name,hash] of [['off-home','#/'],['off-detail','#/n/289'],['off-todo','#/todo'],['off-me','#/me'],['off-ask','#/ask']]){
    await p.evaluate(h=>{location.hash=h},hash);
    await p.waitForTimeout(800);
    const res = await p.evaluate(auditFn);
    const uniq=[...new Map(res.map(x=>[x.t+'|'+x.cls,x])).values()].sort((a,b)=>a.r-b.r);
    bad.push({name, total:uniq.length, worst:uniq.slice(0,5)});
  }
  await p.screenshot({path:'shots/dark2_offline.png'});
  await p.close();
  console.log(JSON.stringify(bad,null,1));
  await b.close();
})();