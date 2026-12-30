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
          <p>Save the <a href={evalDocs + '#quickstart'}>Python example</a> as <code>je_quickstart.py</code>.
            Replace the example key with your API key, then run these commands in that folder.</p>
          <pre>{'python -m pip install "graph-attention-engine[hosted]"\npython je_quickstart.py'}</pre></li>
        <li><a href="https://colab.research.google.com/drive/18KgccfIWcgqteSIHwE7_2M5jSUCJxvpr">Open the Colab notebook</a>
          <p>Run the guided example in your browser.</p></li>
        <li><a href={evalDocs}>Read the docs</a><p>Explore scoring, verification, and evaluator results.</p></li>
      </ol><Link className="action" to="/">Open dashboard</Link>
    </section>
  </div>
}
