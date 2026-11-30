const $=s=>document.querySelector(s);let O=[],F={};
const q=new URLSearchParams(location.search).get('today');const today=/^\d{4}-\d{2}-\d{2}$/.test(q||'')?q:new Date().toLocaleDateString('en-CA',{timeZone:'Africa/Cairo'});const live=x=>x.valid_to>=today;
let IM={};Promise.all([fetch('data/offers.json').then(r=>r.json()),fetch('data/flyers.json').then(r=>r.json()),fetch('data/images.json').then(r=>r.json()).catch(()=>({}))]).then(([o,f,im])=>{O=o.offers;F=f;IM=im;
 $('#note').textContent=o.note||'';updated();$('#note').hidden=!o.note;
 F.categories.forEach(c=>$('#cat').add(new Option(c.name_ar,c.id)));F.stores.forEach(s=>$('#store').add(new Option(s.name_ar,s.id)));
 if(F.fb_url){const b=$('#fb');b.href=F.fb_url;b.hidden=false}if(F.channel_url){const a=$('#follow');a.href=F.channel_url;a.hidden=false}
 ['cat','store','sort'].forEach(i=>$('#'+i).onchange=render);render();chains();});
const sn=id=>(F.stores.find(s=>s.id===id)||{}).name_ar||id;
const dis=x=>+x.old_price>+x.price&&x.discount_pct>0;const card=x=>`<div class="card hasimg">${IM[x.id]?`<div class="ph"><img loading="lazy" src="${IM[x.id]}" alt="${x.name_ar}"></div>`:`<div class="ph nophoto" aria-hidden="true"><svg viewBox="0 0 24 24" width="46" height="46" fill="none" stroke="#9db8a6" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4h2l2.4 11h10.2L20 7H6.2"/><circle cx="9" cy="19" r="1.4"/><circle cx="17" cy="19" r="1.4"/></svg></div>`}${dis(x)?`<span class="badge">-${x.discount_pct}%</span>`:''}<h3>${x.name_ar}</h3><div class="pr">${(+x.price).toFixed(2)} ج${dis(x)?`<span class="old">${(+x.old_price).toFixed(2)}</span>`:''}</div><div class="meta">${sn(x.store)} · حتى ${x.valid_to}${x.note?' · '+x.note:''}</div></div>`;
function render(){let l=O.filter(x=>live(x)&&(!$('#cat').value||x.category===$('#cat').value)&&(!$('#store').value||x.store===$('#store').value));
 const k=$('#sort').value;l.sort((a,b)=>k==='price'?a.price-b.price:k==='save'?(b.old_price-b.price)-(a.old_price-a.price):b.discount_pct-a.discount_pct);
 const ids=F.categories.map(c=>c.id);const rest=l.filter(x=>!ids.includes(x.category));
 const secs=F.categories.map(c=>({n:c.name_ar,l:l.filter(x=>x.category===c.id)})).concat(rest.length?[{n:'أخرى',l:rest}]:[]).filter(s=>s.l.length);
 $('#grid').innerHTML=secs.map(s=>`<section class="cat"><h2>${s.n} <span class="cnt">${s.l.length}</span></h2><div class="grid">${s.l.map(card).join('')}</div></section>`).join('')||'<p>لا توجد عروض سارية الآن.</p>';}
function chains(){$('#chains').innerHTML=F.stores.map(s=>`<span class="chip" data-s="${s.id}">${s.name_ar}</span>`).join('');
 document.querySelectorAll('.chip').forEach(c=>c.onclick=()=>{document.querySelectorAll('.chip').forEach(x=>x.classList.remove('on'));c.classList.add('on');
 const l=F.flyers.filter(f=>f.store===c.dataset.s).sort((a,b)=>live(b)-live(a)||b.valid_from.localeCompare(a.valid_from));$('#flyerlist').innerHTML=l.map(f=>`<h3 class="${live(f)?'':'exp'}">${f.title} (${f.valid_from} – ${f.valid_to})${live(f)?'':' <span class="badge">انتهت</span>'}</h3><div class="pages ${live(f)?'':'exp'}">${f.pages.map(p=>`<img loading="lazy" src="${p}">`).join('')}</div>`).join('')||'<p>لا توجد مجلات حالية.</p>';});
 (document.querySelector('.chip[data-s="'+((F.flyers[0]||{}).store)+'"]')||document.querySelector('.chip')).click();}
document.querySelectorAll('nav a').forEach(a=>a.onclick=e=>{e.preventDefault();document.querySelectorAll('nav a').forEach(x=>x.classList.remove('on'));a.classList.add('on');$('#best').hidden=a.dataset.t!=='best';$('#flyers').hidden=a.dataset.t!=='flyers';});

function updated(){const l=F.flyers.filter(live);const src=l.length?l:F.flyers;const d=src.map(f=>f.valid_from).sort().pop();
 $('#upd').textContent=d?'آخر تحديث: '+new Date(d+'T12:00:00').toLocaleDateString('ar-EG',{day:'numeric',month:'long',year:'numeric'}):'';}
