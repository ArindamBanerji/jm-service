import { Link } from 'react-router-dom'
import { useApi } from '../components/shared/ApiProvider'
import { CopyButton } from './adminShared'

export const rgiHome = 'https://rgi.dakshineshwari.net/'
export const evalDocs = rgiHome + 'judgment-evals/'

export function RegistrationSuccess() {
  const { apiKey } = useApi()
  return <div className="adm-page">
    <header><h1>Your workspace is ready</h1></header>
    <section className="adm-card"><h2>Your API key</h2>
      <p>Save your key in a password manager. Use it to sign in and authenticate SDK requests.</p>
      <code className="issued-key">{apiKey}</code><CopyButton value={apiKey} label="Copy API key" />
    </section>
    <section className="adm-card"><h2>What’s next</h2>
      <ol className="next-steps">
        <li><strong>Run the quickstart</strong>
          <p>Set <code>JM_API_KEY</code> in your environment and install the hosted SDK.</p>
          <pre>{'pip install "graph-attention-engine[hosted]"'}</pre>
          <p>Save these five lines as <code>je_quickstart.py</code>. Run the example once in a new workspace to create your evaluation space and score an answer.</p>
          <pre>{[
            'from graph_attention_engine.hosted import JMClient',
            'with JMClient(base_url="https://dlj.dakshineshwari.net/jm") as jm:',
            '    space = jm.create_space("Answer quality", ["answer"], ["pass", "review"], ["grounding", "relevance", "coverage"])',
            '    result = jm.score(space.id, "answer", {"grounding": .8, "relevance": .9, "coverage": .7}, {"reference_id": "answer-001"})',
            '    print(result.action, result.receipt_id)',
          ].join('\n')}</pre><pre>python je_quickstart.py</pre></li>
        <li><a href="https://colab.research.google.com/drive/18KgccfIWcgqteSIHwE7_2M5jSUCJxvpr">Open the Colab notebook</a>
          <p>Run the guided example in your browser.</p></li>
        <li><a href={evalDocs}>Read the docs</a><p>Explore scoring, verification, and evaluator results.</p></li>
      </ol><Link className="action" to="/">Open dashboard</Link>
    </section>
  </div>
}
