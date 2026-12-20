(()=>{
// Scanner panel v3.9 — a view of the cloud scanner (single source of truth, 2 Dec).
const RAW='https://api.github.com/repos/hansjsolo/Football-Betting-Algorithm/contents/data/';
const ID='v39panel';
if(window.__v3scan&&window.__v3scan.timer)clearInterval(window.__v3scan.timer);
document.querySelectorAll('[id^=v3]').forEach(n=>n.remove());
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function csv(t){const rows=[];let r=[],f='',q=false;for(let i=0;i<t.length;i++){const c=t[i];
 if(q){if(c==='"'){if(t[i+1]==='"'){f+='"';i++}else q=false}else f+=c}
 else if(c==='"')q=true;else if(c===','){r.push(f);f=''}else if(c==='\n'){r.push(f);rows.push(r);r=[];f=''}else if(c!=='\r')f+=c}
 if(f||r.length){r.push(f);rows.push(r)}const h=rows.shift()||[];return rows.filter(x=>x.length>1).map(x=>Object.fromEntries(h.map((k,i)=>[k,x[i]??''])))}
const CDN='https://raw.githubusercontent.com/hansjsolo/Football-Betting-Algorithm/main/data/';const get=async f=>{if(f==='live.json'){try{const a=await fetch(RAW+f+'?t='+Date.now(),{cache:'no-store',headers:{Accept:'application/vnd.github.raw'}});if(a.ok)return a.text()}catch(e){}}const r=await fetch(CDN+f+'?t='+Date.now(),{cache:'no-store'});if(!r.ok)throw new Error(f+' '+r.status);return r.text()};
const outc=r=>{let x=r.result||'';if(x.includes('rest'))x=x.split('·').pop();return x.includes('WIN')?'W':x.includes('LOSS')?'L':x?'V':''};
const COL={A:'#22c55e',B:'#eab308',C:'#f97316',D:'#3b82f6',E:'#9ca3af',F:'#a78bfa',G:'#ec4899'};
const DESC={A:'Back: strong dominance, fav level/behind (−0.5 ≥1.70 / −1 ≥1.85) + HT batterings',B:'Tracked: medium dominance; bet only HT batterings with pre ≤1.25',C:'B+: 55–65′, fav ≥10 shots & SoT lead ≥2 (−0.5 ≥1.70)',D:'Lay test (retired): level, fav <10 shots',E:'Control: weak dominance / no clear favourite. Not a bet: the baseline the other tiers must beat',F:'Paper: battering already at 25–35′',G:'Paper: fav ahead, xG lead ≥1.0, opp xG ≤0.40 (no shots/SoT/pre-match tests)'};
const badge=t=>`<span style="display:inline-block;min-width:16px;text-align:center;border-radius:4px;padding:0 4px;font-weight:700;color:#111;background:${COL[t]||'#666'}">${esc(t)}</span>`;
function status(g){
 const n=g.minute==='HT'?45:+g.minute, ht=g.minute==='HT'||(n>=46&&n<=54), bar=1.70, live=+g.live||0;
 if(g.state==='BATTERING')return ht&&n<=50?['#22c55e','🔨 Battering: next goal / 2H o0.5, else Betfair AH −(lead+0.5) ≥1.70']:['#6b7280','Battering — HT window only'];
 if(n>65)return['#6b7280','Window passed (no bets after 65′)'];
 if(g.tier==='B'&&g.state!=='BATTERING')return['#9ca3af','📊 Tier B: tracking only — bet only if it becomes tier C (B+)'];
 if(g.tier==='D')return['#60a5fa','📉 LAY TEST — paper only, no bet (fav <10 shots)'];
 if(g.tier==='E')return['#9ca3af','📊 Tracking only — control group, no bet'];
 if(g.tier==='F'||g.tier==='G')return['#a78bfa','📊 Tier '+g.tier+' paper test — '+(g.tier==='F'?'early battering 25–35′':'ahead on big xG lead')+', no bet'];
 if(g.state!=='BATTERING'&&+g.live&&+g.live<1.35)return['#6b7280',`🚫 No realistic price — to-win ${g.live}, skip`];
 const win=(n>=25&&n<=35)||(n>=55&&n<=65)||(ht&&(g.tier==='A'||(g.tier==='B'&&live>=bar)));
 if(win&&live>=bar)return['#22c55e',`✅ BET NOW — live ${live} ≥ ${bar.toFixed(2)}${g.tier==='D'?' · tier D: watching only':' · £100 flat'}`];
 if(win)return['#eab308',`👀 WATCH — live ${live||'?'}, wait for ${bar.toFixed(2)} (resting order ok, cancel at 65′)`];
 return['#9ca3af',`⏳ Next window ${n<25?'25′':n<55?(g.tier==='A'?'HT':'55′'):'—'} · live ${live||'?'}`];
}
function summary(log,vb,mb){
 const rows=[];for(const t of 'ABCEFG'){const WIN=t==='D'?'L':'W',p=log.filter(r=>r.tier===t&&'WL'.includes(outc(r))&&outc(r)&&('AB'.includes(t)||r.logged_utc>=('FG'.includes(t)?'2026-12-19T23:40':'2026-12-06T18:40')));
  const v=vb.filter(r=>r.tier===t&&r.result),m=mb.filter(r=>r.tier===t&&r.on_rule==='1');
  if(!p.length&&'CDEFG'.includes(t)){rows.push(`<tr><td colspan=4 style="color:#9ca3af;font-size:10px;padding-top:6px">${badge(t)} ${DESC[t]} — no settled picks yet</td></tr>`);continue}
  const pb=p.filter(r=>r.state!=='BATTERING'&&+r.live_price>=1.35),wb=pb.filter(r=>outc(r)===WIN).length;
  const w=p.filter(r=>outc(r)===WIN).length,vw=v.filter(r=>r.result==='WIN').length,vu=v.reduce((a,r)=>a+(+r.pl_units||0),0);
  const mw=m.filter(r=>+r.pl>0).length,ml=m.filter(r=>+r.pl<0).length,mp=m.reduce((a,r)=>a+(+r.pl||0),0);
  rows.push(`<tr><td colspan=4 style="color:#9ca3af;font-size:10px;padding-top:6px">${badge(t)} ${DESC[t]}</td></tr><tr><td></td><td>${w}/${p.length} <b>${p.length?Math.round(100*w/p.length):0}%</b><div style="color:#9ca3af;font-size:11px">priceable ${wb}/${pb.length}${pb.length?' · '+Math.round(100*wb/pb.length)+'%':''}</div></td><td>${v.length?`${vw}–${v.length-vw} · ${vu>=0?'+':''}${vu.toFixed(1)}u`:'—'}</td><td style="color:${mp>=0?'#22c55e':'#ef4444'}">${m.length?`${mw}–${ml} · £${Math.round(mp).toLocaleString()}`:'—'}</td></tr>`)}
 const off=mb.filter(r=>r.on_rule==='0'),op=off.reduce((a,r)=>a+(+r.pl||0),0);
 return `<table style="width:100%;border-collapse:collapse;font-size:12px"><tr style="color:#9ca3af;text-align:left"><th></th><th>Picks win</th><th>Got ≥1.70*</th><th>Your bets</th></tr>${rows.join('')}</table>
 ${off.length?`<div style="margin-top:4px;color:#ef4444">Off-rule bets: ${off.filter(r=>+r.pl>0).length}–${off.filter(r=>+r.pl<0).length} · £${Math.round(op).toLocaleString()}</div>`:''}
 <div style="color:#6b7280;font-size:10px;margin-top:2px">*cloud saw ≥1.70 in a window (from 2 Dec; misses Betfair fills between scans)</div>`;
}
const box=document.createElement('div');box.id=ID;
box.style.cssText='position:fixed;right:12px;bottom:12px;width:400px;max-height:86vh;overflow:auto;z-index:2147483647;background:#111827;color:#e5e7eb;font:12px/1.35 system-ui,sans-serif;border:1px solid #374151;border-radius:10px;box-shadow:0 8px 30px rgba(0,0,0,.5)';
document.body.appendChild(box);
let min=localStorage.getItem('v39_min')==='1',showRej=false,last=null;
const sec=(t,b)=>`<div style="padding:8px 10px;border-top:1px solid #1f2937"><div style="font-weight:700;color:#9ca3af;text-transform:uppercase;font-size:10px;letter-spacing:.06em;margin-bottom:4px">${t}</div>${b}</div>`;
function render(){
 if(!last){box.innerHTML='<div style="padding:10px">Loading cloud scanner…</div>';return}
 const {lv,log,vb,mb,err}=last, ago=lv?Math.round((Date.now()-Date.parse(lv.ts))/60000):null;
 const head=`<div style="display:flex;align-items:center;gap:8px;padding:8px 10px;background:#0b1220;position:sticky;top:0">
  <b>⚽ Scanner v3.9</b><span style="color:${ago!=null&&ago<=6?'#22c55e':'#ef4444'}">● cloud ${lv?new Date(lv.ts).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})+` (${ago}m ago)`:'—'}</span>
  <span style="color:#6b7280">${lv?'next ~'+new Date(Date.parse(lv.ts)+120000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}):''}</span><span style="flex:1"></span><button data-a="r" title="Fetch the latest cloud scan" style="all:unset;cursor:pointer">↻</button><button data-a="m" style="all:unset;cursor:pointer">${min?'▢':'—'}</button></div>`;
 if(min){box.innerHTML=head;bind();return}
 const B=(lv&&lv.board)||[],q=B.filter(g=>g.tier).sort((a,b)=>'ABDC'.indexOf(a.tier)-'ABDC'.indexOf(b.tier)),rej=B.filter(g=>!g.tier);
 const live=q.length?q.map(g=>{const [c,s]=status(g);return `<div style="padding:5px 0;border-bottom:1px solid #1f2937">
   <div>${badge(g.tier)} <b>${esc(g.minute==='HT'?'HT':g.minute+'′')}</b> ${esc(g.match)} <b>${esc(g.score)}</b> <span style="color:#9ca3af">· score ${esc(g.sc)}</span></div>
   <div style="color:${c};font-weight:600">${esc(s)}</div>
   <div style="color:#d1d5db">▶ ${esc(g.bet)}</div>${g.nobf?'<div style="color:#f59e0b">⚠ Probably not on Betfair — check before relying on it</div>':''}
   <div style="color:#9ca3af">pre ${esc(g.pre)} · sh ${esc(g.sh)} · SoT ${esc(g.sot)}${g.xg?' · xG '+esc(g.xg):' · no xG: check bet365'} · SoT lead ≥2: ${g.sot_gate?'yes':'NO'}</div></div>`}).join('')
  :`<div style="color:#9ca3af">No qualifying games right now (${lv?lv.live:0} live).</div>`;
 const rj=rej.length?`<div style="margin-top:4px"><a data-a="j" style="cursor:pointer;color:#60a5fa">${showRej?'▾':'▸'} ${rej.length} checked in 20–70′, not qualifying</a>${showRej?rej.map(g=>`<div style="color:#9ca3af;padding:2px 0">${esc(g.minute)}′ ${esc(g.match)} ${esc(g.score)} — ${esc(g.reason)}</div>`).join(''):''}</div>`:'';
 const today=new Date().toISOString().slice(0,10), tl=log.filter(r=>(r.logged_utc||'').startsWith(today)).reverse();
 const tod=tl.length?tl.map(r=>{const o=(r.tier==='D'&&r.logged_utc>='2026-12-06T18:40'?({W:'L',L:'W'}[outc(r)]||outc(r)):outc(r));return `<div style="padding:2px 0">${badge(r.tier)} ${esc(r.minute)}′ ${esc(r.match)} ${esc(r.score_at_log)} @${esc(r.live_price)} → ${o?`${esc(r.final)} <b style="color:${o==='W'?'#22c55e':o==='L'?'#ef4444':'#9ca3af'}">${(r.tier==='D'&&r.logged_utc>='2026-12-06T18:40'?'LAY ':'')+(o==='W'?'WON':o==='L'?'LOST':'VOID')}</b>`:'<span style="color:#eab308">open</span>'}</div>`}).join(''):'<div style="color:#9ca3af">None yet today.</div>';
 box.innerHTML=head+(err?`<div style="padding:6px 10px;color:#ef4444">${esc(err)}</div>`:'')+sec('Live now',live+rj)+sec('Tier record',summary(log,vb,mb))+sec(`Today's picks (${tl.length})`,tod)
  +sec('Tests running','<div style="color:#9ca3af">−1 only if ≥1.70 at 25–35′/HT · A = back · B = tracked (HT batterings bet) · C = B+ (55–65′, fav ≥10 shots, SoT lead ≥2) back · D = lay test, paper · E = tracked · Stake £100 flat on A/B −0.5 and HT batterings (AH only, ≥1.70) until 100 bets · 🚫 = to-win <1.35, skip · C tracked only (control group) · one entry per game per score</div>');
 bind();
}
function bind(){box.querySelectorAll('[data-a]').forEach(b=>b.onclick=()=>{const a=b.dataset.a;
 if(a==='r')refresh();if(a==='m'){min=!min;localStorage.setItem('v39_min',min?'1':'0');render()}if(a==='j'){showRej=!showRej;render()}})}
async function refresh(){try{const [l,t,v,m]=await Promise.all([get('live.json').then(JSON.parse).catch(()=>null),get('tracker_log.csv').then(csv),get('virtual_bets.csv').then(csv).catch(()=>[]),get('my_bets.csv').then(csv).catch(()=>[])]);
 last={lv:l,log:t,vb:v,mb:m,err:l?'':'Cloud live board not published yet (starts with the next cloud loop).'}}catch(e){last={...(last||{lv:null,log:[],vb:[],mb:[]}),err:'Fetch failed: '+e.message}}render()}
render();refresh();
window.__v3scan={refresh,scan:refresh,timer:setInterval(refresh,75000),get last(){return last},version:'3.9'};
})();
