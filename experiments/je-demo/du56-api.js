/* Live receipt operations. Persist only run-owned space names and IDs, never credentials. */
const files = ["insurance","financial","procurement","aviation","payroll","dispatch"];
export async function fixture(index) {
  const code = "eb0" + (index + 1);
  const res = await fetch(new URL("./fixtures/" + code + "_" + files[index] + ".json", import.meta.url));
  if (!res.ok) throw Error("Could not load the " + code.toUpperCase() + " fixture.");
  return res.json();
}
export function configuredBase() {
  return (document.querySelector('meta[name="jm-api-base"]')?.content || BASE).replace(/\/$/,"");
}
export async function workspace(key) {
  if (!key) throw Error("Enter a demo tenant API key.");
  const base = configuredBase();
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(base+"|"+key));
  const storage = "du56-spaces-" + Array.from(new Uint8Array(digest), n=>n.toString(16).padStart(2,"0")).join("");
  const owned = JSON.parse(sessionStorage.getItem(storage) || "{}");
  const save = () => sessionStorage.setItem(storage,JSON.stringify(owned));
  const cache = new Map(), tokens = new Map(), inputs = new Map();
  const roles = {};
  const run = crypto.randomUUID();
  async function request(method,path,body,token) {
    const headers = {Authorization:"Bearer "+key};
    if (body) { headers["Content-Type"]="application/json"; headers["Idempotency-Key"]=token || crypto.randomUUID(); }
    const res = await fetch(base+path,{method,headers,body:body ? JSON.stringify(body) : undefined,referrerPolicy:"no-referrer"});
    const response = await res.text();
    log(method+" "+path+" → "+res.status, res.ok ? "log-ok" : "log-err");
    if (!res.ok && !(method==="DELETE" && res.status===404)) {
      const message = (()=>{try{return JSON.parse(response).detail;}catch{return "";}})();
      throw Error("JM returned "+res.status+" for "+path+". "+(typeof message==="string" ? message.slice(0,180) : "")+
        (res.status===429 ? " Retry after "+(res.headers.get("Retry-After") || "a few")+" seconds." : ""));
    }
    return res.ok && response ? JSON.parse(response) : null;
  }
  async function find(name) {
    let cursor;
    do {
      const page=await request("GET","/spaces?limit=100"+(cursor?"&cursor="+encodeURIComponent(cursor):""));
      const found=page.items.find(s=>s.config.name===name);
      if (found) return found;
      cursor=page.next_cursor;
    } while(cursor);
    return null;
  }
  const w = {
    roles, cancelled:false,
    async op(id,method,path,body) {
      if (this.cancelled) throw Error("Walkthrough stopped.");
      if (method==="GET") return request(method,path);
      if (!cache.has(id)) {
        if (!tokens.has(id)) {tokens.set(id,crypto.randomUUID()); inputs.set(id,body);}
        cache.set(id,await request(method,path,inputs.get(id),tokens.get(id)));
      }
      return cache.get(id);
    },
    async create(role,title,cfg,extra={}) {
      if (this.cancelled) throw Error("Walkthrough stopped.");
      if (roles[role]) return roles[role];
      const name = title+" · DU56-"+run;
      const {effective_from,effective_until, ...schema}=cfg;
      // A lost creation reply can be reconciled by this unique, pre-journaled name.
      let space = Object.hasOwn(owned,name) ? await find(name) : null;
      owned[name] = space?.id || null; save();
      space ||= await this.op("create-"+role,"POST","/spaces",{...schema,...extra,name});
      roles[role]=space; owned[name]=space.id; save();
      return space;
    },
    call(id,role,suffix,body) {return this.op(id,body?"POST":"GET","/spaces/"+roles[role].id+"/"+suffix,body);},
    score(id,role,row,category=row.category,agent=row.agent_id,ref=row.reference_id) {
      return this.call(id,role,"score",{category,factors:row.factors,reference:{reference_id:ref},...(agent?{agent_id:agent}:{})});
    },
    verify(id,role,score,action) {
      return this.call(id,role,"verify",{receipt_id:score.receipt_id,executed_action:action,evidence_id:"du56-"+score.receipt_id,
        observed_at:new Date().toISOString()});
    },
    async cleanup() {
      for (const name of Object.keys(owned).reverse()) {
        const sid=owned[name] || (await find(name))?.id;
        if (sid) await request("DELETE","/spaces/"+sid);
        delete owned[name]; save();
      }
    },
    unload() {
      this.cancelled=true;
      for(const sid of Object.values(owned).filter(Boolean)) {
        fetch(base+"/spaces/"+sid,{method:"DELETE",headers:{Authorization:"Bearer "+key},keepalive:true}).catch(()=>{});
      }
    }
  };
  await request("GET","/spaces?limit=1");
  await w.cleanup();
  return w;
}
export const concise = s => ({reference_receipt:s.receipt_id,recommendation:s.action,confidence:s.confidence,
  uncertainty:Number((1-s.confidence).toFixed(4)),tier:s.tier,ranked:s.ranked,...(s.routed_space_id?{routed_space_id:s.routed_space_id}:{})});
