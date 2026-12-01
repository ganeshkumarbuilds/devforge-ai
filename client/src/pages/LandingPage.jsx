import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Layers3, Workflow } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { AGENTS } from '../lib/agents';

const stages = [
  { name: 'Plan', roles: AGENTS.slice(0, 2) },
  { name: 'Build', roles: AGENTS.slice(2, 5) },
  { name: 'Verify', roles: AGENTS.slice(5, 6) },
  { name: 'Deliver', roles: AGENTS.slice(6) },
];

export default function LandingPage() {
  const { isAuthenticated } = useAuth();
  const [stage, setStage] = useState(stages[0]);
  const destination = isAuthenticated ? '/app/dashboard' : '/register';
  return (
    <main className="min-h-screen bg-[#f7f8f4] text-[#19251f]">
      <header className="mx-auto flex max-w-6xl items-center justify-between border-b border-[#ced6cd] px-6 py-6">
        <span className="flex items-center gap-2 text-xl font-bold tracking-tight"><Layers3 /> DevForge</span>
        <Link className="text-sm font-semibold underline-offset-4 hover:underline" to={isAuthenticated ? destination : '/login'}>{isAuthenticated ? 'Workspace' : 'Sign in'}</Link>
      </header>
      <section className="mx-auto grid max-w-6xl items-center gap-14 px-6 py-16 lg:min-h-[72vh] lg:grid-cols-2 lg:py-24">
        <div>
          <h1 className="max-w-xl text-5xl font-semibold leading-[1.02] tracking-[-.06em] sm:text-7xl">Build software with a team of AI agents.</h1>
          <p className="my-7 max-w-md text-lg leading-relaxed text-[#506356]">Describe your project. Follow each handoff from the first specification to tested code, documentation and deployment files.</p>
          <Link to={destination} className="inline-flex items-center gap-4 rounded-lg bg-[#214e39] px-5 py-3 font-semibold text-white transition-colors hover:bg-[#163b2a]">{isAuthenticated ? 'Open workspace' : 'Create a workspace'} <ArrowRight size={18} /></Link>
        </div>
        <section className="overflow-hidden rounded-2xl border border-[#ccd4cb] bg-white shadow-sm" aria-label="Explore the agent workflow">
          <h2 className="flex items-center gap-3 border-b border-[#e1e6df] px-6 py-5 font-semibold"><Workflow size={20} /> Agent workflow</h2>
          <div className="grid grid-cols-4 gap-1 px-5 pt-5">
            {stages.map(item => <button key={item.name} type="button" aria-pressed={stage === item} onClick={() => setStage(item)} className={`rounded-md py-2 text-sm font-medium transition-colors ${stage === item ? 'bg-[#deecdf] text-[#20452c]' : 'text-[#53655a] hover:bg-[#f2f5f0]'}`}>{item.name}</button>)}
          </div>
          <ul key={stage.name} className="min-h-[250px] divide-y divide-[#e2e8e1] px-6 py-2" aria-live="polite">
            {stage.roles.map(agent => <li key={agent.role} className="py-4"><h3 className="font-semibold">{agent.displayName}</h3><p className="mt-1 text-sm text-[#526258]">{agent.blurb}</p></li>)}
          </ul>
        </section>
      </section>
    </main>
  );
}
