import { lazy, Suspense, useEffect, useState } from 'react';
import {
  Copy,
  Download,
  FileCode2,
  Check,
  Pencil,
  Eye,
  Save,
  RotateCcw,
  Sparkles,
  Loader2,
  X,
} from 'lucide-react';
import { projectsApi } from '../../api/projects';
import { useToast } from '../../context/ToastContext';
import { cn, copyText, downloadTextFile } from '../../lib/utils';
import Badge from '../ui/Badge';
import Button from '../ui/Button';

const SourceEditor = lazy(() => import('./SourceEditor'));

const LANG_LABELS = {
  javascript: 'JavaScript',
  js: 'JavaScript',
  jsx: 'JSX',
  typescript: 'TypeScript',
  ts: 'TypeScript',
  tsx: 'TSX',
  python: 'Python',
  py: 'Python',
  html: 'HTML',
  css: 'CSS',
  json: 'JSON',
  markdown: 'Markdown',
  md: 'Markdown',
  sql: 'SQL',
  yaml: 'YAML',
  yml: 'YAML',
  shell: 'Shell',
  sh: 'Shell',
  docker: 'Docker',
};

const QUICK_ASSIST = [
  { key: 'refactor', label: 'Refactor' },
  { key: 'fix', label: 'Fix bugs' },
  { key: 'tests', label: 'Generate tests' },
  { key: 'document', label: 'Add docs' },
];

export default function FileViewer({ projectId, file, canEdit = false, onSave, initialInstruction = '' }) {
  const toast = useToast();
  const [copied, setCopied] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(file?.content ?? '');
  const [base, setBase] = useState(file?.content ?? '');
  const [saving, setSaving] = useState(false);

  const [assistOpen, setAssistOpen] = useState(Boolean(initialInstruction));
  const [instruction, setInstruction] = useState(initialInstruction);
  const [assisting, setAssisting] = useState(false);
  const [proposal, setProposal] = useState(null);

  useEffect(() => {
    if (draft === base && file?.content !== base) {
      setDraft(file?.content ?? '');
      setBase(file?.content ?? '');
      setProposal(null);
    }
  }, [file?.content, draft, base]);

  if (!file) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 p-10 text-center">
        <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-inset text-muted">
          <FileCode2 className="h-6 w-6" />
        </div>
        <p className="font-semibold text-ink">Select a file to view or edit</p>
        <p className="max-w-xs text-sm text-muted">
          Pick a file from the explorer to inspect code, edit inline, or launch the AI File Copilot.
        </p>
      </div>
    );
  }

  const dirty = draft !== base;

  const copy = async () => {
    if (await copyText(draft)) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } else {
      toast.error('Copy failed', 'Clipboard unavailable in this browser.');
    }
  };

  const download = () => {
    const name = file.path.split('/').pop() || 'file.txt';
    downloadTextFile(draft, name);
    toast.success('Downloaded', name);
  };

  const handleSave = async () => {
    if (!onSave || !dirty || !canEdit || saving) return;
    setSaving(true);
    try {
      await onSave(file.path, draft, base);
      setBase(draft);
      setEditing(false);
    } catch {
      // The workspace reports the save error. Keep the draft available.
    } finally {
      setSaving(false);
    }
  };

  const runAssist = async (action, customInstruction = '') => {
    if (!projectId || assisting) return;
    setAssisting(true);
    setProposal(null);
    try {
      const res = await projectsApi.fileAiAssist(projectId, {
        path: file.path,
        content: draft,
        action,
        base,
        instruction: customInstruction,
      });
      setProposal(res);
    } catch (err) {
      toast.error('AI Copilot failed', err.message);
    } finally {
      setAssisting(false);
    }
  };

  const applyProposal = async () => {
    if (!proposal || !onSave || !canEdit || saving) return;
    setSaving(true);
    try {
      await onSave(proposal.suggestedPath, proposal.updatedContent, proposal.base);
      if (proposal.suggestedPath === file.path) {
        setDraft(proposal.updatedContent);
        setBase(proposal.updatedContent);
      }
      setProposal(null);
      setAssistOpen(false);
      toast.success('AI change applied', proposal.suggestedPath);
    } catch {
      // Keep the proposal visible after a save conflict.
    } finally {
      setSaving(false);
    }
  };

  const displayContent = draft;
  const codeLines = displayContent.split('\n');

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface/70 px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <FileCode2 className="h-4 w-4 shrink-0 text-accent-soft" />
          <span className="truncate font-mono text-sm text-ink">{file.path}</span>
          {dirty && <Badge tone="amber">Unsaved</Badge>}
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
          {file.language && (
            <span className="hidden rounded-md bg-inset px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-muted sm:block">
              {LANG_LABELS[file.language] || file.language}
            </span>
          )}
          <span className="hidden text-[11px] text-muted sm:block">{codeLines.length} lines</span>

          {canEdit && (
            <>
              <button
                type="button"
                onClick={() => setAssistOpen((v) => !v)}
                className={cn(
                  'inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors',
                  assistOpen
                    ? 'border-accent/50 bg-accent/15 text-accent-soft'
                    : 'border-line bg-inset text-muted hover:text-ink'
                )}
              >
                <Sparkles className="h-3.5 w-3.5" /> AI Copilot
              </button>
              <button
                type="button"
                onClick={() => setEditing((v) => !v)}
                className={cn(
                  'inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors',
                  editing
                    ? 'border-accent/50 bg-accent/15 text-accent-soft'
                    : 'border-line bg-inset text-muted hover:text-ink'
                )}
              >
                {editing ? <Eye className="h-3.5 w-3.5" /> : <Pencil className="h-3.5 w-3.5" />}
                {editing ? 'Preview' : 'Edit'}
              </button>
              {dirty && (
                <>
                  <button
                    type="button"
                    onClick={() => { setDraft(file.content); setBase(file.content); setProposal(null); }}
                    className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs text-muted hover:bg-hover hover:text-ink"
                    title="Revert changes"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                  </button>
                  <Button size="sm" onClick={handleSave} loading={saving}>
                    <Save className="h-3.5 w-3.5" /> Save
                  </Button>
                </>
              )}
            </>
          )}

          <button
            type="button"
            onClick={copy}
            className="rounded-md p-1.5 text-muted transition-colors hover:bg-hover hover:text-ink"
            aria-label="Copy file"
          >
            {copied ? <Check className="h-4 w-4 text-emerald-800" /> : <Copy className="h-4 w-4" />}
          </button>
          <button
            type="button"
            onClick={download}
            className="rounded-md p-1.5 text-muted transition-colors hover:bg-hover hover:text-ink"
            aria-label="Download file"
          >
            <Download className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* AI Copilot Bar */}
      {assistOpen && (
        <div className="space-y-3 border-b border-line bg-inset/70 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="flex items-center gap-1.5 text-xs font-bold text-ink">
              <Sparkles className="h-3.5 w-3.5 text-accent-soft" />
              AI File Copilot
            </span>
            {QUICK_ASSIST.map((item) => (
              <button
                key={item.key}
                type="button"
                disabled={assisting}
                onClick={() => runAssist(item.key)}
                className="rounded-full border border-line bg-surface px-2.5 py-1 text-[11px] font-medium text-muted transition-colors hover:border-accent/40 hover:text-ink disabled:opacity-50"
              >
                {item.label}
              </button>
            ))}
            <button
              type="button"
              onClick={() => {
                setAssistOpen(false);
                setProposal(null);
              }}
              aria-label="Close AI Copilot"
              className="ml-auto rounded p-1 text-muted hover:bg-hover hover:text-ink"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (instruction.trim()) runAssist('custom', instruction.trim());
            }}
            className="flex gap-2"
          >
            <input
              value={instruction}
              onChange={(e) => setInstruction(e.target.value)}
              placeholder="Ask AI to modify this file (e.g. add Zod validation or optimize query)…"
              className="input-field py-1.5 text-xs"
            />
            <Button type="submit" size="sm" loading={assisting} disabled={!instruction.trim() || assisting}>
              Run
            </Button>
          </form>

          {assisting && (
            <p className="flex items-center gap-2 text-xs text-muted">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" />
              Generating proposed edit…
            </p>
          )}

          {proposal && (
            <div className="space-y-2 rounded-xl border border-accent/30 bg-surface p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <p className="text-xs font-semibold text-ink">{proposal.explanation}</p>
                  <p className="font-mono text-[11px] text-muted">
                    Target: {proposal.suggestedPath}
                    {proposal.suggestedPath !== file.path && ' (will create new file)'}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Button size="sm" variant="ghost" onClick={() => setProposal(null)}>
                    Discard
                  </Button>
                  <Button size="sm" onClick={applyProposal} loading={saving}>
                    <Check className="h-3.5 w-3.5" /> Apply change
                  </Button>
                </div>
              </div>
              <pre className="max-h-48 overflow-auto rounded-lg border border-line bg-canvas p-3 font-mono text-[11.5px] leading-relaxed text-ink">
                <code>{proposal.diff ? proposal.diff.split('\n').map((line, index) => (
                  <span key={index} className={cn('block', line.startsWith('+') && 'bg-emerald-100 text-emerald-900', line.startsWith('-') && 'bg-rose-100 text-rose-900')}>{line}</span>
                )) : proposal.updatedContent}</code>
              </pre>
            </div>
          )}
        </div>
      )}

      {/* Body */}
      {editing ? (
        <Suspense fallback={<p className="p-4 text-sm">Loading editor...</p>}>
          <SourceEditor path={file.path} value={draft} disabled={!canEdit || saving || assisting}
            onChange={value => { setProposal(null); setDraft(value); }} onSave={handleSave} />
        </Suspense>
      ) : (
        <div className="min-h-0 flex-1 overflow-auto bg-canvas/60">
          <table className="w-full border-collapse font-mono text-[12.5px] leading-relaxed">
            <tbody>
              {codeLines.map((line, i) => (
                <tr key={i} className="hover:bg-hover/40">
                  <td className="w-12 select-none border-r border-line/60 px-3 py-0.5 text-right text-[11px] text-muted/70">
                    {i + 1}
                  </td>
                  <td className="whitespace-pre px-4 py-0.5 text-ink">{line || ' '}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
