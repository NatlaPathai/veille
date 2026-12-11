document.querySelector('[data-space-switch]')?.addEventListener('change', e => { location.href = e.target.value; });
const collectionPanel=document.querySelector('[data-collection-progress]');
if(collectionPanel){
  const bar=collectionPanel.querySelector('[data-progress-bar]');
  const message=collectionPanel.querySelector('[data-progress-message]');
  const error=collectionPanel.querySelector('[data-progress-error]');
  const launch=document.querySelector('[data-collection-launch]');
  const statusNames={queued:'En attente',running:'En cours',done:'Terminé',failed:'À vérifier'};
  const integer=value=>Number.isFinite(Number(value))?Math.max(0,Math.floor(Number(value))):0;
  let interval=2500;
  const poll=async()=>{
    try{
      const response=await fetch(collectionPanel.dataset.url,{cache:'no-store',headers:{'Accept':'application/json'},signal:AbortSignal.timeout(8000)});
      if(!response.ok || response.redirected)throw Error();
      const {job}=await response.json();
      error.hidden=true;
      const active=job && ['queued','running'].includes(job.status);
      launch.disabled=Boolean(active);
      launch.textContent=active?'Veille en cours':'↻ Lancer la veille';
      interval=active?2000:8000;
      if(!job){collectionPanel.hidden=true;return;}
      collectionPanel.hidden=false;
      const p=job.progress || {};
      const hasCounters=Boolean(p.stage);
      collectionPanel.querySelector('[data-progress-metrics]').hidden=!hasCounters;
      message.textContent=job.status==='queued'?'Lecture en attente de démarrage…':
        job.status==='failed'?'Collecte interrompue : '+job.detail:
        job.status==='done'?(p.warnings?'Collecte terminée avec des points à vérifier. ':'Collecte terminée. ')+job.detail:
        p.message || 'Démarrage de la collecte…';
      if(hasCounters){
        for(const name of ['examined','retained','added'])collectionPanel.querySelector(`[data-count=${name}]`).textContent=integer(p[name]);
        collectionPanel.querySelector('[data-count=total]').textContent=p.total===null?'—':integer(p.total);
        let percent=null;
        if(p.total!==null){
          const total=integer(p.total);
          percent=total?Math.min(100,Math.floor((integer(p.examined)+integer(p.skipped))*100/total)):(job.status==='done'?100:0);
          if(active)percent=Math.min(99,percent);
        }
        if(percent===null){bar.removeAttribute('value');}else{bar.value=percent;}
        collectionPanel.querySelector('[data-progress-percent]').textContent=percent===null?'Comptage des articles…':percent+' %';
      }
      const row=document.querySelector(`[data-job-id="${job.id}"]`);
      if(row){
        row.querySelector('[data-job-status]').textContent=statusNames[job.status] || job.status;
        row.querySelector('[data-job-detail]').textContent=job.detail || 'En attente…';
      }
    }catch(e){
      collectionPanel.hidden=false;error.hidden=false;
      error.textContent='Suivi momentanément indisponible. Nouvelle tentative automatique…';
      interval=5000;
    }finally{setTimeout(poll,document.hidden?Math.max(interval,10000):interval);}
  };
  poll();
}
const frequency=document.querySelector('[name=frequency]');
if(frequency){
  const update=()=>{
    const mode=frequency.value;
    const visibility={collection_time:['daily','weekly'].includes(mode),weekday:mode==='weekly',interval:mode==='hours',cron:mode==='custom'};
    Object.entries(visibility).forEach(([name,show])=>{const field=document.querySelector(`[name=${name}]`);if(field?.closest('p'))field.closest('p').hidden=!show;});
  };
  frequency.addEventListener('change',update);update();
}
const selectionWrites = new Set();
document.querySelectorAll('.selection-form').forEach(form => {
  const box = form.querySelector('[type=checkbox]');
  box.addEventListener('change', async () => {
    box.disabled = true;
    let finishWrite;
    const write = new Promise(resolve=>{finishWrite=resolve;});
    selectionWrites.add(write);
    const data = new FormData(form); data.set('selected', box.checked ? '1' : '0');
    try {
      const r = await fetch(form.action, {method:'POST',body:data,headers:{'X-Requested-With':'fetch'}});
      if (!r.ok) throw Error('La sélection n’a pas été enregistrée. Rechargez la page.');
      const result = await r.json();
      document.querySelectorAll('[data-selection-count]').forEach(el => {el.textContent=result.count;});
      document.querySelectorAll('[data-newsletter-count]').forEach(el => {el.textContent=result.newsletter_count;});
      document.querySelectorAll('[data-newsletter-create] button').forEach(el=>{el.disabled=!result.newsletter_count;});
      form.closest('.article-card').classList.toggle('selected',box.checked);
    } catch(e) { box.checked=!box.checked; alert(e.message); }
    finally {box.disabled=false;selectionWrites.delete(write);finishWrite();}
  });
});
document.querySelectorAll('.selection-bar>a').forEach(link=>link.addEventListener('click',async e=>{
  if(!selectionWrites.size)return;
  e.preventDefault();await Promise.all([...selectionWrites]);location.assign(link.href);
}));
document.querySelectorAll('[data-group-check]').forEach(box => box.addEventListener('change', () => {
  box.closest('fieldset').querySelectorAll('[name=recipients]').forEach(el=>{el.checked=box.checked;});
  box.closest('form').dispatchEvent(new Event('change',{bubbles:true}));
}));
const auto = document.querySelector('.autosave-form');
let saving = Promise.resolve(), timer, dirty = false, conflict = false;
if (auto) {
  const state=auto.querySelector('.save-state');
  const save=()=> {
    if (!dirty || conflict || !auto.reportValidity()) return saving;
    dirty=false;
    saving=saving.then(async()=>{
      state.textContent='Enregistrement…';
      try {
        const r=await fetch(auto.action || location.href,{method:'POST',body:new FormData(auto),headers:{'X-Requested-With':'fetch'}});
        const data=await r.json();
        if(!r.ok) { if(r.status===409) conflict=true; throw Error(data.error || 'Enregistrement impossible.'); }
        auto.querySelector('[name=version]').value=data.version;
        document.querySelectorAll('[name=letter_version]').forEach(input=>{input.value=data.version;});
        state.textContent='Brouillon enregistré';
      } catch(e) {dirty=true; state.textContent=e.message; state.classList.add('error');}
    });
    return saving;
  };
  auto.addEventListener('input',()=>{dirty=true;state.textContent='Modifications non enregistrées';clearTimeout(timer);timer=setTimeout(save,1000);});
  auto.addEventListener('change',()=>{dirty=true;clearTimeout(timer);timer=setTimeout(save,400);});
  auto.addEventListener('submit',e=>{e.preventDefault();dirty=true;save();});
  window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue='';}});
  window.saveNewsletter = save;
  window.newsletterUnsaved = () => dirty || conflict;
}
document.querySelectorAll('.item-form').forEach(form=>form.addEventListener('input',()=>{form.dataset.dirty='1';}));
window.addEventListener('beforeunload',e=>{if(document.querySelector('.item-form[data-dirty]')){e.preventDefault();e.returnValue='';}});
document.querySelectorAll('form:not(.autosave-form):not(.selection-form)').forEach(form=>{
  form.addEventListener('submit',async e=>{
    e.preventDefault();
    const button=e.submitter;
    if(selectionWrites.size)await Promise.all([...selectionWrites]);
    if(window.saveNewsletter){
      clearTimeout(timer);await window.saveNewsletter();
      if(window.newsletterUnsaved()){alert('Enregistrez ou rechargez le brouillon avant de continuer.');return;}
    }
    const warning=button?.dataset.confirm || form.dataset.confirmForm;
    if(warning && !confirm(warning))return;
    const otherChanges=[...document.querySelectorAll('.item-form[data-dirty]')].some(f=>f!==form);
    if(otherChanges && !confirm('Des résumés ont des corrections non enregistrées. Continuer et perdre ces corrections ?'))return;
    document.querySelectorAll('.item-form[data-dirty]').forEach(f=>delete f.dataset.dirty);
    if(button?.name){const field=document.createElement('input');field.type='hidden';field.name=button.name;field.value=button.value;form.appendChild(field);}
    HTMLFormElement.prototype.submit.call(form);
  });
});

const sourceKind=document.querySelector('[name=kind]');
if(sourceKind){
  const updateSource=()=>{
    const kind=sourceKind.value;
    for(const name of ['link_selector','path_prefix','max_pages','content_selector']){
      const field=document.querySelector(`[name=${name}]`);
      const wrapper=field?.closest('.form-field') || field?.closest('p');
      if(wrapper)wrapper.hidden=kind==='rss' || (kind==='page' && name!=='content_selector');
    }
    const advanced=document.querySelector('[data-source-advanced]');
    if(advanced)advanced.hidden=kind==='rss';
  };
  sourceKind.addEventListener('change',updateSource);updateSource();
  document.querySelector('[data-source-form]')?.addEventListener('input',()=>{
    const warning=document.querySelector('[data-preview-stale]');
    const results=document.querySelector('[data-preview-results]');
    if(warning)warning.hidden=false;
    if(results)results.hidden=true;
  });
}
