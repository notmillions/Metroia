const el = id => document.getElementById(id);
const fmt = new Intl.NumberFormat('fr-FR', {maximumFractionDigits:0});
const date = m => new Date(m+'-01T12:00:00Z').toLocaleDateString('fr-FR',{month:'short',year:'numeric',timeZone:'UTC'});
const month = s => Number(s.slice(0,4))*12+Number(s.slice(5,7))-1;
let lines, span=36;
function render(){
  const item=lines[el('line').selectedIndex];
  const prior=item.obs.find(([m])=>month(item.obs.at(-1)[0])-month(m)===12);
  const delta=prior && prior[1]>0 ? (item.obs.at(-1)[1]/prior[1]-1)*100 : null;
  el('quality').textContent=delta!==null && Math.abs(delta)>50
    ? 'Rupture à examiner : le dernier mois observé diffère de '+delta.toLocaleString('fr-FR',{maximumFractionDigits:1})+' % du même mois un an plus tôt. Vérifiez la couverture des données avant d’interpréter la projection.'
    : '';
  el('quality').hidden=!el('quality').textContent;
  const obs=item.obs.slice(-span), fc=item.fc;
  const last=obs.at(-1), end=fc.at(-1);
  el('dateA').textContent='Observé · '+date(last[0]);
  el('dateB').textContent='Projeté · '+date(end[0]);
  el('actual').textContent=fmt.format(last[1]);
  el('estimate').textContent=fmt.format(end[1]);
  el('above').textContent=Math.round(item.risk*12/100)+' / 12';
  const all=obs.concat(fc);
  const w=Math.max(280,el('chart').clientWidth), h=w<520?230:280;
  const start=month(obs[0][0]), stop=month(end[0]);
  const max=Math.ceil(Math.max(...all.map(x=>x[1]))/400000)*400000;
  const x=m=>54+(month(m)-start)/(stop-start)*(w-72);
  const y=v=>h-32-v/max*(h-48);
  const cut=(x(last[0])+x(fc[0][0]))/2;
  const svg=el('chart');
  svg.setAttribute('viewBox','0 0 '+w+' '+h);
  let html='<rect x="'+cut+'" width="'+(w-cut)+'" height="'+(h-32)+'" fill="#ffF4e8"/>';
  for(let i=0;i<5;i++){
    const v=i*max/4;
    html+='<path d="M54 '+y(v)+' H'+(w-18)+'" stroke="#dee6ec"/><text x="46" y="'+(y(v)+4)+'" text-anchor="end" fill="#455e74" font-size="11">'+(v?(v/1e6).toLocaleString('fr-FR')+' M':'0')+'</text>';
  }
  for(const i of (w<520?[0,all.length-1]:[0,Math.floor(obs.length/2),obs.length-1,all.length-1])){
    html+='<text x="'+x(all[i][0])+'" y="'+(h-8)+'" text-anchor="'+(i===0?'start':i===all.length-1?'end':'middle')+'" font-size="12" fill="#455e74">'+date(all[i][0])+'</text>';
  }
  for(const [series,color,dash] of [[obs,'#007968',''],[[last,...fc],'#be570c','7 5']]){
    const path=series.map(([m,v],i)=>(i&&month(m)-month(series[i-1][0])===1?'L':'M')+x(m)+' '+y(v)).join(' ');
    html+='<path d="'+path+'" stroke="'+color+'" stroke-width="2.8" stroke-linejoin="round" fill="none" stroke-dasharray="'+dash+'"/>';
    for(const [m,v] of series)html+='<circle cx="'+x(m)+'" cy="'+y(v)+'" r="3" fill="'+color+'"><title>'+date(m)+' · '+fmt.format(v)+'</title></circle>';
  }
  svg.innerHTML=html;
  el('rows').innerHTML=all.map(([m,v],i)=>'<tr><td>'+date(m)+'</td><td>'+fmt.format(v)+'</td><td>'+(i<obs.length?'Observé':'Projeté')+'</td></tr>').join('');
}
fetch('/lignes.json').then(r=>r.json()).then(data=>{
 lines=data.sort((a,b)=>a.name.localeCompare(b.name,'fr',{numeric:true})||a.id.localeCompare(b.id));
 for(const item of lines){
   const label=lines.filter(x=>x.name===item.name).length>1?item.name+' · '+item.id.split(':').pop():item.name;
   el('line').add(new Option('Ligne '+label,item.id));
 }
 el('line').value='line:IDFM:C01384';
 el('line').onchange=render;
 for(const btn of el('period').children)btn.onclick=()=>{
   span=Number(btn.dataset.n);
   for(const b of el('period').children)b.setAttribute('aria-pressed',String(b===btn));
   render();
 };
 window.addEventListener('resize',render);
 render();
}).catch(()=>{el('note').textContent='Chargement impossible. Rechargez la page via un serveur HTTP.'});
