import { useState } from 'react';
import { publish, releaseFiles } from '../../lib/publish';
import { projectsApi } from '../../api/projects';
import Button from '../ui/Button';

export default function ReleasePanel({ projectId, files, validated }) {
  const [name, setName] = useState('');
  const [database, setDatabase] = useState(false);
  const [repo, setRepo] = useState(null);
  const [pull, setPull] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [service, setService] = useState('');
  const [diagnostics, setDiagnostics] = useState(null);
  const [deploys, setDeploys] = useState([]);
  const entries = releaseFiles(files, name, database);
  const field = 'w-full rounded-lg border border-line bg-canvas p-2 text-sm';

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const token = form.elements.token.value.trim();
    const action = event.nativeEvent.submitter?.value;
    setError('');
    setBusy(true);
    try {
      if (form.name === 'github') {
        setPull(await publish(token, name, entries, repo, setRepo));
      } else {
        const data = await projectsApi.render(projectId, { token, service, action });
        if (action === 'logs') setDiagnostics(data);
        else setDeploys(data.deploys);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      form.elements.token.value = '';
      setBusy(false);
    }
  }

  return <section className="mb-4 space-y-3 rounded-xl border border-line p-4 text-sm">
    <h3 className="font-semibold">Publish a validated build</h3>
    {!validated ? <p>Publishing to GitHub with Render requires runtime verification. For apps with a Dockerfile, run the optional checks in Preview first.</p> : !pull ? (
      <form name="github" onSubmit={submit} className="space-y-3">
        <input aria-label="Private repository name" required pattern="[A-Za-z0-9][A-Za-z0-9._\-]{0,79}" placeholder="Private repository name" className={field}
          readOnly={Boolean(repo) || busy} value={name} onChange={e => setName(e.target.value)} />
        <label className="flex gap-2"><input type="checkbox" disabled={busy} checked={database} onChange={e => setDatabase(e.target.checked)} /> Include PostgreSQL in the Render blueprint</label>
        <details><summary className="cursor-pointer">Review {entries.length} files including generated CI and render.yaml</summary>
          <div className="max-h-44 overflow-auto">{entries.map(f => <details key={f.path}><summary>{f.path}</summary><pre>{f.content}</pre></details>)}</div>
        </details>
        <input type="password" autoComplete="off" aria-label="GitHub token" name="token" required placeholder="GitHub token with repository and workflow access" className={field} />
        <Button type="submit" loading={busy}>{repo ? 'Retry publication' : 'Create private repository and open PR'}</Button>
      </form>
    ) : <div className="space-y-2">
      <a className="underline" href={pull.html_url} target="_blank" rel="noreferrer">Review and merge pull request</a>
      <p>After merging, connect the private repository in Render and review service costs before provisioning.</p>
      <a href={'https://render.com/deploy?repo=' + encodeURIComponent(repo.html_url)} target="_blank" rel="noreferrer" className="underline">Deploy to Render</a>
    </div>}
    {repo && <a className="block underline" href={repo.html_url} target="_blank" rel="noreferrer">{repo.full_name}</a>}
    <details>
      <summary className="cursor-pointer font-medium">Manage an existing Render service</summary>
      <form name="render" onSubmit={submit} className="mt-3 space-y-2">
        <input aria-label="Render service ID" className={field} required placeholder="srv-..." value={service}
          onChange={e => { setService(e.target.value); setDeploys([]); setDiagnostics(null); }} disabled={busy} />
        <input type="password" required autoComplete="off" aria-label="Render API key" name="token" className={field} placeholder="Render API key for this request" />
        <Button type="submit" value="status" disabled={busy}>Refresh history</Button>
        <Button variant="secondary" type="submit" value="deploy" disabled={busy}>Deploy latest commit</Button>
        <Button type="submit" variant="secondary" value="logs" disabled={busy}>Load service logs</Button>
        {diagnostics && <div className="rounded-lg bg-canvas p-3">
          <p>Service {diagnostics.suspended === 'suspended' ? 'suspended' : 'active'} &middot; Health check {diagnostics.healthPath || 'unconfigured'}</p>
          <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap text-xs">{diagnostics.logs.map(row => [row.timestamp, row.message].join(' ')).join('\n') || 'No recent logs'}</pre>
        </div>}
        {deploys.map(d => <div key={d.id} className="flex flex-wrap items-center gap-2">
          <a className="underline" target="_blank" rel="noreferrer" href={'https://dashboard.render.com/web/' + service + '/deploys/' + d.id}>{d.status} &middot; {d.id}</a>
          {d.commit && d.status === 'deactivated' && <button type="submit" value={d.commit} disabled={busy}
            onClick={e => { if (!window.confirm('Redeploy commit ' + d.commit + '?')) e.preventDefault(); }}>Roll back to {d.commit.slice(0, 8)}</button>}
        </div>)}
      </form>
    </details>
    {error && <p role="alert" className="text-rose-800">{error}</p>}
  </section>;
}
