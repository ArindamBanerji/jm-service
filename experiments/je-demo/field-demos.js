/* Shared by the HF Brain demo and its scenario catalog. Credentials stay in page memory. */
(() => {
  const live = "https://dlj.dakshineshwari.net/jm/v1";
  const fallback = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname) ? location.origin + "/jm/v1" : live;
  const root = (document.querySelector('meta[name="jm-api-base"]')?.content || fallback).replace(/\/$/, "");
  const aliases = {
    "6f64bc1f-cd64-5267-b5f2-af98da38d46d": "rep_001", "5eb5feff-0b3b-5e89-a3a8-ef831377de5d": "rep_002",
    "f69c17c8-d7ec-5c03-8246-ef62204b245c": "rep_003", "2840ac3e-2cd7-56bd-8966-8755a6b21708": "rep_004",
    "b24b06e8-9367-5652-978c-bdb6ebb9eb38": "rep_005"
  };
  const affected = Object.keys(aliases).find(id => aliases[id] === "rep_003");
  const esc = value => String(value ?? "—").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const pct = x => x == null ? "—" : Number((100 * x).toFixed(1)) + "%";
  const num = x => x == null ? "—" : Number(x.toFixed(2));
  const snooze = ms => new Promise(resolve => setTimeout(resolve, ms));
  const badge = value => `<span class="badge ${value === "OPEN" ? "open" : "closed"}">${esc(value)}</span>`;
  const gate = states => Object.values(states || {}).includes("OPEN") ? "OPEN" : "CLOSED";
  const tally = (a,b) => `<p class="metric">${esc(a)} <small>${esc(b)}</small></p>`;
  const meter = g => `<label>Signal ${num(g.signal)} / threshold ${num(g.theta)}
    <progress max="${g.theta || 1}" value="${Math.min(g.signal, g.theta || 1)}"></progress></label>`;
  const styles = new URL("field-demos.css", document.currentScript.src).href;
  let lastKey = typeof API_KEY === "string" ? API_KEY : "";
  document.addEventListener("jm-demo-key", () => {
    lastKey = document.getElementById("api-key")?.value.trim() || "";
  });
  class FieldDemo extends HTMLElement {
    connectedCallback() {
      if (this.shadowRoot) return;
      this.scale = this.getAttribute("view") === "scale-intelligence";
      this.attachShadow({mode:"open"});
      this.shadowRoot.innerHTML = `<link rel="stylesheet" href="${esc(styles)}"><div class="field">
        <header><p class="kicker">${this.scale ? "Field dispatch" : "Commercial claims"}</p>
        <h2>${this.scale ? "Scale Intelligence" : "Expertise Transfer"}</h2></header>
        <form class="connect" novalidate><label>Demo tenant API key <input type="password" autocomplete="off"></label>
        <button>Connect</button></form><p class="notice" role="status" aria-live="polite">Connect to view the seeded workspace.</p>
        <div class="body"></div></div>`;
      this.find("form").onsubmit = event => {
        event.preventDefault();
        const key = this.find("input").value.trim();
        if (!key) { this.say("Enter a demo tenant API key to connect."); return; }
        this.useKey(key);
      };
      this.find(".body").onclick = event => {
        const button = event.target.closest("button");
        if (!button || button.disabled) return;
        if (button.dataset.agent) this.run(() => this.detail(button.dataset.agent));
        if (button.dataset.highlight) this.highlight(button.dataset.highlight);
        if (button.dataset.op) this.run(() => this.perform(button.dataset.op));
      };
      this.find(".body").oninput = event => {
        if (event.target.type === "range") event.target.nextElementSibling.value = event.target.value;
      };
      this.observer = new IntersectionObserver(entries => {
        if (entries.some(e => e.isIntersecting) && !this.key && !this.busy) {
          const key = lastKey || document.getElementById("api-key")?.value.trim();
          if (key) this.useKey(key);
        }
      });
      this.observer.observe(this);
    }
    disconnectedCallback() { this.observer?.disconnect(); }
    find(selector) { return this.shadowRoot.querySelector(selector); }
    useKey(key) {
      if (this.busy) return;
      this.key = key;
      this.current = this.pending = this.batch = this.receipt = this.preview = null;
      this.find(".body").replaceChildren();
      this.run(async () => {
        await this.discover();
        await this.refresh();
        lastKey = key;
        this.find("form input").value = "";
      });
    }
    say(text) { this.find(".notice").textContent = text; }
    async run(work) {
      if (this.busy) return;
      this.busy = true;
      this.setAttribute("aria-busy", "true");
      const form = this.find("form");
      form.querySelector("button").disabled = true;
      this.say("Loading…");
      try { await work(); if (this.find(".notice").textContent === "Loading…") this.say(""); }
      catch (err) { this.say(err.message || "The API request failed. Try again."); }
      finally { this.busy = false; this.removeAttribute("aria-busy"); form.querySelector("button").disabled = false; }
    }
    async api(path, body, token) {
      const options = {headers:{"X-API-Key":this.key}, credentials:"omit", referrerPolicy:"no-referrer"};
      if (body) {
        options.method = "POST";
        options.headers["Content-Type"] = "application/json";
        options.headers["Idempotency-Key"] = token || crypto.randomUUID();
        options.body = JSON.stringify(body);
      }
      for (let i = 0; ; i++) {
        const response = await fetch(root + path, options);
        if (response.ok) return response.json();
        if (response.status === 429 && i < 4) {
          const delay = response.headers.get("Retry-After");
          const ms = delay == null ? 100 * 2 ** i : Number.isFinite(+delay) ? 1000 * +delay : Date.parse(delay) - Date.now();
          if (ms <= 15000) { await snooze(Math.max(100, ms)); continue; }
        }
        throw Error(`JM returned HTTP ${response.status} for ${path.split("?")[0]}. ${response.status === 401 || response.status === 403 ? "Check your demo tenant key." : "Refresh and retry."}`);
      }
    }
    async discover() {
      let cursor = "", all = [];
      do {
        const page = await this.api("/spaces?limit=100" + (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""));
        all.push(...page.items);
        cursor = page.next_cursor;
      } while (cursor);
      const named = name => all.find(s => s.config.name === name);
      if (this.scale) {
        this.seed = named("DU-34 Dispatch seed");
        this.slots = all.filter(s => /^DU-34 Dispatch \d{2}$/.test(s.config.name)).sort((a,b) => a.config.name.localeCompare(b.config.name));
        if (!this.seed) throw Error("Dispatch fixtures are missing. Prepare the DU-34 dispatch seed for this tenant, then reconnect.");
        this.current ||= this.seed;
      } else {
        this.donor = named("DU-34 Linda's Office");
        this.target = named("DU-34 Priya's Office");
        if (!this.donor || !this.target) throw Error("Insurance fixtures are missing. Prepare the DU-34 insurance spaces for this tenant, then reconnect.");
      }
    }
    at(space, path, body, token) { return this.api("/spaces/" + encodeURIComponent(space.id) + "/" + path, body, token); }
    async refresh() { return this.scale ? this.overview() : this.transfer(); }
    async overview() {
      const [groups, tagged, active] = await Promise.all(["cohorts?period=all","cohorts?group_by=tag&period=all","cohorts/alerts"].map(p => this.at(this.current,p)));
      const rows = groups.cohorts, recent = new Map(tagged.cohorts.map(r => [r.group_key,r]));
      const verified = rows.reduce((n,r) => n+r.verified_count,0);
      const average = verified ? rows.reduce((n,r) => n+(r.accuracy || 0)*r.verified_count,0)/verified : null;
      const bars = rows.filter(r => aliases[r.group_key]).sort((a,b) => aliases[a.group_key].localeCompare(aliases[b.group_key])).map(r => {
        const alias = aliases[r.group_key], value = recent.get("recent-"+alias)?.accuracy;
        const alarm = active.alerts.some(a => a.agent_id === r.group_key && a.alert_type === "accuracy_drop");
        const level = value == null ? "missing" : alarm || value < .6 ? "danger" : value <= .8 ? "warn" : "good";
        return `<button data-agent="${esc(r.group_key)}" class="bar ${level}" style="--amount:${(value || 0)*100}%" aria-label="${alias}, ${pct(value)}${alarm ? ", active alert" : ""}">
          <span class="column"><span class="fill"><b>${alarm ? "⚠ " : ""}${pct(value)}</b></span></span><span>${alias}</span></button>`;
      }).join("");
      const alerts = active.alerts.map(a => `<button class="alert ${a.alert_type === "accuracy_drop" ? "critical" : "advisory"}" data-highlight="${esc(a.agent_id)}"><b>⚠ ${esc(aliases[a.agent_id] || a.agent_id)}</b>
        ${esc(a.alert_type)}: ${a.alert_type === "accuracy_drop" ? pct(a.baseline_value)+" → "+pct(a.current_value)+" ("+num(a.delta*100)+"pp)" : num(a.current_value)}${a.category ? " · "+esc(a.category) : ""}</button>`).join("");
      this.find(".body").innerHTML = `<article><div class="line"><h3>Agent accuracy</h3><span class="legend">┄ Aggregate · ${pct(average)}</span></div>
        <div class="chart-scroll" tabindex="0" aria-label="Agent accuracy chart"><div class="chart">
        <div class="axis"><span>100%</span><span>50%</span><span>0%</span></div><div class="plot">${bars}
        ${average == null ? "" : `<i class="average" style="top:${160*(1-average)}px" aria-label="Aggregate accuracy ${pct(average)}"></i>`}</div></div></div>
        <p class="caption">${active.alerts.some(a => a.alert_type === "accuracy_drop") ? "Aggregate looks fine. But one rep is struggling." : alerts ? "Review the active alerts below." : "No active cohort alerts."}</p>
        <small>Bars show recent fixture and simulation outcomes. The line includes baseline outcomes across all agents. Stripes and ⚠ mark a drop alert.</small></article>
        <div class="duo"><article><h3>Active alerts</h3><div class="alerts">${alerts || "No active alerts."}</div></article>
        <article><h3>Simulation</h3><div class="actions"><button data-op="degrade">Degrade rep_003</button><button data-op="recover">Recover rep_003</button>
        <button data-op="reset">Reset</button><button data-op="refresh">Refresh</button></div><small>Each batch adds 20 reviewed decisions. Reset reloads the untouched seed.</small></article></div>
        <blockquote>Without cohort monitoring, this regression is invisible. The aggregate holds. The individual fails. At 10,000 decisions/day across 200 reps, this is the difference between scale that works and scale that hides problems.</blockquote>
        <dialog><button class="close" autofocus>Close</button><div class="detail"></div></dialog>`;
      this.find(".close").onclick = () => this.find("dialog").close();
    }
    highlight(id) {
      const bars = [...this.shadowRoot.querySelectorAll(".bar")];
      bars.forEach(b => b.classList.toggle("selected",b.dataset.agent === id));
      bars.find(b => b.dataset.agent === id)?.focus();
    }
    async detail(id) {
      const d = await this.at(this.current,"cohorts/"+encodeURIComponent(id));
      const cells = d.timeline.map((w,i) => `<div class="window" title="${esc(w.window_start)} · ${w.decision_count} decisions"><strong>${pct(w.accuracy)}</strong>
        <i style="--amount:${100*(w.accuracy || 0)}%"></i><small>${i+1}</small></div>`).join("");
      this.find(".detail").innerHTML = `<p class="kicker">Agent detail</p><h2>${esc(aliases[id])}</h2><small>${esc(id)}</small>
        ${tally(d.decision_count,"decisions · "+d.verified_count+" verified")}<h3>Category accuracy</h3>
        <table><thead><tr><th>Category</th><th>Verified</th><th>Accuracy</th></tr></thead><tbody>${d.per_category.map(r => `<tr><td>${esc(r.category)}</td><td>${r.verified_count}</td><td>${pct(r.accuracy)}</td></tr>`).join("")}</tbody></table>
        <h3>Accuracy over 10 windows</h3><div class="timeline">${cells}</div><small>Oldest to newest · — means no verified outcomes.</small>`;
      this.highlight(id);
      this.find("dialog").showModal();
    }
    async freshSlot() {
      await this.discover();
      for (const s of this.slots) {
        const {cohorts} = await this.at(s,"cohorts?group_by=tag&period=all");
        if (Object.values(aliases).every(a => cohorts.find(r => r.group_key === "recent-"+a)?.verified_count === 100)
            && !cohorts.some(r => r.group_key === "du34-simulation")) return s;
      }
      throw Error("No unused simulation slot. Prepare another two-digit dispatch slot in this demo tenant. The seed is still available.");
    }
    evidence(score, action) {
      return {receipt_id:score.receipt_id, executed_action:action, observed_at:new Date().toISOString(), evidence_id:"du34-"+score.receipt_id};
    }
    async simulate(op) {
      if (this.batch && this.batch.op !== op) throw Error("Resume the unfinished batch or reset to the seed.");
      if (this.current.id === this.seed.id) this.current = await this.freshSlot();
      this.batch ||= {op, done:0};
      const b = this.batch;
      while (b.done < 20) {
        this.say(`Verifying ${b.done+1} of 20 for rep_003…`);
        b.token ||= crypto.randomUUID();
        if (!b.proof) {
          const score = await this.at(this.current,"score",{category:"activation",agent_id:affected,
            factors:{activation_delay:.93,equipment_age:.86,recurrence:.82},
            reference:{reference_id:"du34-"+b.token,reference_tags:["recent-rep_003","du34-simulation"]}},b.token);
          const actual = op === "recover" ? score.action : this.current.config.actions.find(a => a !== score.action);
          b.proof = this.evidence(score,actual);
        }
        const result = await this.at(this.current,"verify",b.proof);
        if (result.verdict !== (op === "recover" ? "CONFIRM" : "OVERRIDE")) throw Error("The server returned an unexpected verdict.");
        b.done++; b.proof = b.token = null;
      }
      this.batch = null;
      await this.overview();
      this.say("20 decisions scored and verified. Alert status reflects the current server window.");
    }
    async transfer() {
      const [info, local, outgoing, incoming, donorGates, localGates, counts] = await Promise.all([
        this.at(this.donor,"transfer/readiness"), this.at(this.target,"transfer/readiness"),
        this.at(this.donor,"transfer/history"), this.at(this.target,"transfer/history"),
        this.at(this.donor,"gate"), this.at(this.target,"gate"), this.at(this.target,"cohorts?group_by=category&period=all")
      ]);
      const issued = counts.cohorts.reduce((n,r) => n+r.decision_count,0);
      const active = incoming.items.find(r => !r.reverted_at);
      const record = active && outgoing.transfers.find(r => r.transfer_id === active.id);
      const dg = donorGates.categories.find(g => g.category === "inspect");
      const tg = localGates.categories.find(g => g.category === "inspect");
      const targetGate = gate(Object.fromEntries(localGates.categories.map(g => [g.category,g.status])));
      const rows = outgoing.transfers.map(r => `<tr><td>Linda’s Office</td><td>${esc(r.target_space_name.replace(/^DU-34 /,""))}</td>
        <td>${esc(new Date(r.transferred_at).toLocaleString())}</td><td>${r.centroid_count}</td><td>${r.target_current_gate ? badge(gate(r.target_current_gate)) : "Unavailable"}</td></tr>`).join("");
      const p = this.preview;
      const ready = info.transfer_ready && !issued && !active;
      const remaining = Math.max(0,local.recommended_minimum-local.verified_count);
      this.find(".body").innerHTML = `<div class="offices"><article><p class="kicker">Donor</p><h3>Linda's Office</h3>
        ${tally(info.verified_count,"verified · "+pct(info.accuracy)+" accuracy")}<p>${badge(dg.status)} Inspection gate</p>${meter(dg)}
        <strong>${info.transfer_ready ? "Ready to transfer" : "Donor is not ready to transfer"}</strong></article>
        <div class="flow" aria-hidden="true"><i></i><i></i><i></i></div>
        <article><p class="kicker">Recipient</p><h3>Priya's Office</h3>
        ${tally(issued,"decisions · "+local.verified_count+" verified")}<p>${badge(targetGate)} Local authority</p>${meter(tg)}
        <strong>${active ? (record ? record.centroid_count+" inherited centroids" : "Transfer recorded") : issued ? "Local evidence recorded" : "Empty workspace"}</strong>
        <small>${local.verified_count}/${local.recommended_minimum} verified · ${remaining} more needed for transfer readiness.</small></article></div>
        <p class="caption">Priya inherits Linda's judgment patterns but must earn her own authority.</p>
        <article><div class="line"><h3>Transfer preview</h3><button data-op="refresh">Refresh</button></div>
        ${p ? `<p>${p.will_transfer.centroid_count} centroids · ${Object.keys(p.will_transfer.factor_coverage).length} factors</p>
          <small>${Object.entries(p.will_transfer.factor_coverage).map(([f,n]) => esc(f)+" ("+n+")").join(" · ")}</small>
          <p>${p.estimated_shadow_decisions == null ? "No observed shadow estimate yet." : "~"+p.estimated_shadow_decisions+" decisions before the first gate opened for Linda."}</p>
          <small>Verified at preview · Linda ${p.donor.verified_count} / Priya ${p.target.current_verified_count}</small>
          ${p.compatible ? "" : esc(p.reasons.join(" · "))}` : ""}
        <div class="actions"><button data-op="preview">Preview Transfer</button>
        <button class="primary" data-op="apply" ${ready && p?.compatible ? "" : "disabled"}>Execute Transfer</button></div>
        <small>${!info.transfer_ready ? "Donor needs an open category and "+info.recommended_minimum+" verified decisions." : active || issued ? "This recipient already has evidence or a transfer." : "Preview the package before applying it to the empty recipient."}</small></article>
        ${record ? `<article><h3>Score a claim as Priya</h3>
            <p>This recommendation uses patterns transferred from Linda's ${active.donor_verified_count} verified decisions.</p>
            <button data-op="claim">Score a claim as Priya</button>
            <div class="sliders" hidden>${this.target.config.factors.map(f => `<label>${esc(f)} <input type="range" data-factor="${esc(f)}" min="0" max="100" value="50"><output>50</output></label>`).join("")}<button data-op="score">Score</button></div>
            <div class="result" aria-live="polite"></div></article>` : ""}
        <article><h3>Transfer history</h3><div class="table-scroll"><table><thead><tr><th>From</th><th>To</th><th>When</th><th>Centroids</th><th>Target gate</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="5">No transfers yet.</td></tr>'}</tbody></table></div></article>`;
      if (record && this.receipt) this.showScore();
    }
    showScore() {
      const s = this.receipt;
      this.find(".result").innerHTML = `<p><strong>Recommendation · ${esc(s.action)}</strong> · ${esc(s.tier)}</p>
        <small>${s.ranked.map(a => esc(a.action)+" "+pct(a.probability)).join(" · ")}</small>
        <button data-op="verify" ${this.verified ? "disabled" : ""}>${this.verified ? "Verified" : "Verify"}</button>`;
    }
    async perform(op) {
      if (op === "refresh") return this.refresh();
      if (op === "reset") {
        this.current = this.seed;
        this.batch = null;
        await this.overview();
        return this.say("Reloaded the original seeded cohort.");
      }
      if (op === "degrade" || op === "recover") return this.simulate(op);
      if (op === "preview") {
        this.preview = await this.at(this.donor,"transfer/preview?target="+encodeURIComponent(this.target.id));
        return this.transfer();
      }
      if (op === "apply") {
        this.find('[data-op="apply"]').disabled = true;
        await this.at(this.target,"transfer/apply",{donor_space_id:this.donor.id, confirm_overwrite:false});
        this.preview = null;
        await this.transfer();
        this.find(".flow").classList.add("moving");
        return this.say("Transfer applied. Priya’s gate uses her own verified outcomes.");
      }
      if (op === "claim") { this.find(".sliders").hidden = false; return; }
      if (op === "score") {
        if (this.receipt && !this.verified) throw Error("Verify the current claim before scoring another.");
        if (!this.pending) {
          const token = crypto.randomUUID();
          const factors = Object.fromEntries([...this.shadowRoot.querySelectorAll("[data-factor]")].map(el => [el.dataset.factor,+el.value/100]));
          this.pending = {token,body:{category:"inspect",factors,reference:{reference_id:"du34-"+token}}};
        }
        this.receipt = await this.at(this.target,"score",this.pending.body,this.pending.token);
        this.pending = null;
        this.verified = false;
        this.proof = this.evidence(this.receipt,this.receipt.action);
        return this.transfer();
      }
      if (op === "verify") {
        await this.at(this.target,"verify",this.proof);
        this.verified = true;
        return this.transfer();
      }
    }
  }
  customElements.define("jm-field-demo",FieldDemo);
})();
