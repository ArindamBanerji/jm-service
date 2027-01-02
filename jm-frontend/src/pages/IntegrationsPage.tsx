import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ApiError, useApi } from '../components/shared/ApiProvider'
import { LoadingSkeleton } from '../components/shared/LoadingSkeleton'
import { stamp, useRead } from './data'
import { downloadCsvText, exportFilename } from './exportCsv'
import { Failure, Panel } from './panels'

// useRead resolves API paths relative to the configured v1 endpoint.
const integrations = '../brain/api/integrations'
const quickstart = '/docs/quickstart.html#ragas'
type Run = {
  run_id: string; space_id: string; space_name: string; date: string
  rows_scored: number; rows_verified: number; rows_failed: number | null; status: string
}
type Connection = {
  framework: 'ragas'; space_id: string; space_name: string; metrics: string[]
  categories: string[]; last_run: Run | null
}
const metricClasses: Record<string, [string, string]> = {
  exact_match: ['ExactMatch', 'exact_match'], faithfulness: ['Faithfulness', 'faithfulness'],
  relevancy: ['AnswerRelevancy', 'answer_relevancy'], correctness: ['AnswerCorrectness', 'answer_correctness'],
  similarity: ['AnswerSimilarity', 'answer_similarity'], precision: ['ContextPrecision', 'context_precision'],
  recall: ['ContextRecall', 'context_recall'],
}

function example(connection?: Connection) {
  const factors = connection?.metrics ?? ['exact_match']
  const native = factors.every(f => Object.hasOwn(metricClasses, f))
  const mapping = Object.fromEntries(factors.map(f => [native ? metricClasses[f][1] : f, f]))
  const target = JSON.stringify(connection?.space_name ?? 'rag-demo')
  const category = JSON.stringify(connection?.categories[0] ?? 'accuracy')
  const open = 'with RagasJEAdapter(api_key=os.environ["JM_API_KEY"], space_name=' + target +
    ',\n                    category=' + category + ', factor_map=' + JSON.stringify(mapping) + ') as adapter:'
  const setup = '# Set JM_API_KEY to your workspace key in the environment.\n' +
    'import os\nfrom gae.integrations.ragas_eval import RagasJEAdapter\n'
  if (!native) return setup + 'import json\n\n# scores.jsonl: one entity_id and scores dictionary per row.\n' +
    'with open("scores.jsonl", encoding="utf-8") as source:\n    rows = [json.loads(line) for line in source]\n' +
    open + '\n    report = adapter.ingest([row["scores"] for row in rows],\n' +
    '        entity_ids=[row["entity_id"] for row in rows], run_id="eval-01",\n' +
    '        dataset_revision="dataset-v1", checkpoint="eval-01.json")'
  const classes = factors.map(f => metricClasses[f][0])
  return setup + 'from ragas import EvaluationDataset\nfrom ragas.metrics import ' + classes.join(', ') +
    '\n\ndataset = EvaluationDataset.from_list([{\n    "user_input": "What is the capital of France?",\n' +
    '    "response": "Paris", "reference": "Paris",\n    "retrieved_contexts": ["Paris is the capital of France."]\n}])\n' +
    open + '\n    report = adapter.evaluate(dataset, metrics=[' + classes.map(c => c + '()').join(', ') +
    '],\n        run_id="cities-01", dataset_revision="cities-v1",\n' +
    '        entity_ids=["city-1"], checkpoint="cities-01.json")'
}

function RunExample({ connection }: { connection?: Connection }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [message, setMessage] = useState('')
  const code = example(connection)
  return <><button className="action" onClick={() => { setMessage(''); dialog.current?.showModal() }}>Run evaluation</button>
    <dialog className="workspace-modal integration-modal" ref={dialog} aria-label="Run evaluation">
      <header className="panel-head"><h2>Run evaluation</h2>
        <button className="quiet" onClick={() => dialog.current?.close()}>Close</button></header>
      <p>Run this Python in your environment. Set <code>JM_API_KEY</code> to your workspace key
        and <code>JM_BASE_URL</code> to your hosted JM API root (ending in <code>/jm</code>).
        Configure your judge credentials for model-based metrics.</p>
      <pre tabIndex={0}><code>{code}</code></pre>
      <div className="button-row"><button onClick={async () => {
        try { await navigator.clipboard.writeText(code); setMessage('Copied to clipboard') }
        catch { setMessage('Copy unavailable. Select the code to copy it manually.') }
      }}>Copy to clipboard</button><a href={quickstart}>Quickstart docs</a></div>
      <span role="status">{message}</span>
    </dialog></>
}

function Setup() {
  return <Panel title="Set up Ragas">
    <ol className="integration-steps">
      <li><strong>Install the adapter</strong><pre>pip install "graph-attention-engine[ragas]&gt;=0.11.3"</pre></li>
      <li><strong>Create a decision space</strong><p>Use <code>rag-demo</code> with category <code>accuracy</code>,
        factor <code>exact_match</code> and actions <code>pass</code> and <code>review</code>.</p>
        <a href={quickstart}>Create space with the SDK</a></li>
      <li><strong>Run the adapter</strong><p>Score a sample row locally, then return here to see its receipt.</p>
        <RunExample /></li>
    </ol><a href="https://youtu.be/HGqdlgyQ0Xc">Watch the quickstart video</a>
  </Panel>
}

const spaceQuery = (id: string) => '?space_id=' + encodeURIComponent(id)

export function IntegrationsPage() {
  const { data, error, retry } = useRead<Connection[]>(integrations)
  return <div className="product integrations"><header className="page-heading"><div><h1>Connect a scorer</h1>
    <p>Connect your evaluation framework to a decision space.</p></div></header>
    <div className="space-grid" aria-label="Scoring frameworks">
      <article className="space-card scorer-active"><span className="space-symbol" aria-hidden="true">R</span>
        <h2>Ragas</h2><p>RAG evaluation</p>{data?.length
          ? <Link className="space-link" to="/integrations/ragas">Run history</Link>
          : <a href="#ragas-connection">Connection details</a>}</article>
      {['DeepEval', 'Custom Judge'].map(name => <article className="space-card" key={name}>
        <h2>{name}</h2><button disabled aria-label={name + ' coming soon'}>Coming soon</button></article>)}
    </div>
    <div id="ragas-connection" className="connection-list">
      {error && <Failure retry={retry} text={error instanceof ApiError && error.status === 403
        ? 'Run history requires workspace owner and full ledger access.' : 'Could not load scorer connections.'} />}
      {!error && !data && <LoadingSkeleton variant="card" />}
      {error instanceof ApiError && error.status === 403 && <Link to="/billing">View plan and usage</Link>}
      {!error && data?.length === 0 && <Setup />}
      {data?.map(c => <Panel key={c.space_id} title={c.space_name}
        tools={<span className="plan">Connected</span>}>
        <dl className="metrics"><div><dt>Mapped metrics</dt><dd>{c.metrics.join(', ')}</dd></div>
          <div><dt>Category</dt><dd>{c.categories.join(', ')}</dd></div></dl>
        {c.last_run ? <p>Last run · {stamp(c.last_run.date)} · {c.last_run.rows_scored} decisions · {c.last_run.rows_verified} verified</p>
          : <p>No run ID was recorded on these receipts.</p>}
        <div className="button-row"><RunExample connection={c} />
          <Link to={'/' + spaceQuery(c.space_id)}>View results</Link>
          <Link to={'/integrations/ragas' + spaceQuery(c.space_id)}>View run history</Link></div>
      </Panel>)}
    </div>
  </div>
}

function ExportRun({ run }: { run: Run }) {
  const { request } = useApi()
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])
  async function download() {
    const controller = new AbortController()
    active.current = controller
    setBusy(true); setFailed(false)
    try {
      const path = integrations + '/ragas/runs/' + encodeURIComponent(run.run_id) + '/export' + spaceQuery(run.space_id)
      const csv = await request<string>(path, { headers: { Accept: 'text/csv' }, signal: controller.signal })
      if (!controller.signal.aborted) downloadCsvText(exportFilename(run.space_name, 'ragas'), csv)
    } catch { if (!controller.signal.aborted) setFailed(true) }
    finally { if (!controller.signal.aborted) setBusy(false) }
  }
  return <><button disabled={busy} onClick={() => void download()}>{busy ? 'Exporting…' : 'Export CSV'}</button>
    {failed && <span role="alert"> Export failed. Try again.</span>}</>
}

export function FrameworkRuns() {
  const [query] = useSearchParams()
  const id = query.get('space_id')
  const { data, error, retry } = useRead<Run[]>(integrations + '/ragas/runs' + (id ? spaceQuery(id) : ''))
  return <div className="product integrations"><header className="page-heading"><h1>Ragas run history</h1>
    <Link to="/integrations">All integrations</Link></header>
    {error ? <Failure retry={retry} text="Run history is unavailable for this workspace or key." />
      : !data ? <LoadingSkeleton variant="table" /> : !data.length ? <p>No Ragas runs recorded.</p>
      : <Panel title={id ? data[0].space_name : 'Recorded runs'}>
        <p>Rows failed is available when the adapter reports a final count. Your local checkpoint has the reason for each failure.</p>
        <div className="scroll-table" tabIndex={0} aria-label="Run history"><table><thead><tr>
          {['Run ID', 'Space', 'Date', 'Rows scored', 'Rows verified', 'Rows failed', 'Status', 'Export'].map(h => <th key={h}>{h}</th>)}
        </tr></thead><tbody>{data.map(run => <tr key={run.space_id + '/' + run.run_id}>
          <td className="run-key"><Link to={'/' + spaceQuery(run.space_id) + '&run_id=' + encodeURIComponent(run.run_id)}>{run.run_id}</Link></td>
          <td>{run.space_name}</td><td>{stamp(run.date)}</td><td>{run.rows_scored}</td><td>{run.rows_verified}</td>
          <td>{run.rows_failed ?? 'Unavailable'}</td><td>{run.status}</td><td><ExportRun run={run} /></td>
        </tr>)}</tbody></table></div></Panel>}
  </div>
}
