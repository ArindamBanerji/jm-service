import {catalog} from "./du56-scenarios.js";

export function comparison(index, w, data) {
  const [role,schema]=Object.entries(data.spaces)[0];
  const source=data.decisions.filter(r=>r.space===role);
  const actions=schema.actions.slice(0,2);
  // Outcomes are fixed before scoring and independent of either policy's recommendation.
  // A displayed synthetic rubric uses the mean of the fixture's normalized factors.
  const cases=Array.from({length:50},(_,i)=>{
    const r=source[i%source.length], values=schema.factors.map(f=>r.factors[f]);
    const truth=actions[Number(values.reduce((a,b)=>a+b,0)/values.length>=.5)];
    return {...r,truth,ref:r.reference_id+"-feed-"+(i+1)};
  });
  const majority=cases.filter(c=>c.truth===actions[0]).length>=25 ? actions[0] : actions[1];
  const order=Array.from({length:50},(_,i)=>i);
  // Repeatable Fisher-Yates sample so a prospect can compare runs on identical evidence.
  let seed=56;
  for(let i=49;i>0;i--){
    seed=(Math.imul(1664525,seed)+1013904223)>>>0;
    const j=Math.floor((seed/4294967296)*(i+1));
    [order[i],order[j]]=[order[j],order[i]];
  }
  const sampled=new Set(order.slice(0,30)), feed=[];
  // Neutral centroids tie. Ordering the majority action first makes the opening
  // JM recommendation identical to the frozen comparator for every input.
  const orderedActions=[majority,actions.find(a=>a!==majority)];
  return {feed,majority,unit:catalog[index][3], async next(){
    const i=feed.length,c=cases[i];
    if(!c)return;
    await w.create("feed","Decision comparison",schema,{categories:["review"],actions:orderedActions});
    const s=await w.score("feed"+i,"feed",c,"review",undefined,c.ref);
    let correction=false,verdict=null,gate=null,revision=s.revision;
    if(sampled.has(i)){
      const v=await w.verify("outcome"+i,"feed",s,c.truth);
      verdict=v.verdict;gate=v.gate.status;revision=v.revision;
      if(v.gate.status==="OPEN"){
        const probe=await w.score("check"+i,"feed",c,"review",undefined,c.ref+"-check");
        correction=probe.action!==s.action;
      }
    }
    feed.push({reference:c.ref,category:c.category,factors:c.factors,jm:s.action,static:majority,truth:c.truth,
      receipt:s.receipt_id,verdict,gate,revision,correction,jmRight:s.action===c.truth,staticRight:majority===c.truth});
  }};
}
