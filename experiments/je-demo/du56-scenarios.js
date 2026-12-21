import {concise} from "./du56-api.js";

export const catalog=[
  ["▤","Insurance","Priya inherits Linda’s claims expertise.",600,"3 min"],
  ["▦","Financial controls","Elena routes journals across a SOX policy change.",150,"2–3 min"],
  ["⇄","Procurement","Tom follows a pack correction through AP and Treasury.",40,"2–3 min"],
  ["✈","Aviation","Noor separates routine boarding from a conflict.",300,"2 min"],
  ["▣","Payroll","Maya triages routine corrections and pay exceptions.",45,"2 min"],
  ["⌁","Field dispatch","Darren looks for one struggling rep in a 200-rep operation.",110,"2–3 min"]
];
const step=(title,narration,why,run)=>({title,narration,why,run});
const other=(space,s)=>space.config.actions.find(a=>a!==s.action);
const brief=v=>({receipt_id:v.receipt_id,verdict:v.verdict,gate:v.gate,propagated_to:v.propagated_to});
const gateSummary=g=>g.categories.map(({category,verified,status,signal,theta})=>({category,verified,status,signal,threshold:theta}));
export function steps(index,w,data) {
  const rows=data.decisions, cfg=Object.values(data.spaces)[0], stored={};
  const create=(role,title,extra={},schema=cfg)=>w.create(role,title,schema,extra);
  const routed=(label,date,row)=>w.op(label,"POST","/score",{category:row.category,factors:row.factors,as_of:date,reference:{reference_id:row.reference_id}});
  const verify=(id,role,s,correct=true)=>w.verify(id,role,s,correct?s.action:other(w.roles[role],s));
  const gates=async(id,role)=>gateSummary(await w.call(id,role,"gate"));
  async function scores(id,role,batch,category) {
    const result=[];
    for (const [i,row] of batch.entries()) result.push(await w.score(id+i,role,row,category));
    return result;
  }
  async function pairs(id,role,batch,category) {
    const result=[];
    for (const [i,row] of batch.entries()) {
      const s=await w.score(id+i,role,row,category);
      result.push(await verify(id+"v"+i,role,s,row.outcome!=="override"));
    }
    return result;
  }
  if(index===0){
    const axes=["escalate","monitor","discharge"], category=axes[0];
    return [
      step("Create Claims Review","Linda needs a queue for claims that may need escalation. Create three routing categories using EB-01’s six insurance factors.","This run owns the new space and removes it on exit.",()=>create("donor","Claims Review",{categories:axes,actions:axes})),
      step("Score five claims","Replay five fixture claims in Linda’s escalation queue. Each row includes the receipt, ranked actions and uncertainty calculated as one minus confidence.","These recommendations precede any local review.",async()=>{stored.first=await scores("initial","donor",rows.slice(0,5),category);return stored.first.map(concise);}),
      step("Review three receipts","Confirm two recommendations and override the third. JM links each observed action to the original receipt.","Two unreviewed claims remain available for the next review batch.",async()=>{const out=[];for(let i=0;i<3;i++)out.push(brief(await verify("initial-v"+i,"donor",stored.first[i],i!==2)));return out;}),
      step("Inspect Linda’s gate","Read conservation signal and threshold from the gate endpoint. Three verified examples fall below the minimum sample count.","The queue is still collecting evidence in shadow.",()=>gates("early-gate","donor")),
      step("Qualify the donor queue","Close the two outstanding reviews, then score and verify 15 additional fixture claims. That takes this category to 20 verified receipts.","Gate status is measured after the final review.",async()=>{for(let i=3;i<5;i++)await verify("initial-v"+i,"donor",stored.first[i]);await pairs("qualify","donor",rows.slice(5,20),category);return gates("qualified","donor");}),
      step("Transfer Linda’s centroids","Create Priya’s empty office with matching axes. Preview the coverage and apply the donor package to the recipient.","The transfer copies scoring patterns and leaves local authority with Priya.",async()=>{await create("recipient","Priya's Office",{categories:axes,actions:axes});const preview=await w.call("preview","donor","transfer/preview?target="+w.roles.recipient.id);const result=await w.call("apply","recipient","transfer/apply",{donor_space_id:w.roles.donor.id});return {coverage:preview.will_transfer,...result};}),
      step("Compare the same claim","Score one identical claim in both offices. Inspect the recommendations alongside Priya’s own gate.","The target can use the donor ranking immediately while its local verification count starts at zero.",async()=>({donor:concise(await w.score("probe-a","donor",rows[0],category)),recipient:concise(await w.score("probe-b","recipient",rows[0],category)),gate:await gates("recipient-gate","recipient")}))
    ];
  }
  if(index===1){
    const batch=rows.filter(r=>r.category==="consolidation");
    return [
      step("Open the Q4 close","Create the dated Q4 policy and load ten previously reviewed consolidation packets. These historical receipts count toward the 20-review gate.","The policy uses the fixture’s exclusive December 31 end date.",async()=>{const s=await create("old","Q4 Close",{effective_from:"2026-01-01",effective_until:"2026-12-31"});await pairs("history","old",batch.slice(10,20));return {space:s,gate:await gates("old-start","old")};}),
      step("Route ten journal packets","Send ten additional consolidation packets to Q4 Close. Inspect their recommendations before the reviewer signs off.","Each packet has its own receipt and six fixture factors.",async()=>{stored.journals=await scores("packet","old",batch.slice(0,10));return stored.journals.map(concise);}),
      step("Verify the signed routing","Record all ten observed reviewer decisions. Read the gate again after JM counts the new evidence.","The Q4 gate can qualify using its ten earlier and ten new reviews.",async()=>{for(let i=0;i<10;i++)await verify("packet-v"+i,"old",stored.journals[i]);return gates("old-final","old");}),
      step("Introduce the January policy","Create Q1 Policy effective January 1, 2027. Its schema matches Q4 so the same journal factors can be replayed.","The successor begins with its own gate.",()=>create("new","Q1 Policy",{effective_from:"2027-01-01"})),
      ...[["Decide under Q4","2026-12-15","old"],["Decide under Q1","2027-01-15","new"]].map(([title,day,role])=>step(title,"Submit an as-of score for "+day+". JM resolves the applicable space from the effective dates.","Compare the routed space ID, tier and category gate across the boundary.",async()=>{const s=await routed("route-"+role,day,batch[0]);if(s.routed_space_id!==w.roles[role].id)throw Error("Date routing selected a different space.");return {as_of:day,policy:w.roles[role].config.name,score:concise(s),gate:await gates("routed-gate-"+role,role)};}))
    ];
  }
  if(index===2){
    const row=role=>rows.find(r=>r.space===role),ref=row("buyer").reference_id;
    return [
      step("Connect Buyer, AP and Treasury","Create three spaces and both fixture mappings. Load 20 reviewed receipts in Buyer and AP so subsequent verifications can propagate.","Each receiving space keeps its own evidence and gate.",async()=>{const edges=[];for(const [role,c] of Object.entries(data.spaces))await create(role,role.toUpperCase(),{},c);
        for(const role of ["buyer","ap"])await pairs("prep-"+role,role,rows.filter(r=>r.space===role).slice(0,20));
        for(const edge of data.chains)edges.push(await w.call("edge-"+edge.source,edge.source,"chain",{target_space_id:w.roles[edge.target].id,factor_mapping:edge.factor_mapping}));return edges;}),
      step("Score a purchase order","Send the buyer’s pack-factor reading with a shared case reference. Keep its receipt for verification.","The downstream invoice will use the same business reference.",async()=>{stored.buyer=await w.score("buyer-case","buyer",row("buyer"));return concise(stored.buyer);}),
      step("Verify the pack correction","Record the buyer’s corrected action against that receipt. The mapped pack factor is the verified receipt’s issued factor.","JM returns the destinations updated by this verification.",async()=>brief(await verify("buyer-v","buyer",stored.buyer,false))),
      step("Inspect the AP handoff","Read the buyer’s chain history. Match the event to this purchase order’s receipt before displaying the written invoice factor.","A successful event identifies both the source receipt and AP’s destination.",async()=>{const history=await w.call("buyer-events","buyer","chain/history");const event=history.events.find(e=>e.receipt_id===stored.buyer.receipt_id&&e.target_space_id===w.roles.ap.id);if(event?.status!=="success")throw Error("The buyer handoff is not recorded yet.");return event;}),
      step("Score the linked invoice","Score the AP fixture using the same case reference. Confirm its action so the second mapping can reach Treasury.","The propagated_factors field records the input supplied by Buyer.",async()=>{stored.ap=await w.score("ap-case","ap",row("ap"),row("ap").category,undefined,ref);return {propagated_factors:stored.ap.propagated_factors,score:concise(stored.ap),review:brief(await verify("ap-v","ap",stored.ap))};}),
      step("Follow the complete trail","Read both receipt histories and score the Treasury fixture on the same case. Compare Treasury’s forecast confidence with the AP event.","The two handoffs are independently attributable to reviewed receipts.",async()=>{const events=[];for(const role of ["buyer","ap"]){const h=await w.call("trail-"+role,role,"chain/history");events.push(...h.events.filter(e=>e.receipt_id===stored[role].receipt_id));}const t=await w.score("treasury-case","treasury",row("treasury"),row("treasury").category,undefined,ref);return {events,treasury_factors:t.propagated_factors};})
    ];
  }
  if(index===3 || index===4){
    const air=index===3, role=air?"aviation":"payroll", axes=air?["board","delay","rebook","escalate"]:["approve","flag","escalate"];
    const regular=rows.filter(r=>r.category===rows[0].category), exceptions=rows.filter(r=>r.category!==rows[0].category);
    const target=exceptions[0], dist=r=>cfg.factors.reduce((n,f)=>n+(r.factors[f]-target.factors[f])**2,0);
    const ordered=rows.filter(r=>dist(r)>0).sort((a,b)=>dist(a)-dist(b)), near=ordered[0],far=ordered.at(-1);
    const prior=axes.flatMap(cat=>axes.flatMap((_,a)=>cfg.factors.map(f=>(cat===axes[1] && (a===1 || air&&a===2)?near:far).factors[f])));
    return [
      step(air?"Create the boarding queue":"Create payroll triage",air?"Map EB-04’s fixture factors to a synthetic boarding workflow. Qualify the conflict category with 20 historical reviews so Noor’s next correction can update a centroid.":"Map EB-05’s correction and dispute fixtures to a payroll queue. The opening centroids use observed fixture vectors for the routine and exception routes.","The demo routing labels are separate from the source fixture’s domain labels.",async()=>{const s=await create(role,air?"Boarding review":"Payroll triage",{categories:axes,actions:axes,prior});if(air)await pairs("historical",role,Array.from({length:20},(_,i)=>({...near,outcome:"confirm",reference_id:"du56-historical-"+i})),axes[1]);return {space:s,gate:await gates("start",role)};}),
      step(air?"Score five routine passengers":"Score ten routine tickets","Submit the routine fixture factors one receipt at a time. Read the recommended route and confidence for each case.","Routine requests use the first routing category.",async()=>{stored.regular=await scores("routine",role,regular.slice(0,air?5:10),axes[0]);return stored.regular.map(concise);}),
      step(air?"Score a conflict":"Score two anomalies","Send the exception fixture to its own category. Inspect the competing action probabilities before the reviewer decides.","A narrow probability margin identifies an ambiguous recommendation.",async()=>{stored.exception=await scores("exception",role,exceptions.slice(0,air?1:2),axes[1]);return stored.exception.map(concise);}),
      step(air?"Record Noor’s rebooking":"Review all twelve tickets",air?"The expert selected rebook for this case. Submit that independent action with the original receipt.":"Verify routine approvals and review the two flagged exceptions. Read the gate for each category after the reviews.","JM adjudicates each verdict against its issued recommendation.",async()=>{if(air)return brief(await w.verify("override",role,stored.exception[0],"rebook"));for(const [i,s] of [...stored.regular,...stored.exception].entries())await verify("review"+i,role,s,i!==11);return gates("final",role);}),
      step(air?"Replay the conflict":"Compare category accuracy",air?"Score the same conflict factors after Noor’s review. Compare the rebook probability before and after learning.":"Group the payroll receipts by category. Compare the number reviewed and the measured accuracy across queues.",air?"The before and after rankings show the effect of the verified correction.":"Sparse exceptions carry less evidence even when the overall queue appears healthy.",async()=>air?{before:concise(stored.exception[0]),after:concise(await w.score("replay",role,target,axes[1]))}:w.call("cohorts",role,"cohorts?group_by=category"))
    ];
  }
  const agents=Object.values(data.agents), selected=agents.map(id=>rows.filter(r=>r.agent_id===id));
  return [
    step("Create dispatch review","Set up a dispatch space for five simulated representatives. This sample illustrates Darren’s wider 200-rep operation.","Agent IDs come from the EB-06 fixture.",()=>create("dispatch","Dispatch review",{categories:["dispatch","hold","reassign"],actions:["dispatch","hold","reassign"]})),
    step("Score twenty dispatches","Send four fixture cases per representative. Each score carries the agent ID that will identify its cohort.","The twenty receipts are interleaved by rep.",async()=>{stored.cases=[];for(let i=0;i<20;i++)stored.cases.push(await w.score("case"+i,"dispatch",selected[i%5][Math.floor(i/5)],"dispatch"));return stored.cases.map(concise);}),
    step("Verify fifteen decisions","Review three receipts per representative. Record one earlier override for rep_003 and confirm the other reviews.","The remaining five original receipts still have no observed outcome.",async()=>{const out=[];for(let i=0;i<15;i++)out.push(brief(await verify("verify"+i,"dispatch",stored.cases[i],i!==12)));return out;}),
    step("Read the five cohorts","Ask JM for the per-agent counts and accuracy. Keep this measurement for comparison after the next five outcomes.","The table is computed from the server’s verified receipts.",async()=>{stored.before=(await w.call("before","dispatch","cohorts")).cohorts;return stored.before.map(r=>({rep:Object.keys(data.agents)[agents.indexOf(r.group_key)],...r}));}),
    step("Inject five incorrect decisions","Score five more cases for rep_003 and override each recommendation. Refresh the per-agent measurement.","Compare this rep’s accuracy before and after the adverse batch.",async()=>{for(let i=0;i<5;i++){const s=await w.score("bad"+i,"dispatch",selected[2][i+4],"dispatch");await verify("bad-v"+i,"dispatch",s,false);}const after=(await w.call("after","dispatch","cohorts")).cohorts;stored.drop={rep:"rep_003",before:stored.before.find(r=>r.group_key===agents[2]).accuracy,after:after.find(r=>r.group_key===agents[2]).accuracy};return stored.drop;}),
    step("Inspect regression alerts","Read active cohort alerts and isolate rep_003. A same-day run can show shadow divergence; the rolling accuracy-drop alert requires prior-day evidence.","The measured change and the server’s alert type are shown separately.",async()=>({measured_regression:stored.drop,alerts:(await w.call("alerts","dispatch","cohorts/alerts")).alerts.filter(a=>a.agent_id===agents[2])}))
  ];
}
