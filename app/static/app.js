(() => {
 const list=document.getElementById('step-list'), fields=document.getElementById('editor-fields'), add=document.getElementById('add-step'), hidden=document.getElementById('hidden-step-values');
 if(!list||!fields||!add)return;
 let active=0; const steps=[{subject:'A quick introduction',body:fields.querySelector('textarea').value,delay:0}];
 function render(){
  list.innerHTML=''; fields.innerHTML=''; hidden.innerHTML='';
  steps.forEach((s,i)=>{const item=document.createElement('button');item.type='button';item.className='sequence-step'+(i===active?' active':'');item.innerHTML=`<span class="step-number">${String(i+1).padStart(2,'0')}</span><span>${i===0?'Initial email':'Follow-up '+i}</span><span class="step-tag">${i===0?'First':'+'+s.delay+'d'}</span>`;item.addEventListener('click',()=>{save();active=i;render()});list.appendChild(item)});
  const s=steps[active];document.getElementById('editor-title').textContent=active===0?'Initial email':'Follow-up '+active;
  const wrap=document.createElement('div');wrap.className='step-fields';
  const subject=document.createElement('label');subject.textContent='Subject';const si=document.createElement('input');si.required=true;si.value=s.subject;subject.appendChild(si);
  const body=document.createElement('label');body.textContent='Email body';const ta=document.createElement('textarea');ta.rows=12;ta.required=true;ta.value=s.body;body.appendChild(ta);
  const delay=document.createElement('label');delay.textContent='Send after ';const hint=document.createElement('span');hint.className='optional';hint.textContent=active===0?'Initial email sends first':'Wait after the previous email';delay.appendChild(hint);const dwrap=document.createElement('div');dwrap.className='input-suffix';const di=document.createElement('input');di.type='number';di.min='0';di.max='60';di.value=s.delay;dwrap.append(di, Object.assign(document.createElement('span'),{textContent:'days'}));delay.appendChild(dwrap);
  wrap.append(subject,body,delay);fields.appendChild(wrap);
  steps.forEach((other)=>{[['subjects',other.subject],['bodies',other.body],['delays',String(other.delay)]].forEach(([name,value])=>{const h=document.createElement('input');h.type='hidden';h.name=name;h.value=value;hidden.appendChild(h)})});
 }
 function save(){const s=steps[active];const si=fields.querySelector('.step-fields input'),ta=fields.querySelector('textarea'),di=fields.querySelector('.input-suffix input');if(si)s.subject=si.value;if(ta)s.body=ta.value;if(di)s.delay=parseInt(di.value||'0',10);const values=hidden.querySelectorAll('input');steps.forEach((step,i)=>{values[i*3].value=step.subject;values[i*3+1].value=step.body;values[i*3+2].value=String(step.delay)})}
 add.addEventListener('click',()=>{save();steps.push({subject:'Following up',body:'Hi {{first_name}},\n\nI wanted to follow up on my previous message about {{role}} at {{company}}. I would be grateful for any update when convenient.\n\nBest regards,\n{{your_name}}',delay:3});active=steps.length-1;render()});
 document.getElementById('campaign-form').addEventListener('submit',save);render();
})();
