import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Activity, Files, GitCompare, MonitorPlay, Package, ScanLine, MessagesSquare } from 'lucide-react';
import { apiFetch } from '../../api/client';

const metrics = [
  ['projects', 'Projects'],
  ['verifiedProjects', 'Verified builds'],
  ['activeBuilds', 'Builds in progress'],
  ['agentRuns', 'Agent handoffs'],
  ['files', 'Source files'],
  ['downloads', 'ZIP handoffs'],
];

const features = [
  [Activity, 'Follow the build', 'Watch agents exchange work, track progress and read the build console as files arrive.'],
  [Files, 'Explore the source', 'Browse the file tree, inspect generated code and launch a preview from the project workspace.'],
  [ScanLine, 'Validate and repair', 'Inspect build checks, review failures and request a repair for a specific layer or the whole project.'],
  [GitCompare, 'Compare versions', 'Save a snapshot, inspect file differences and restore an earlier version.'],
  [MessagesSquare, 'Work through an idea', 'Keep engineering conversations in the AI workspace and revisit earlier discussions.'],
  [MonitorPlay, 'Run a live demo', 'Launch the validated project in an isolated browser preview and follow its runtime logs as it starts.'],
  [Package, 'Export the handoff', 'Download a verified ZIP with the requested stack layout, every generated file and a checksum manifest.'],
];

export default function PlatformOverview({ authenticated }) {
  const [snapshot, setSnapshot] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    let timer;
    async function refresh() {
      try {
        const result = await apiFetch('/public/overview');
        if (active) {
          setSnapshot(previous => result.counts ? result : { ...previous, tools: result.tools });
          setFailed(!result.counts);
        }
      } catch {
        if (active) setFailed(true);
      } finally {
        if (active) timer = setTimeout(refresh, 30000);
      }
    }
    refresh();
    return () => { active = false; clearTimeout(timer); };
  }, []);

  const timestamp = snapshot?.updatedAt && new Date(snapshot.updatedAt).toLocaleTimeString();
  return (
    <>
      <section id="activity" className="bg-[#203e30] text-white">
        <div className="mx-auto max-w-6xl px-6 py-14">
          <div className="flex flex-wrap items-baseline justify-between gap-3">
            <h2 className="text-3xl font-semibold tracking-tight">Platform activity</h2>
            <p role="status" className="text-sm text-[#c4d8c9]">
              {failed ? 'Refresh unavailable. Retrying shortly.' : <><span className="mr-2 inline-block h-2 w-2 rounded-full bg-emerald-300 motion-safe:animate-pulse" />Live platform data, refreshes every 30 seconds.</>}
              {timestamp && ` Last updated at ${timestamp}.`}
            </p>
          </div>
          <dl className="mt-8 grid grid-cols-2 gap-6 sm:grid-cols-3 lg:grid-cols-6">
            {metrics.map(([key, label]) => <div key={key} className="flex flex-col-reverse border-t border-white/25 pt-4 transition-transform duration-300 hover:-translate-y-1">
              <dt className="mt-2 text-sm text-[#d4e0d7]">{label}</dt>
              <dd className="text-3xl font-semibold tabular-nums tracking-tight sm:text-4xl">{snapshot?.counts ? (snapshot.counts[key] ?? 0).toLocaleString() : '-'}</dd>
            </div>)}
          </dl>
        </div>
      </section>
      <section id="features" className="mx-auto max-w-6xl px-6 py-16">
        <h2 className="text-4xl font-semibold tracking-tight">Inside the workspace</h2>
        <div className="mt-10 grid gap-x-10 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
          {features.map(([Icon, title, description]) => <article key={title} className="border-t border-line pt-5">
            <Icon size={22} aria-hidden="true" className="text-accent-soft" />
            <h3 className="mb-2 mt-4 text-xl font-semibold">{title}</h3>
            <p className="leading-relaxed text-muted">{description}</p>
          </article>)}
        </div>
      </section>
      <section id="tools" className="border-t border-line bg-white">
        <div className="mx-auto max-w-6xl px-6 py-16">
          <div className="flex flex-wrap items-baseline justify-between gap-4">
            <h2 className="text-4xl font-semibold tracking-tight">AI tool library</h2>
            <Link to={authenticated ? '/app/ai-tools' : '/register'} className="font-semibold text-accent underline underline-offset-4">Explore tools</Link>
          </div>
          <div className="mt-8 grid gap-x-12 sm:grid-cols-2">
            {snapshot?.tools.map(tool => <details key={tool.id} className="border-b border-line py-4">
              <summary className="cursor-pointer font-semibold">{tool.name} <span className="ml-2 text-xs font-normal text-muted">{tool.categoryLabel}</span></summary>
              <p className="mt-3 text-sm text-muted">{tool.tagline}</p>
            </details>)}
          </div>
          {!snapshot && <p className="text-sm text-muted">{failed ? 'Tool directory temporarily unavailable.' : 'Loading tool directory…'}</p>}
        </div>
      </section>
    </>
  );
}
