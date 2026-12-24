import {fixture,workspace,configuredBase} from "./du56-api.js";
import {catalog,steps} from "./du56-scenarios.js";
import {comparison} from "./du56-comparison.js";

const titles={scenarios:"Scenario Walkthroughs",comparison:"Comparison"};
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const money=n=>new Intl.NumberFormat("en-US",{style:"currency",currency:"USD",maximumFractionDigits:0}).format(n);
const percent=(n,total)=>total?(100*n/total).toFixed(1)+"%":"—";
const formatFactorName=name=>String(name).replace(/_/g," ").replace(/^\w/,c=>c.toUpperCase());
const options=catalog.map(([_,name],i)=>`<option value="${i}">${name}</option>`).join("");
let current=null, serial=Promise.resolve(), key="", pendingCleanup=[];
const panel=s=>document.getElementById("panel-"+s.view);
const find=(s,sel)=>panel(s).querySelector(sel);
function stop(s){clearTimeout(s.timer);s.play=false;s.auto=false;}
function destroy(s){for(const chart of s.charts)chart.destroy();s.charts=[];}
function dispose(s){
  stop(s);destroy(s);s.stopped=true;
  if(s.w)s.w.cancelled=true;
  serial=serial.then(async()=>{if(s.w){try{await s.w.cleanup();}catch{pendingCleanup.push(s.w);}}});
}
function session(view){return {view,index:0,step:0,results:[],charts:[],speed:1,busy:false,stopped:false,auto:false,play:false,error:"",retry:null};}
function act(s,work){
  if(s.stopped||s.busy)return;
  clearTimeout(s.timer);s.busy=true;s.error="";s.retry=null;controls(s);
  serial=serial.then(async()=>{
    if(s.stopped)return;
    try{
      while(pendingCleanup.length){await pendingCleanup[0].cleanup();pendingCleanup.shift();}
      await work();
    }catch(e){if(!s.stopped){stop(s);s.error=e.message||"The request failed.";s.retry=work;}}
    finally{if(!s.stopped){s.busy=false;controls(s);schedule(s);}}
  });
}
function schedule(s){
  clearTimeout(s.timer);
  if(s.auto && s.list && s.step<s.list.length-1 && !s.error)s.timer=setTimeout(()=>advance(s,s.step+1),3000);
  if(s.play && s.model?.feed.length<50 && !s.error)s.timer=setTimeout(()=>nextDecision(s),1000/s.speed);
}
function controls(s){
  const root=panel(s);
  const status=root.querySelector(".status"),err=root.querySelector(".error");
  if(status)status.textContent=s.busy?"Waiting for JM…":"";
  if(err)err.textContent=s.error;
  const retry=root.querySelector('[data-action="retry"]');if(retry)retry.hidden=!s.error;
  root.querySelectorAll("[data-idle]").forEach(el=>{el.disabled=s.busy;});
  const prev=find(s,'[data-action="prev"]'),next=find(s,'[data-action="next"]');
  if(prev)prev.disabled=s.busy||s.step===0;
  if(next)next.disabled=s.busy||!!s.error||s.results[s.step]===undefined||s.step===s.list.length-1;
  const play=find(s,'[data-action="play"]'),manual=find(s,'[data-action="manual"]');
  if(play){play.textContent=s.play?"Pause":"Play";play.disabled=s.model?.feed.length===50 || (s.busy&&!s.play);}
  if(manual)manual.disabled=s.busy||s.play||s.model?.feed.length===50;
}
const notices='<div class="status" role="status"></div><span class="error" role="alert"></span> <button data-action="retry" hidden>Retry</button>';
const auth=()=>`<label class="auth">Demo tenant API key <input type="password" autocomplete="off" placeholder="${key||API_KEY?"Key available":"Enter owner key"}"></label>`;
function takeKey(s){const input=find(s,'input[type="password"]');key=input?.value.trim()||key||API_KEY;if(input)input.value="";if(!key)throw Error("Enter a demo tenant API key and retry.");return key;}
async function ready(s){
  if(!s.w)s.w=await workspace(takeKey(s));
  if(s.stopped)throw Error("Run closed.");
  if(!s.data)s.data=await fixture(s.index);
  if(s.stopped)throw Error("Run closed.");
}
function selector(s){
  panel(s).innerHTML=`<h2>Scenario Walkthroughs</h2><p class="intro">Choose a workflow. Each step calls JM in a temporary space owned by your demo tenant.</p>${auth()}<div class="cards">${catalog.map(([icon,name,sub,,duration],i)=>`<button class="pick" data-pick="${i}"><span class="icon" aria-hidden="true">${icon}</span><small>EB-0${i+1} · ${duration}</small><b>${name}</b><span>${sub}</span></button>`).join("")}</div>${notices}`;
}
function showStep(s){
  const st=s.list[s.step],done=s.results[s.step];
  const readable=done===undefined?"":Array.isArray(done)?done.slice(0,5).map(x=>x.category&&x.status?x.category+" · "+x.status+" · "+x.verified+" verified":x.recommendation?x.recommendation+" · "+percent(x.confidence,1)+" confidence":x.verdict||x.rep||x.status||x.chain_id).filter(Boolean).join(" / "):
    done.donor && done.recipient && done.gate ?
      `Linda: ${done.donor.recommendation} · Priya: ${done.recipient.recommendation} · ${done.gate[0].status} local gate` :
    done.events && done.treasury_factors ?
      `${done.events.length} verified handoffs · Treasury forecast confidence ${done.treasury_factors.forecast_confidence}` :
    done.rep && typeof done.after==="number" ? `${done.rep} · ${percent(done.before,1)} → ${percent(done.after,1)} accuracy` :
    done.measured_regression?`rep_003 · ${percent(done.measured_regression.before,1)} → ${percent(done.measured_regression.after,1)}`:done.config?.name||done.verdict||done.recommendation||done.status||done.policy||done.receipt_id;
  panel(s).innerHTML=`<div class="eyeline">EB-0${s.index+1} · ${catalog[s.index][1]}</div>
    <article class="step"><small>Step ${s.step+1} of ${s.list.length}</small><progress max="${s.list.length}" value="${s.step+1}" aria-label="Scenario progress"></progress>
    <h2>${esc(st.title)}</h2><p>${esc(st.narration)}</p>
    ${done!==undefined?`<p class="lead-result">${esc(readable||"API result")}</p><details open><summary>JM response</summary><pre>${esc(JSON.stringify(done,null,2))}</pre></details><div class="explain"><strong>What just happened</strong><p>${esc(st.why)}</p></div>`:""}
    <div class="controls"><button data-action="prev">Previous</button><button class="primary" data-action="next">Next</button>
    <label><input type="checkbox" data-auto ${s.auto?"checked":""}> Auto-play with 3s delay</label></div></article>
    <div class="controls"><button data-action="restart">Restart</button><button data-action="back">Back to scenarios</button></div>${notices}`;
  controls(s);
}
async function execute(s,n){
  s.step=n;showStep(s);
  if(s.results[n]===undefined)s.results[n]=await s.list[n].run();
  if(!s.stopped)showStep(s);
}
function advance(s,n){act(s,()=>execute(s,n));}
function start(s,i){
  s.index=i;
  act(s,async()=>{await ready(s);s.list ||= steps(i,s.w,s.data);await execute(s,0);});
}
function comparisonView(s){
  panel(s).innerHTML=`<h2>One sequence, two decision policies</h2><p class="intro">Fifty fixture cases. JM can learn from reviewed outcomes. The fixed rule always picks the sequence’s most common observed action.</p>
  ${auth()}<div class="controls"><label>Scenario <select aria-label="Scenario" data-scenario data-idle>${options}</select></label>
  <button class="primary" data-action="play">Play</button><button data-action="manual">Next Decision</button>
  <label>Speed <select data-speed><option value="1">1x</option><option value="2">2x</option><option value="5">5x</option></select></label><button data-action="reset">Reset</button></div>
  <div class="twins">${["With Enterprise Brain","Without Enterprise Brain"].map((t,i)=>`<article><small>${i?"Fixed majority rule":"Live JM scoring"}</small><h3>${t}</h3><div class="feed-result"></div></article>`).join("")}</div>
  <div class="metrics"></div><small>This is modeled data. The review rubric selects the second action when the mean normalized fixture factor is at least 0.50, and the first action otherwise. Both policies start with the same majority recommendation. A repeatable random sample selects thirty of fifty outcomes for JM verification. Both policies are evaluated against all fifty synthetic labels.</small>
  <div class="chart"><canvas aria-label="Cumulative accuracy for both policies" role="img"></canvas></div>
  <div class="final"></div>${notices}`;
  find(s,"[data-scenario]").value=s.index;updateFeed(s);controls(s);
}
function chart(s,canvas,type,labels,sets){
  if(!window.Chart){canvas.replaceWith(Object.assign(document.createElement("p"),{textContent:"Chart.js is unavailable. The numerical results are shown above."}));return null;}
  const css=getComputedStyle(panel(s)),colors=["--accent","--warn"].map(n=>css.getPropertyValue(n).trim());
  const text=css.getPropertyValue("--fg").trim();
  const c=new Chart(canvas,{type,data:{labels,datasets:sets.map((d,i)=>({...d,borderColor:colors[i],backgroundColor:colors[i],borderDash:i?[5,3]:[],pointRadius:1.5}))},
    options:{responsive:true,maintainAspectRatio:false,animation:false,plugins:{legend:{labels:{color:text}}},scales:{x:{ticks:{color:text,maxTicksLimit:10}},y:{min:0,max:100,ticks:{color:text,callback:v=>v+"%"}}}}});
  s.charts.push(c);return c;
}
function updateFeed(s){
  const f=s.model?.feed||[],n=f.length,last=f.at(-1),unit=catalog[s.index][3];
  const jm=f.filter(x=>x.jmRight).length,base=f.filter(x=>x.staticRight).length,impact=(jm-base)*unit;
  panel(s).querySelectorAll(".feed-result").forEach((el,i)=>{el.innerHTML=`<strong class="total">${percent(i?base:jm,n)} accuracy</strong>${last?`<p>${esc(last.reference)} · ${esc(last.category)}</p><p>${esc(Object.entries(last.factors).map(([k,v])=>formatFactorName(k)+" "+v).join(" · "))}</p><p>Recommendation <b>${esc(i?last.static:last.jm)}</b></p><small>Observed · ${esc(last.truth)}${i?"":" · "+esc(last.verdict||"unreviewed")+(last.gate?" · "+esc(last.gate)+" gate":"")}</small>`:"<p>Awaiting the first decision.</p>"}`;});
  find(s,".metrics").innerHTML=`<strong>${n}/50 decisions</strong><span>${f.filter(x=>x.verdict).length} verified</span><span>${f.filter(x=>x.correction).length} recommendations changed on same-input rescore</span><strong>Modeled impact · ${money(impact)}</strong><small>${money(unit)} per additional correct decision</small>`;
  const sets=["jmRight","staticRight"].map((k,i)=>{let sum=0;return {label:i?"Static":"JM",data:f.map((r,j)=>100*(sum+=Number(r[k]))/(j+1))};});
  const labels=f.map((_,i)=>i+1);
  if(s.line){s.line.data.labels=labels;sets.forEach((d,i)=>s.line.data.datasets[i].data=d.data);s.line.update("none");}
  else if(find(s,"canvas"))s.line=chart(s,find(s,"canvas"),"line",labels,sets);
  if(n!==50)return;
  s.play=false;const cats=[...new Set(f.map(x=>x.category))];
  find(s,".final").innerHTML=`<article class="summary"><h3>${impact>=0?"Enterprise Brain saved "+money(impact):"Enterprise Brain added "+money(-impact)+" in cost"} in 50 decisions</h3><p>This is modeled data. JM ${percent(jm,n)} · static ${percent(base,n)}.</p><div class="chart"><canvas aria-label="Accuracy by category" role="img"></canvas></div>
  <a href="${esc(new URL("/jm/",document.querySelector("footer a").href).href)}">JM product overview</a> · <a href="${esc(configuredBase().replace(/\/v1$/,"/docs"))}">API docs</a></article>`;
  chart(s,find(s,".final canvas"),"bar",cats,["jmRight","staticRight"].map((key,i)=>({label:i?"Static":"JM",data:cats.map(c=>{const rows=f.filter(x=>x.category===c);return 100*rows.filter(x=>x[key]).length/rows.length;})})));
}
function nextDecision(s){
  act(s,async()=>{await ready(s);s.model ||= comparison(s.index,s.w,s.data);await s.model.next();if(!s.stopped)updateFeed(s);});
}
function reset(s,again=false,index=s.index){
  const entered=find(s,'input[type="password"]')?.value.trim();if(entered)key=entered;
  const restart=again&&s.view==="scenarios";dispose(s);current=session(s.view);current.index=index;
  if(current.view==="comparison")comparisonView(current);else selector(current);
  const fresh=current;
  // Surface cleanup errors even when the visitor remains on the selector.
  act(fresh,async()=>{if(restart){await ready(fresh);fresh.list=steps(index,fresh.w,fresh.data);await execute(fresh,0);}});
}
export function navigate(view){
  if(current?.view===view)return;
  if(current)dispose(current);
  current=titles[view]?session(view):null;
  if(!current)return;
  const s=current,root=panel(s);
  if(view==="scenarios")selector(s);else comparisonView(s);
  root.onclick=e=>{
    const s=current;if(!s||panel(s)!==root)return;
    const b=e.target.closest("button");if(!b||b.disabled)return;
    if(b.dataset.pick!==undefined){if(!s.busy)start(s,+b.dataset.pick);return;}
    const op=b.dataset.action;
    if(op==="back"||op==="restart"||op==="reset"){reset(s,op==="restart");return;}
    if(op==="next"||op==="prev")advance(s,s.step+(op==="next"?1:-1));
    if(op==="manual")nextDecision(s);
    if(op==="play"){if(s.play){s.play=false;clearTimeout(s.timer);controls(s);}else{s.play=true;nextDecision(s);}}
    if(op==="retry"&&s.retry)act(s,s.retry);
  };
  root.onchange=e=>{
    const s=current;if(!s||panel(s)!==root)return;
    if(e.target.matches("[data-auto]")){s.auto=e.target.checked;if(!s.busy)schedule(s);}
    if(e.target.matches("[data-speed]")){s.speed=+e.target.value;if(!s.busy)schedule(s);}
    if(e.target.matches("[data-scenario]")){reset(s,false,+e.target.value);}
  };

}
window.addEventListener("pagehide",()=>{if(current){stop(current);destroy(current);current.w?.unload();}});

window.addEventListener("pageshow",event=>{
  if(event.persisted){navigate(null);navigate(document.querySelector(".tab.active")?.dataset.tab);}
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change",()=>{
  const s=current;if(!s||s.view!=="comparison")return;
  const css=getComputedStyle(panel(s));
  for(const c of s.charts){
    const text=css.getPropertyValue("--fg").trim();
    c.options.plugins.legend.labels.color=text;
    c.options.scales.x.ticks.color=c.options.scales.y.ticks.color=text;
    c.data.datasets.forEach((ds,i)=>{ds.backgroundColor=ds.borderColor=css.getPropertyValue(i?"--warn":"--accent").trim();});
    c.update("none");
  }
});
