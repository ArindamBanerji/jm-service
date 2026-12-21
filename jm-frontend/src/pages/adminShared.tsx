import { createContext, useContext, useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import { useApi } from '../components/shared/ApiProvider'
import type { Space } from '../workspace'

type AdminSpace = Space & { config: { effective_from?: string | null; effective_until?: string | null } }
export const AdminSpaces = createContext<{ spaces: AdminSpace[]; setSpaces: Dispatch<SetStateAction<Space[] | null>>; refresh: () => void } | null>(null)
export function useAdminSpaces() {
  const value = useContext(AdminSpaces)
  if (!value) throw new Error('Workspace required')
  return value
}
export const installCommand = 'pip install graph-attention-engine[hosted]'
export function post(body: unknown, key?: string): RequestInit {
  const headers: Record<string,string> = { 'Content-Type': 'application/json' }
  if (key) headers['Idempotency-Key'] = key
  return { method: 'POST', headers, body: JSON.stringify(body) }
}
export function CopyButton({ value, label }: { value: string; label: string }) {
  const [state, setState] = useState('idle')
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (state === 'manual') { input.current?.focus(); input.current?.select() }
  }, [state])
  return <span className="adm-copy"><button type="button" className="adm-button" onClick={async () => {
    try { await navigator.clipboard.writeText(value); setState('copied') } catch { setState('manual') }
  }}>{label}</button>{state === 'copied' && <small role="status">Copied</small>}
    {state === 'manual' && <label>Copy the selected text<input ref={input} readOnly value={value} onBlur={()=>setState('idle')} /></label>}
  </span>
}
export function CurrentKey() {
  const { apiKey } = useApi()
  return <div className="adm-row"><code>****…{apiKey.slice(-4)}</code><CopyButton label="Copy API key" value={apiKey} /></div>
}
export function IntegrationGuides() {
  const {baseUrl} = useApi()
  const base = new URL(baseUrl, window.location.origin).href.replace(/\/$/, '')
  return <section className="adm-card"><h2>Integration guides</h2>
    <details><summary>Python SDK</summary><pre>{installCommand}</pre><pre>{[
      'import os', 'from graph_attention_engine.hosted import JMClient',
      'with JMClient(api_key=os.environ["API_KEY"], base_url=os.environ["JM_BASE_URL"].removesuffix("/v1")) as jm:',
      '    score = jm.score(os.environ["SPACE_ID"], "routine", {"severity": 0.5}, {"reference_id": "case-1"})',
      '    print(score.action, score.receipt_id)',
    ].join('\n')}</pre></details>
    <details><summary>LangChain callback</summary><pre>{[
      'from gae.integrations.langchain import JudgmentMemoryCallback',
      'callback = JudgmentMemoryCallback(["routine"], ["approve", "review"], ["severity"])',
      'chain.invoke(inputs, config={"callbacks": [callback]})',
    ].join('\n')}</pre></details>
    <details><summary>curl · score and verify</summary><p>Set API_KEY and SPACE_ID. Use the receipt ID returned by score for verification.</p><pre>{[
      'JM_BASE_URL="' + base + '"',
      'curl -X POST "$JM_BASE_URL/spaces/$SPACE_ID/score" \\',
      '  -H "X-API-Key: $API_KEY" -H "Idempotency-Key: $(uuidgen)" -H "Content-Type: application/json" \\',
      '  -d \'{"reference":{"reference_id":"case-1"},"category":"routine","factors":{"severity":0.5}}\'',
      '', 'curl -X POST "$JM_BASE_URL/spaces/$SPACE_ID/verify" \\',
      '  -H "X-API-Key: $API_KEY" -H "Idempotency-Key: $(uuidgen)" -H "Content-Type: application/json" \\',
      '  -d "{\\"receipt_id\\":\\"$RECEIPT_ID\\",\\"executed_action\\":\\"approve\\",\\"observed_at\\":\\"$(date -u +%FT%TZ)\\",\\"evidence_id\\":\\"outcome-1\\"}"',
    ].join('\n')}</pre></details>
    <a href="/jm/docs" target="_blank" rel="noopener noreferrer">Full docs →</a>
  </section>
}
