import { useEffect, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import {
  Wand2,
  X,
  Layers,
  Code2,
  Database,
  LayoutTemplate,
  Sparkles,
  Cpu,
  Check,
  Globe,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { aiApi } from '../../api/projects';
import Button from '../ui/Button';
import Badge from '../ui/Badge';
import { cn } from '../../lib/utils';

const STACK_PRESETS = [
  { label: 'Auto', icon: Layers, value: '' },
  { label: 'React + Express', icon: LayoutTemplate, value: 'React + Express' },
  { label: 'Next.js + Prisma', icon: Code2, value: 'Next.js + Prisma' },
  { label: 'Single HTML', icon: Code2, value: 'Single HTML' },
  { label: 'Custom stack', icon: Layers, value: 'custom' },
  { label: 'Full Stack TS', icon: Database, value: 'TypeScript Full Stack' },
];

export default function PromptEditor({ onSubmit, loading, disabled, compact = false }) {
  const [prompt, setPrompt] = useState('');
  const { user } = useAuth();
  const toast = useToast();
  const savedStack = user?.settings?.defaultStack || '';
  const [stack, setStack] = useState(STACK_PRESETS.some(preset => preset.value === savedStack) ? savedStack : 'custom');

  const [customStack, setCustomStack] = useState(savedStack);
  const [models, setModels] = useState([]);
  const [selectedModel, setSelectedModel] = useState(user?.settings?.defaultModel || '');
  const [enhancing, setEnhancing] = useState(false);
  const activeEnhancement = useRef(null);
  const [received, setReceived] = useState(0);
  useEffect(() => () => activeEnhancement.current?.abort(), []);
  const [blueprint, setBlueprint] = useState(null);

  useEffect(() => {
    if (compact) return;
    aiApi
      .models()
      .then((data) => {
        setModels(data.models || []);
        setSelectedModel((prev) => prev || user?.settings?.defaultModel || data.defaultModel || '');
      })
      .catch(() => {});
  }, [compact, user?.settings?.defaultModel]);

  const requestedStack = stack === 'custom' ? customStack.trim() : stack;
  const ready = prompt.trim().length >= 10 && (stack !== 'custom' || Boolean(requestedStack));

  const handleSubmit = () => {
    if (!ready || loading || disabled || enhancing) return;
    onSubmit({
      prompt: prompt.trim(),
      stack: requestedStack,
      model: selectedModel || undefined,
      blueprint: blueprint || undefined,
    });
  };

  const handleEnhance = async () => {
    if (enhancing || disabled || prompt.trim().length < 5) return;
    const controller = new AbortController();
    activeEnhancement.current = controller;
    setReceived(0);
    setEnhancing(true);
    try {
      const res = await aiApi.enhancePrompt({
        prompt: prompt.trim(),
        stack: requestedStack || 'Auto',
        model: selectedModel || undefined,
      }, controller.signal, setReceived);
      if (controller.signal.aborted) return;
      setBlueprint(res.blueprint);
      toast.success('Engineering blueprint ready', 'Review entities and routes before generating.');
    } catch (err) {
      if (!controller.signal.aborted) toast.error('Blueprint generation failed', err.message);
    } finally {
      activeEnhancement.current = null;
      setEnhancing(false);
    }
  };

  const applyBlueprintPrompt = () => {
    if (!blueprint?.enhancedPrompt) return;
    setPrompt(blueprint.enhancedPrompt);
    if (blueprint.recommendedStack && !requestedStack) {
      const preset = STACK_PRESETS.find((p) => p.value === blueprint.recommendedStack);
      if (preset) {
        setStack(preset.value);
      } else {
        setStack('custom');
        setCustomStack(blueprint.recommendedStack);
      }
    }
    toast.success('Blueprint applied to prompt');
  };

  const examples = compact
    ? ['A todo app with a clean UI']
    : [
        'A team task board with Kanban columns, drag-and-drop, and real-time sync',
        'A personal finance tracker that imports CSV and shows spending analytics',
        'A developer notes app with Markdown, syntax highlighting and full-text search',
      ];

  return (
    <div className={cn('card-surface overflow-hidden', !compact && 'p-6 sm:p-8')}>
      <div className={cn('flex items-center gap-3', compact ? 'mb-3' : 'mb-5')}>
        <div className={cn('flex items-center justify-center rounded-xl bg-accent/15 text-accent-soft', compact ? 'h-9 w-9' : 'h-11 w-11')}>
          <Wand2 className={compact ? 'h-4.5 w-4.5 h-[18px] w-[18px]' : 'h-5 w-5'} />
        </div>
        <div>
          <h3 className={cn('font-bold text-ink', compact ? 'text-base' : 'text-xl')}>Describe your app</h3>
          <p className="text-xs text-muted">Tell the AI engineering team what to build.</p>
        </div>
      </div>

      <textarea
        aria-label="Project description"
        maxLength={8000}
        value={prompt}
        onChange={(e) => { setPrompt(e.target.value); setBlueprint(null); activeEnhancement.current?.abort(); }}
        onKeyDown={(e) => {
          if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') handleSubmit();
        }}
        rows={compact ? 3 : 5}
        placeholder="e.g. Build a real-time chat app with rooms, private messages, emoji reactions and user profiles. React frontend, Node backend, SQLite database, with deployment config."
        className="input-field w-full resize-none leading-relaxed"
      />

      {!compact && (
        <div className="mt-3 flex flex-wrap gap-2">
          {examples.map((ex) => (
            <button
              key={ex}
              type="button"
              onClick={() => { setPrompt(ex); setBlueprint(null); activeEnhancement.current?.abort(); }}
              className="rounded-full border border-line bg-inset/70 px-3 py-1.5 text-xs text-muted transition-colors hover:border-accent/40 hover:text-ink"
            >
              {ex}
            </button>
          ))}
        </div>
      )}

      <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap gap-2">
          {STACK_PRESETS.map(({ label, icon: Icon, value }) => (
            <button
              key={label}
              type="button"
              aria-pressed={stack === value}
              onClick={() => { setStack(value); setBlueprint(null); activeEnhancement.current?.abort(); }}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-medium transition-all duration-200',
                stack === value
                  ? 'border-accent/60 bg-accent/15 text-accent-soft'
                  : 'border-line bg-inset/60 text-muted hover:border-line hover:text-ink'
              )}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!compact && models.length > 0 && (
            <label className="flex items-center gap-1.5 rounded-xl border border-line bg-inset/70 px-2.5 py-1.5 text-xs text-muted">
              <Cpu className="h-3.5 w-3.5 text-accent-soft" />
              <select
                aria-label="AI model"
                value={selectedModel}
                onChange={(e) => setSelectedModel(e.target.value)}
                className="max-w-[170px] bg-transparent font-medium text-ink focus:outline-none"
              >
                {selectedModel && !models.some((m) => m.id === selectedModel) && (
                  <option value={selectedModel}>{selectedModel}</option>
                )}
                {models.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
            </label>
          )}

          {!compact && (
            <Button
              type="button"
              variant="secondary"
              size="lg"
              onClick={handleEnhance}
              loading={enhancing}
              disabled={disabled || prompt.trim().length < 5}
            >
              <Sparkles className="h-4 w-4" />
              Enhance Blueprint
            </Button>
          )}

          <Button
            onClick={handleSubmit}
            loading={loading}
            disabled={disabled || enhancing || !ready}
            size="lg"
            className="sm:self-auto"
          >
            <Wand2 className="h-4 w-4" />
            Generate project
          </Button>
        </div>
      </div>

      {enhancing && (
        <div className="mt-3 flex items-center justify-between gap-3 text-sm">
          <span role="status" className="text-muted">{received ? 'Drafting blueprint (' + received.toLocaleString() + ' characters received)' : 'Waiting for the model...'}</span>
          <button type="button" className="font-semibold text-accent" onClick={() => activeEnhancement.current?.abort()}>Cancel</button>
        </div>
      )}
      {stack === 'Single HTML' && (
        <p className="mt-3 text-sm text-muted">One frontend agent creates a self-contained page with inline CSS and JavaScript. Preview it here or download the HTML for static hosting.</p>
      )}
      {blueprint && (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          className="mt-4 space-y-3 rounded-2xl border border-accent/30 bg-inset/70 p-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-accent-soft" />
              <span className="text-sm font-bold text-ink">{blueprint.title || 'Architecture Blueprint'}</span>
              {blueprint.recommendedStack && <Badge tone="violet">{blueprint.recommendedStack}</Badge>}
            </div>
            <div className="flex items-center gap-2">
              <Button type="button" size="sm" variant="secondary" onClick={applyBlueprintPrompt}>
                <Check className="h-3.5 w-3.5" /> Use enhanced prompt
              </Button>
              <button
                type="button"
                onClick={() => setBlueprint(null)}
                aria-label="Dismiss blueprint"
                className="rounded-lg p-1 text-muted hover:bg-hover hover:text-ink"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          <p className="text-xs leading-relaxed text-muted">{blueprint.enhancedPrompt}</p>

          {blueprint.architecture && (
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
              {Object.entries(blueprint.architecture).map(([layer, desc]) => (
                <div key={layer} className="rounded-xl border border-line bg-surface p-2.5">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-muted">{layer}</p>
                  <p className="mt-0.5 text-xs text-ink">{desc}</p>
                </div>
              ))}
            </div>
          )}

          <div className="grid gap-3 md:grid-cols-2">
            {blueprint.entities?.length > 0 && (
              <div className="rounded-xl border border-line bg-surface p-3">
                <p className="mb-1.5 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-muted">
                  <Database className="h-3.5 w-3.5 text-accent-soft" /> Data Entities
                </p>
                <div className="space-y-1.5">
                  {blueprint.entities.slice(0, 5).map((ent, i) => (
                    <div key={i} className="text-xs">
                      <span className="font-semibold text-ink">{ent.name}:</span>{' '}
                      <span className="font-mono text-[11px] text-muted">
                        {(ent.fields || []).join(', ')}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {blueprint.apiEndpoints?.length > 0 && (
              <div className="rounded-xl border border-line bg-surface p-3">
                <p className="mb-1.5 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-muted">
                  <Globe className="h-3.5 w-3.5 text-accent-soft" /> Planned API Routes
                </p>
                <div className="space-y-1">
                  {blueprint.apiEndpoints.slice(0, 6).map((ep, i) => (
                    <div key={i} className="flex items-center gap-2 text-xs">
                      <Badge tone="blue">{ep.method}</Badge>
                      <code className="font-mono text-[11px] text-ink">{ep.path}</code>
                      <span className="truncate text-[11px] text-muted">{ep.purpose}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </motion.div>
      )}

      {stack === 'custom' && (
        <label className="mt-4 block text-sm font-medium text-ink">
          Requested technologies
          <input className="input-field mt-2" value={customStack} maxLength={100}
            placeholder="For example, Vue with FastAPI and PostgreSQL"
            onChange={event => { setCustomStack(event.target.value); setBlueprint(null); activeEnhancement.current?.abort(); }} />
          <span className="mt-1 block text-xs text-muted">Include your preferred framework, database and setup requirements.</span>
        </label>
      )}
      <p className="mt-3 text-xs text-muted">
        {prompt.trim().length < 10
          ? `Minimum 10 characters — ${prompt.trim().length}/10`
          : 'Press Ctrl+Enter to generate'}
      </p>

      {disabled && (
        <motion.div
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          className="mt-4 flex items-center gap-3 rounded-xl border border-amber-500/25 bg-amber-500/10 p-3.5 text-sm text-amber-800"
        >
          <div className="flex h-5 w-5 shrink-0 items-center justify-center">
            <X className="h-4 w-4" />
          </div>
          <p>
            OpenRouter is not configured. Add your API key in{' '}
            <code className="rounded bg-inset px-1.5 py-0.5 font-mono text-xs">server/.env</code> and restart the
            server.
          </p>
        </motion.div>
      )}
    </div>
  );
}
