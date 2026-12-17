import { standalonePreview } from '../lib/standalonePreview';
import { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { motion, AnimatePresence } from 'framer-motion';
import {
  ArrowLeft,
  Download,
  FileText,
  FileDown,
  RefreshCw,
  Trash2,
  Pencil,
  Check,
  X,
  Loader2,
  Cpu,
  Building2,
  CheckCircle2,
  XCircle,
  FileCode2,
  Terminal,
  LayoutGrid,
  Activity,
  History,
  MonitorPlay,
  Rocket,
  ShieldCheck,
  ShieldAlert,
  Wrench,
  Wand2,
  Network,
  Sparkles,
} from 'lucide-react';
import { projectsApi } from '../api/projects';
import { reviewsApi } from '../api/reviews';
import { useToast } from '../context/ToastContext';
import { apiStream } from '../api/client';
import { downloadArtifact } from '../api/projects';
import { cn, formatDateTime } from '../lib/utils';
import AgentPipeline from '../components/project/AgentPipeline';
import ProgressTimeline from '../components/project/ProgressTimeline';
import FileExplorer from '../components/project/FileExplorer';
import FileViewer from '../components/project/FileViewer';
import ArchitectureGraph from '../components/project/ArchitectureGraph';
import Console from '../components/project/Console';
import ActivityLog from '../components/project/ActivityLog';
import VersionsPanel from '../components/project/VersionsPanel';
import PreviewPanel from '../components/project/PreviewPanel';
import DeploymentModal from '../components/project/DeploymentModal';
import Badge from '../components/ui/Badge';
import Button from '../components/ui/Button';
import Modal from '../components/ui/Modal';
import { FullPageLoader } from '../components/ui/Spinner';

const TABS = [
  { key: 'overview', label: 'Build', icon: LayoutGrid },
  { key: 'architecture', label: 'Architecture', icon: Network },
  { key: 'preview', label: 'Preview', icon: MonitorPlay },
  { key: 'files', label: 'Files', icon: FileCode2 },
  { key: 'versions', label: 'Versions', icon: History },
  { key: 'console', label: 'Console', icon: Terminal },
  { key: 'activity', label: 'Activity', icon: Activity },
];

const STATUS_META = {
  running: { tone: 'accent', label: 'Building', icon: Loader2, spin: true },
  validating: { tone: 'amber', label: 'Validating…', icon: Loader2, spin: true },
  recovering: { tone: 'violet', label: 'AI Repairing…', icon: Wand2, spin: true },
  completed: { tone: 'green', label: 'Completed', icon: CheckCircle2 },
  failed: { tone: 'red', label: 'Failed', icon: XCircle },
  validation_failed: { tone: 'red', label: 'Validation Failed', icon: ShieldAlert },
};

const REPAIR_AREAS = [
  { key: 'all', label: 'Entire project', desc: 'Re-run all production agents to fix every failing component' },
  { key: 'backend', label: 'Backend only', desc: 'Fix server routes, controllers and API endpoints' },
  { key: 'frontend', label: 'Frontend only', desc: 'Fix client components, pages and API calls' },
  { key: 'database', label: 'Database only', desc: 'Fix schema, migrations and data layer' },
  { key: 'docs', label: 'Documentation only', desc: 'Regenerate README and documentation files' },
  { key: 'deployment', label: 'Deployment files only', desc: 'Regenerate Dockerfile, CI and hosting config' },
];

const REPAIR_AREA_LABEL = Object.fromEntries(REPAIR_AREAS.map((a) => [a.key, a.label]));

export default function ProjectWorkspace() {
  const { projectId } = useParams();
  return <ProjectView key={projectId} projectId={projectId} />;
}

function ProjectView({ projectId }) {
  const navigate = useNavigate();
  const toast = useToast();

  const [project, setProject] = useState(null);
  const [agents, setAgents] = useState([]);
  const [fileTree, setFileTree] = useState([]);
  const [files, setFiles] = useState([]);
  const [isBuilding, setIsBuilding] = useState(false);
  const [counts, setCounts] = useState({});
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const [logs, setLogs] = useState([]);
  const lastLogIdRef = useRef(null);

  const [selection, setSelection] = useState(null);
  const [tab, setTab] = useState('overview');
  const [selectedFile, setSelectedFile] = useState(null);

  const [editingTitle, setEditingTitle] = useState(false);
  const [titleDraft, setTitleDraft] = useState('');
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deployOpen, setDeployOpen] = useState(false);
  const [rebuilding, setRebuilding] = useState(false);
  const [busyAction, setBusyAction] = useState(null);
  const [validation, setValidation] = useState(null);
  const [validationRunning, setValidationRunning] = useState(false);
  const [validating, setValidating] = useState(false);
  const [validationOpen, setValidationOpen] = useState(false);
  const [repairOpen, setRepairOpen] = useState(false);
  const [repairArea, setRepairArea] = useState('all');
  const [repairing, setRepairing] = useState(false);
  const [repairRunning, setRepairRunning] = useState(false);
  const [repairs, setRepairs] = useState([]);
  const [repairsOpen, setRepairsOpen] = useState(false);
  const [iterateOpen, setIterateOpen] = useState(false);
  const [iteratePrompt, setIteratePrompt] = useState('');
  const [iterateArea, setIterateArea] = useState('all');
  const [iterating, setIterating] = useState(false);
  const [auditing, setAuditing] = useState(false);
  const requestVersion = useRef(0);

  const loadRepairs = useCallback(async () => {
    try {
      const data = await projectsApi.listRepairs(projectId);
      setRepairs(data.repairs || []);
    } catch {
      /* repairs are optional */
    }
  }, [projectId]);

  const load = useCallback(async () => {
    const version = ++requestVersion.current;
    try {
      const data = await projectsApi.get(projectId);
      if (version !== requestVersion.current) return null;
      setProject(data.project);
      setAgents(data.agents || []);
      setFileTree(data.fileTree || []);
      setFiles(data.files || []);
      setIsBuilding(data.isBuilding);
      setCounts(data.counts || {});
      setValidation(data.validation || null);
      setValidationRunning(Boolean(data.validationRunning));
      setRepairRunning(Boolean(data.repairRunning));
      setError(null);
      return data;
    } catch (err) {
      if (version === requestVersion.current) setError(err.message);
      return null;
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  const loadLogs = useCallback(async () => {
    try {
      const data = await projectsApi.logs(projectId, lastLogIdRef.current);
      if (data.logs && data.logs.length) {
        lastLogIdRef.current = data.logs[data.logs.length - 1].id;
        setLogs((prev) => {
          const merged = [...prev];
          const seen = new Set(merged.map((l) => l.id));
          for (const l of data.logs) {
            if (!seen.has(l.id)) {
              merged.push(l);
              seen.add(l.id);
            }
          }
          return merged;
        });
      }
    } catch { /* keep old logs */ }
  }, [projectId]);

  // Keep an idle project quiet. Refresh on user actions, focus or completed work.
  const watching = isBuilding || validationRunning || repairRunning;
  useEffect(() => {
    const refresh = () => { load(); loadLogs(); };
    refresh();
    loadRepairs();
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, [load, loadLogs, loadRepairs]);

  useEffect(() => {
    if (!watching) return;
    const controller = new AbortController();
    let retry;
    let fallback;
    let refreshPending;
    function refresh() {
      clearTimeout(refreshPending);
      if (controller.signal.aborted) return;
      load();
      loadLogs();
    }
    async function connect() {
      let finished = false;
      try {
        await apiStream('/projects/' + projectId + '/events', {
          method: 'GET', signal: controller.signal,
          onEvent(event) {
            if (controller.signal.aborted) return;
            if (event.type === 'finished') {
              finished = true;
              refresh();
              loadRepairs();
            }
            if (event.type !== 'agent') return;
            const next = event.agent;
            setAgents(previous => previous.some(agent => agent.id === next.id)
              ? previous.map(agent => agent.id === next.id ? next : agent)
              : [...previous, next]);
            if (next.status !== 'running') {
              clearTimeout(refreshPending);
              refreshPending = setTimeout(refresh, 250);
            }
          },
        });
      } catch {
        // A snapshot catches up if a proxy interrupts the event stream.
      }
      if (!controller.signal.aborted && !finished) {
        refresh();
        retry = setTimeout(connect, 4000);
      }
    }
    connect();
    fallback = setInterval(refresh, 15000);
    return () => {
      controller.abort();
      clearTimeout(retry);
      clearTimeout(refreshPending);
      clearInterval(fallback);
    };
  }, [watching, projectId, load, loadLogs, loadRepairs]);

  const selectedFileObj = useMemo(() => {
    if (!selectedFile) return null;
    return files.find((f) => f.path === selectedFile.path) || null;
  }, [selectedFile, files]);

  const handleDownloadZip = async () => {
    setBusyAction('zip');
    try {
      await downloadArtifact(() => projectsApi.downloadZip(projectId), 'project.zip');
      toast.success('Download started', 'Your project ZIP is on its way.');
    } catch (err) {
      if (err.details && err.details.kind === 'validation') {
        setValidation(err.details.report);
        setValidationOpen(true);
        toast.error('Validation required', 'Run Check source before downloading this ZIP.');
      } else {
        toast.error('Download failed', err.message);
      }
    } finally {
      setBusyAction(null);
    }
  };

  const handleValidate = async (runtime = false) => {
    if (busy || !hasFiles) return;
    setValidating(true);
    setValidationRunning(true);
    try {
      const data = await projectsApi.validate(projectId, runtime);
      setValidation(data);
      if (!data.ok) {
        toast.error('Check failed', data.issues?.[0]?.detail || 'See the latest report.');
      } else if (data.validated) {
        toast.success('Runtime checked', 'The app started and responded to an HTTP request.');
      } else {
        toast.success('Source checked', 'You can now download the ZIP. Runtime tests were not run.');
      }
    } catch (err) {
      toast.error('Validation failed', err.message);
    } finally {
      setValidating(false);
      setValidationRunning(false);
      load();
      loadLogs();
    }
  };

  const handleRepair = async () => {
    if (busy || !hasFiles) return;
    setRepairing(true);
    setRepairOpen(false);
    try {
      await projectsApi.repair(projectId, repairArea);
      setRepairRunning(true);
      toast.success('Repair started', 'The AI repair agent is fixing the failing components.');
      loadRepairs();
    } catch (err) {
      toast.error('Repair could not start', err.message);
    } finally {
      setRepairing(false);
    }
  };

  const openRepairs = () => {
    setRepairsOpen(true);
    loadRepairs();
  };

  const handleExportDocs = async (format) => {
    setBusyAction(format === 'pdf' ? 'docs-pdf' : 'docs-md');
    try {
      await downloadArtifact(() => projectsApi.exportDocs(projectId, format), 'documentation.md');
      toast.success('Documentation exported', `${format.toUpperCase()} file ready.`);
    } catch (err) {
      toast.error('Export failed', err.message);
    } finally {
      setBusyAction(null);
    }
  };

  const handleExportLogs = async (format) => {
    setBusyAction(format === 'pdf' ? 'logs-pdf' : 'logs-md');
    try {
      await downloadArtifact(() => projectsApi.exportLogs(projectId, format), 'logs.md');
      toast.success('Logs exported', `${format.toUpperCase()} file ready.`);
    } catch (err) {
      toast.error('Export failed', err.message);
    } finally {
      setBusyAction(null);
    }
  };

  const handleRebuild = async (resume = false) => {
    if (busy) return;
    if (resume !== true && hasFiles && !window.confirm('Start a new build? Your current files will be saved in Versions.')) return;
    setRebuilding(true);
    try {
      if (resume === true) await projectsApi.resume(projectId);
      else await projectsApi.rebuild(projectId);
      toast.success(resume === true ? 'Build resumed' : 'Rebuild started');
      setIsBuilding(true);
      setLogs([]);
      lastLogIdRef.current = null;
      load();
    } catch (err) {
      toast.error('Rebuild failed', err.message);
    } finally {
      setRebuilding(false);
    }
  };

  const handleVersionRestored = () => {
    setSelectedFile(null);
    loadLogs();
    load();
  };

  const handleSaveFile = async (path, content, base) => {
    try {
      await projectsApi.saveFile(projectId, path, content, base);
      toast.success('File saved', path);
      await load();
      setSelectedFile({ path, content });
    } catch (err) {
      toast.error('Save failed', err.message);
      throw err;
    }
  };

  const handleCreateFile = async (path) => {
    try {
      const res = await projectsApi.saveFile(projectId, path, '', null);
      toast.success('File created', res.file.path);
      await load();
      setSelectedFile(res.file);
    } catch (err) {
      toast.error('Could not create file', err.message);
    }
  };

  const handleDeleteFile = async (path) => {
    try {
      await projectsApi.deleteFile(projectId, path);
      toast.success('File deleted', path);
      if (selectedFile?.path === path) setSelectedFile(null);
      await load();
    } catch (err) {
      toast.error('Delete failed', err.message);
    }
  };

  const handleIterate = async () => {
    if (busy || iteratePrompt.trim().length < 5) return;
    setIterating(true);
    try {
      await projectsApi.iterate(projectId, {
        prompt: iteratePrompt.trim(),
        area: iterateArea,
      });
      toast.success('AI iteration started', 'Applying your requested changes to the existing codebase.');
      setIterateOpen(false);
      setIteratePrompt('');
      setIsBuilding(true);
      load();
      loadLogs();
    } catch (err) {
      toast.error('Iteration failed', err.message);
    } finally {
      setIterating(false);
    }
  };

  const handleSecurityAudit = async () => {
    if (auditing) return;
    setAuditing(true);
    try {
      const { review } = await reviewsApi.auditProject(projectId);
      toast.success('Security audit started', 'Opening Code Review Studio to view findings.');
      navigate('/app/reviews?review=' + encodeURIComponent(review.id));
    } catch (err) {
      toast.error('Audit failed', err.message);
    } finally {
      setAuditing(false);
    }
  };

  const openFileFromGraph = (path) => {
    const match = files.find((f) => f.path === path);
    if (match) setSelectedFile(match);
    setTab('files');
  };

  const handleDelete = async () => {
    try {
      await projectsApi.remove(projectId);
      toast.success('Project deleted', 'The project was removed.');
      navigate('/app/dashboard');
    } catch (err) {
      toast.error('Delete failed', err.message);
    }
  };

  const saveTitle = async () => {
    const trimmed = titleDraft.trim();
    if (!trimmed) {
      setEditingTitle(false);
      return;
    }
    try {
      const data = await projectsApi.update(projectId, { title: trimmed });
      setProject((p) => ({ ...p, title: data.project.title }));
      toast.success('Title updated');
    } catch (err) {
      toast.error('Update failed', err.message);
    } finally {
      setEditingTitle(false);
    }
  };

  if (loading) return <FullPageLoader label="Loading project…" />;

  if (error || !project) {
    return (
      <div className="flex min-h-[60vh] flex-col items-center justify-center gap-4 text-center">
        <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-rose-500/15 text-rose-800">
          <XCircle className="h-8 w-8" />
        </div>
        <div>
          <h2 className="text-xl font-bold text-ink">Project unavailable</h2>
          <p className="mt-1 text-sm text-muted">{error || 'This project could not be found.'}</p>
        </div>
        <Button onClick={() => navigate('/app/dashboard')} variant="secondary">
          <ArrowLeft className="h-4 w-4" /> Back to dashboard
        </Button>
      </div>
    );
  }

  const meta = STATUS_META[project.status] || STATUS_META.completed;
  const StatusIcon = meta.icon;
  const hasFiles = files.length > 0;
  const workerOffline = project.validationStatus === 'failed' && /runner unavailable/i.test(project.validationError || '');
  const sourceChecked = project.validationStatus === 'source_checked';
  const runtimeFailed = project.validationStatus === 'runtime_failed';
  const exportable = project.validated || sourceChecked || runtimeFailed;
  const hasDockerfile = files.some(file => file.path === 'Dockerfile');
  const page = files.find(file => file.path === 'index.html');
  const standalone = page && !/<(?:script|link)\b[^>]*\b(?:src|href)\s*=/i.test(page.content);
  const busy = watching || validating || repairing || iterating || rebuilding ||
    ['running', 'recovering', 'validating'].includes(project.status);
  const isRecovering = repairRunning || project.status === 'recovering';

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div className="min-w-0">
          <Link
            to="/app/dashboard"
            className="mb-2 inline-flex items-center gap-1.5 text-xs font-medium text-muted transition-colors hover:text-muted"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Dashboard
          </Link>
          <div className="flex flex-wrap items-center gap-3">
            {editingTitle ? (
              <div className="flex items-center gap-2">
                <input
                  value={titleDraft}
                  onChange={(e) => setTitleDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') saveTitle();
                    if (e.key === 'Escape') setEditingTitle(false);
                  }}
                  autoFocus
                  className="input-field w-72 max-w-full text-lg font-bold"
                />
                <button onClick={saveTitle} className="rounded-lg p-2 text-emerald-800 hover:bg-emerald-500/10" aria-label="Save title">
                  <Check className="h-4 w-4" />
                </button>
                <button onClick={() => setEditingTitle(false)} className="rounded-lg p-2 text-muted hover:bg-hover" aria-label="Cancel">
                  <X className="h-4 w-4" />
                </button>
              </div>
            ) : (
              <div className="group flex items-center gap-2">
                <h1 className="truncate text-2xl font-extrabold text-ink">{project.title}</h1>
                <button
                  onClick={() => {
                    setTitleDraft(project.title);
                    setEditingTitle(true);
                  }}
                  className="rounded-lg p-1.5 text-muted opacity-0 transition-all hover:bg-hover hover:text-muted group-hover:opacity-100"
                  aria-label="Edit title"
                >
                  <Pencil className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
          </div>
          <p className="mt-1 text-sm text-muted">
            Created {formatDateTime(project.createdAt)} · {project.description || 'No description'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={meta.tone} dot pulse={isBuilding || project.status === 'validating' || project.status === 'recovering'}>
            <StatusIcon className={cn('mr-1 h-3.5 w-3.5', meta.spin && 'animate-spin')} />
            {isBuilding ? 'Building…' : meta.label}
          </Badge>
          <Badge tone="violet">{project.stack || 'Auto'}</Badge>
          <Badge tone="blue">{counts.downloads ?? 0} downloads</Badge>
          {project.validated ? (
            <Badge tone="green">
              <ShieldCheck className="mr-1 h-3.5 w-3.5" />
              Runtime checked
            </Badge>
          ) : sourceChecked || runtimeFailed ? (
            <Badge tone="blue">Source checked</Badge>
          ) : isRecovering ? (
            <Badge tone="violet">
              <Wand2 className="mr-1 h-3.5 w-3.5 animate-pulse" />
              Auto-repairing
            </Badge>
          ) : project.validationStatus === 'failed' ? (
            <Badge tone="red">
              <ShieldAlert className="mr-1 h-3.5 w-3.5" />
              Check source
            </Badge>
          ) : validationRunning || validating ? (
            <Badge tone="amber">
              <Loader2 className="mr-1 h-3.5 w-3.5 animate-spin" />
              Validating…
            </Badge>
          ) : (
            <Badge tone="slate">
              <ShieldAlert className="mr-1 h-3.5 w-3.5" />
              Not validated
            </Badge>
          )}
        </div>
      </div>

      {validation?.latestRun && project.validationStatus !== 'none' && (
        <section className="card-surface p-5">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="font-semibold text-ink">Latest validation run</h2>
            <span className="text-sm font-medium text-ink">
              {validation.latestRun.steps.filter(step => step.status === 'passed').length} passed
              {validation.latestRun.steps.some(step => step.status === 'skipped') && ' (some checks skipped)'}
            </span>
            <span className="text-xs text-muted">Attempt {validation.latestRun.attempt} &middot; {formatDateTime(validation.latestRun.completedAt)}</span>
          </div>
          <details open={project.validationStatus === 'failed' || runtimeFailed}>
            <summary className="mt-2 cursor-pointer text-sm text-muted">Check details</summary>
            <ol className="mt-2 divide-y divide-line">
            {validation.latestRun.steps.map(step => (
              <li key={step.id} className="flex items-baseline justify-between gap-4 py-2 text-sm">
                <span className="text-ink">{step.name}</span>
                <span className="text-muted">{step.status}{step.durationMs != null && ` \u00b7 ${(step.durationMs / 1000).toFixed(1)} s`}</span>
              </li>
            ))}
            </ol>
          </details>
          {sourceChecked && <p className="mt-3 text-sm text-muted">
            Source checked. Runtime tests have not run. {standalone ? (
              <button type="button" className="font-semibold text-accent underline" onClick={() => setTab('preview')}>Open interactive preview</button>
            ) : 'Follow README.md in the ZIP to run the app locally.'}
          </p>}
          {runtimeFailed && <p className="mt-3 text-sm text-rose-800">
            Source is available. Runtime check failed. {project.validationError}
          </p>}
        </section>
      )}
      {/* Action bar */}
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={handleDownloadZip} loading={busyAction === 'zip'} disabled={!exportable || !hasFiles || busy}>
          <Download className="h-4 w-4" />
          Download ZIP
        </Button>
        <Button variant="secondary" onClick={() => handleExportDocs('markdown')} loading={busyAction === 'docs-md'} disabled={!hasFiles}>
          <FileText className="h-4 w-4" />
          Docs
        </Button>
        <Button variant="secondary" onClick={() => handleExportDocs('pdf')} loading={busyAction === 'docs-pdf'} disabled={!hasFiles}>
          <FileDown className="h-4 w-4" />
          Docs PDF
        </Button>
        <Button variant="secondary" onClick={() => handleExportLogs('markdown')} loading={busyAction === 'logs-md'}>
          <FileDown className="h-4 w-4" />
          Export logs
        </Button>
        <Button variant="secondary" disabled={busy || !hasFiles} onClick={() => setDeployOpen(true)}>
          <Rocket className="h-4 w-4" />
          Deploy
        </Button>
        <Button variant="secondary" onClick={handleRebuild} loading={rebuilding} disabled={busy}>
          <RefreshCw className={cn('h-4 w-4', isBuilding && 'animate-spin')} />
          Rebuild
        </Button>
        <Button variant="secondary" onClick={() => handleValidate()} loading={validating || validationRunning} disabled={busy || !hasFiles}>
          <Wrench className="h-4 w-4" />
          Check source
        </Button>
        <Button variant="secondary" onClick={() => setRepairOpen(true)} loading={repairing} disabled={busy || !hasFiles}>
          <Wand2 className="h-4 w-4" />
          Repair with AI
        </Button>
        <Button variant="secondary" onClick={() => setIterateOpen(true)} disabled={busy || !hasFiles}>
          <Sparkles className="h-4 w-4" />
          Iterate with AI
        </Button>
        <Button variant="secondary" onClick={handleSecurityAudit} loading={auditing} disabled={busy || !hasFiles}>
          <ShieldCheck className="h-4 w-4" />
          Audit
        </Button>
        {repairs.length > 0 && (
          <Button variant="ghost" onClick={openRepairs} className="shrink-0" aria-label="Repair history">
            <History className="h-4 w-4" />
          </Button>
        )}
        <Button variant="danger" disabled={busy} onClick={() => setDeleteOpen(true)} className="ml-auto">
          <Trash2 className="h-4 w-4" />
          Delete
        </Button>
      </div>

      {/* Building banner */}
      <AnimatePresence>
        {isBuilding && (
          <motion.div
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            className="flex items-center gap-3 rounded-2xl border border-accent/30 bg-accent/10 p-4"
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent/20 text-accent-soft">
              <Cpu className="h-5 w-5 animate-pulse" />
            </div>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-ink">Build in progress</p>
              <p className="truncate text-xs text-accent-soft/80">
                {agents.length} agents engaged · streaming live — files and logs update automatically.
              </p>
            </div>
            <Building2 className="hidden h-5 w-5 shrink-0 text-accent-soft/60 sm:block" />
          </motion.div>
        )}
      </AnimatePresence>

      {/* Generation failure banner */}
      {!isBuilding && project.status === 'failed' && (
        <motion.div
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          className="flex items-start gap-3 rounded-2xl border border-rose-500/30 bg-rose-500/10 p-4"
        >
          <XCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-800" />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-rose-800">{project.error?.startsWith('Work stopped') ? 'Interrupted project' : 'Generation failed'}</p>
            <p className="mt-1 text-sm break-words text-rose-800/80">
              {project.error || 'The AI pipeline could not generate this project.'}
            </p>
            <p className="mt-1 text-xs text-rose-800/60">{project.buildPlan ? 'Resume from the last completed agent or rebuild from scratch.' : hasFiles ? 'Choose Check source to inspect your saved files without rebuilding.' : 'Open Console for the full build log.'}</p>
          </div>
          {project.buildPlan && <Button size="sm" onClick={() => handleRebuild(true)} loading={rebuilding}>Resume</Button>}
          <Button variant="danger" size="sm" onClick={handleRebuild} loading={rebuilding}>
            <RefreshCw className="h-4 w-4" /> Rebuild
          </Button>
        </motion.div>
      )}

      {/* Validation in progress banner */}
      {!isBuilding && (validationRunning || validating) && (
        <motion.div
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          className="flex items-center gap-3 rounded-2xl border border-amber-500/30 bg-amber-500/10 p-4"
        >
          <Loader2 className="h-5 w-5 animate-spin text-amber-800" />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-amber-800">Build validation in progress</p>
            <p className="truncate text-xs text-amber-800/70">
              Results will appear as each check finishes.
            </p>
          </div>
        </motion.div>
      )}

      {/* Autonomous recovery banner */}
      {!isBuilding && isRecovering && (
        <motion.div
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          className="flex items-center gap-3 rounded-2xl border border-accent/30 bg-accent/10 p-4"
        >
          <Wand2 className="h-5 w-5 animate-pulse text-accent" />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-accent">AI is automatically repairing this project…</p>
            <p className="truncate text-xs text-accent/70">
              Regenerating the failing components and re-running build validation. Nothing is needed from you — the project is updated as soon as validation passes.
            </p>
          </div>
        </motion.div>
      )}

      {/* Validation failure banner */}
      {!isBuilding && !isRecovering && !validationRunning && !validating && project.validated === false && project.validationStatus === 'failed' && (
        <motion.div
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          className="flex items-start gap-3 rounded-2xl border border-rose-500/30 bg-rose-500/10 p-4"
        >
          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-rose-800" />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-rose-800">{workerOffline ? 'Recheck saved source' : 'Project needs validation'}</p>
            <p className="mt-1 text-sm break-words text-rose-800/80">
              {workerOffline ? 'This earlier run required a Docker worker. Source checks now work independently.' : project.validationError}
            </p>
            <p className="mt-1 text-xs text-rose-800/60">
               {workerOffline
                ? 'Choose Check source to review the saved files and unlock ZIP export without regenerating the project.'
                : 'Review the failed step, edit the source or request an AI repair, then run validation again.'}
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <Button variant="danger" size="sm" onClick={() => handleValidate()} loading={validating || validationRunning}>
                <Wrench className="h-4 w-4" /> Check source
              </Button>
              <Button variant="secondary" size="sm" onClick={() => setRepairOpen(true)} disabled={busy || workerOffline}>
                <Wand2 className="h-4 w-4" /> Repair with AI
              </Button>
              {validation && (
                <Button variant="ghost" size="sm" onClick={() => setValidationOpen(true)}>
                  View report
                </Button>
              )}
            </div>
          </div>
        </motion.div>
      )}

      {/* Tabs */}
      <div className="flex gap-1 overflow-x-auto rounded-xl border border-line bg-surface/60 p-1">
        {TABS.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={cn(
              'flex flex-1 items-center justify-center gap-2 whitespace-nowrap rounded-lg px-4 py-2 text-sm font-medium transition-all duration-200',
              tab === key ? 'bg-accent/15 text-ink shadow-sm' : 'text-muted hover:bg-hover hover:text-ink'
            )}
          >
            <Icon className="h-4 w-4" />
            {label}
            {key === 'console' && logs.length > 0 && (
              <span className="rounded-md bg-inset px-1.5 py-0.5 text-[10px] text-muted">{logs.length}</span>
            )}
          </button>
        ))}
      </div>

      {/* Tab content */}
      <AnimatePresence mode="wait">
        <motion.div
          key={tab}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -8 }}
          transition={{ duration: 0.18 }}
        >
          {tab === 'overview' && (
            <div className="grid gap-6 lg:grid-cols-5">
              <div className="space-y-6 lg:col-span-3">
                {project.buildPlan?.roles && <div className="card-surface p-4 text-sm">
                  <h3 className="mb-2 font-semibold">Build dependencies</h3>
                  <div className="flex flex-wrap items-center gap-2">
                    {project.buildPlan.roles.map(role => <span key={role}
                      className={agents.some(a => a.role === role && a.status === 'completed') ? 'text-emerald-800' : 'text-muted'}>
                      {role.replaceAll('-', ' ')}
                    </span>)}
                  </div>
                </div>}
                <AgentPipeline agents={agents} />
              </div>
              <div className="space-y-6 lg:col-span-2">
                <ProgressTimeline agents={agents} roles={project.buildPlan?.roles} />
                <ActivityLog logs={logs} />
              </div>
            </div>
          )}

          {tab === 'architecture' && (
            <ArchitectureGraph projectId={projectId} onOpenFile={openFileFromGraph} />
          )}

          {tab === 'preview' && !project.validated && (
            <section className="card-surface space-y-3 p-5">
              {standalone && exportable ? (
                <>
                  <h3 className="font-semibold">Standalone HTML preview</h3>
                  <p className="text-sm text-muted">Preview uses temporary storage. Changes reset when you leave this tab.</p>
                  <iframe className="h-[60vh] w-full rounded-xl border bg-white" title="HTML preview"
                    sandbox="allow-scripts" referrerPolicy="no-referrer"
                    srcDoc={standalonePreview(page.content)} />
                </>
              ) : (
                <p className="text-sm text-muted">
                  {exportable ? 'Download the ZIP and follow README.md to run this project locally.' : 'Check the source before previewing or downloading this project.'}
                </p>
              )}
              {hasDockerfile && exportable && (
                <Button onClick={() => handleValidate(true)} loading={validating || validationRunning}
                  disabled={busy}>Run optional Docker checks and preview</Button>
              )}
            </section>
          )}
          {tab === 'preview' && project.validated && (
            <PreviewPanel projectId={projectId} files={files} onInspect={(path, element) => {
              setSelection({ path, instruction: 'Change the ' + element.tag + ' element labelled "' + element.label + '": ' });
              openFileFromGraph(path);
            }} />
          )}

          {tab === 'files' && (
            <div className="grid h-[70vh] gap-0 overflow-hidden rounded-2xl border border-line lg:grid-cols-[280px_1fr]">
              <div className="border-b border-line bg-surface/60 p-3 lg:border-b-0 lg:border-r">
                <FileExplorer
                  fileTree={fileTree}
                  selectedPath={selectedFileObj?.path}
                  onSelect={file => { setSelection(null); setSelectedFile(file); }}
                  fileCount={files.length}
                  canEdit={!busy}
                  onCreateFile={handleCreateFile}
                  onDeleteFile={handleDeleteFile}
                />
              </div>
              <div className="min-w-0 overflow-hidden bg-surface/40">
                <FileViewer
                  projectId={projectId}
                  key={selectedFileObj?.path}
                  file={selectedFileObj}
                  initialInstruction={selection && selection.path === selectedFileObj?.path ? selection.instruction : ''}
                  canEdit={!busy}
                  onSave={handleSaveFile}
                />
              </div>
            </div>
          )}

          {tab === 'versions' && (
            <VersionsPanel projectId={projectId} onRestored={handleVersionRestored} />
          )}

          {tab === 'console' && (
            <div className="h-[70vh]">
              <Console logs={logs} onExport={() => handleExportLogs('markdown')} />
            </div>
          )}

          {tab === 'activity' && (
            <ActivityLog logs={logs} />
          )}
        </motion.div>
      </AnimatePresence>

      {/* Delete modal */}
      <Modal
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title="Delete this project?"
        description="This permanently deletes the project, generated files and logs."
        size="sm"
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleteOpen(false)}>Cancel</Button>
            <Button variant="danger" disabled={busy} onClick={handleDelete}>
              <Trash2 className="h-4 w-4" /> Delete project
            </Button>
          </>
        }
      >
        <p className="text-sm text-muted">
          Are you sure you want to delete <span className="font-semibold text-ink">"{project.title}"</span>? This cannot be undone.
        </p>
      </Modal>

      <DeploymentModal
        projectId={projectId}
        title={project.title}
        source={files}
        validated={project.validated}
        open={deployOpen}
        onClose={() => setDeployOpen(false)}
      />

      {/* Validation report modal */}
      <Modal
        open={validationOpen}
        onClose={() => setValidationOpen(false)}
        title="Build Validation Report"
        description={validation && validation.ok ? 'See the checks performed on the latest source.' : 'Issues found while validating this project.'}
        size="lg"
        footer={
          <>
            <Button variant="ghost" onClick={() => setValidationOpen(false)}>Close</Button>
            {!validation?.ok && (
              <Button variant="danger" onClick={() => handleValidate()} loading={validating || validationRunning}>
                <Wrench className="h-4 w-4" /> Check source
              </Button>
            )}
          </>
        }
      >
        {validation?.ok ? (
          <div className="flex flex-col items-center gap-3 py-6 text-center">
            <ShieldCheck className="h-12 w-12 text-emerald-800" />
            <p className="text-sm text-muted">
              {project.validated ? 'Runtime checks passed. Preview is available.' : 'Source checks passed. Download the ZIP to run the project locally.'}
            </p>
            {typeof validation.attempts === 'number' && (
              <p className="text-xs text-muted">Passed on attempt {validation.attempts}.</p>
            )}
          </div>
        ) : (
          <div className="space-y-4">
            {(!validation?.issues || validation.issues.length === 0) && (
              <p className="text-sm text-muted">No issues reported by the validator.</p>
            )}
            {validation?.issues?.map((issue, idx) => (
              <div key={idx} className="rounded-xl border border-rose-500/20 bg-rose-500/5 p-4">
                <div className="flex items-center gap-2">
                  <ShieldAlert className="h-4 w-4 text-rose-800" />
                  <p className="text-sm font-semibold text-rose-800">{issue.title}</p>
                </div>
                {issue.detail && <p className="mt-1.5 text-sm break-words whitespace-pre-wrap text-muted">{issue.detail}</p>}
                {issue.log && (
                  <pre className="mt-2 max-h-44 overflow-auto rounded-lg bg-inset p-3 text-xs leading-relaxed text-muted">
                    {issue.log}
                  </pre>
                )}
                {issue.suggestedFix && (
                  <p className="mt-2 text-xs text-amber-800/90">Fix: {issue.suggestedFix}</p>
                )}
              </div>
            ))}
            {validation?.logs && validation.logs.length > 0 && (
              <div>
                <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Build logs</p>
                <pre className="max-h-56 overflow-auto rounded-xl bg-inset p-3 text-xs leading-relaxed text-muted">
                  {validation.logs.join('\n')}
                </pre>
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* Repair with AI modal */}
      <Modal
        open={repairOpen}
        onClose={() => setRepairOpen(false)}
        title="Repair with AI"
        description="Regenerate only the failing components, then re-run the full validation pipeline. The repair only succeeds when validation passes."
        size="lg"
        footer={
          <>
            <Button variant="ghost" onClick={() => setRepairOpen(false)}>Cancel</Button>
            <Button onClick={handleRepair} loading={repairing} disabled={repairRunning || validating || validationRunning}>
              <Wand2 className="h-4 w-4" /> Start AI repair
            </Button>
          </>
        }
      >
        <div className="grid gap-3 sm:grid-cols-2">
          {REPAIR_AREAS.map((a) => (
            <button
              key={a.key}
              onClick={() => setRepairArea(a.key)}
              className={cn(
                'rounded-xl border p-4 text-left transition-all duration-200',
                repairArea === a.key
                  ? 'border-accent/60 bg-accent/10 text-ink'
                  : 'border-line bg-inset/60 text-muted hover:border-line'
              )}
            >
              <p className="text-sm font-semibold">{a.label}</p>
              <p className="mt-1 text-xs text-muted">{a.desc}</p>
            </button>
          ))}
        </div>
      </Modal>

      {/* Iterate with AI modal */}
      <Modal
        open={iterateOpen}
        onClose={() => setIterateOpen(false)}
        title="Iterate on this project with AI"
        description="Describe a new feature or change. DevForge automatically snapshots the current version and updates only the relevant files."
        size="lg"
        footer={
          <>
            <Button variant="ghost" onClick={() => setIterateOpen(false)}>Cancel</Button>
            <Button onClick={handleIterate} loading={iterating} disabled={iteratePrompt.trim().length < 5 || iterating}>
              <Sparkles className="h-4 w-4" /> Apply AI Iteration
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <div>
            <label htmlFor="iterate-prompt" className="label-field">Change request</label>
            <textarea
              id="iterate-prompt"
              value={iteratePrompt}
              onChange={(e) => setIteratePrompt(e.target.value)}
              rows={4}
              maxLength={4000}
              placeholder="e.g. Add pagination, CSV export, and input rate limiting to the main tasks API and UI."
              className="input-field w-full resize-none"
            />
          </div>
          <div>
            <p className="label-field">Target layer</p>
            <div className="grid gap-2 sm:grid-cols-3">
              {REPAIR_AREAS.map((a) => (
                <button
                  key={a.key}
                  type="button"
                  onClick={() => setIterateArea(a.key)}
                  className={cn(
                    'rounded-xl border px-3 py-2 text-left text-xs font-medium transition-colors',
                    iterateArea === a.key
                      ? 'border-accent/60 bg-accent/10 text-ink'
                      : 'border-line bg-inset/60 text-muted hover:text-ink'
                  )}
                >
                  {a.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </Modal>

      {/* Repair history modal */}
      <Modal
        open={repairsOpen}
        onClose={() => setRepairsOpen(false)}
        title="Repair history"
        description="Every AI repair run with the files it modified and its validation result."
        size="lg"
        footer={
          <Button variant="ghost" onClick={() => setRepairsOpen(false)}>Close</Button>
        }
      >
        {repairs.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted">No AI repairs have been run yet.</p>
        ) : (
          <div className="space-y-4">
            {repairs.map((r) => {
              const ok = r.status === 'passed';
              return (
                <div key={r.id} className="rounded-xl border border-line bg-inset/60 p-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={ok ? 'green' : r.status === 'running' ? 'amber' : 'red'}>
                      {ok ? 'Passed' : r.status === 'running' ? 'Running' : 'Failed'}
                    </Badge>
                    <span className="text-sm font-semibold text-ink">
                      {REPAIR_AREA_LABEL[r.area] || r.area}
                    </span>
                    <span className="text-xs text-muted">· {formatDateTime(r.createdAt)}</span>
                    {r.model && <span className="ml-auto text-xs text-muted">model: {r.model}</span>}
                  </div>

                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {(r.filesModified || []).length > 0 ? (
                      r.filesModified.map((f) => (
                        <span key={f} className="rounded-md border border-line bg-inset px-2 py-0.5 font-mono text-[11px] text-muted">
                          {f}
                        </span>
                      ))
                    ) : (
                      <span className="text-xs text-muted">No files changed</span>
                    )}
                  </div>

                  <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
                    <span>
                      Validation: {r.validationResult ? (r.validationResult.ok ? 'passed' : 'failed') : '—'}
                      {typeof r.validationResult?.attempts === 'number' && ` (attempt ${r.validationResult.attempts})`}
                    </span>
                    {r.error && <span className="text-rose-800">error: {r.error}</span>}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Modal>
    </div>
  );
}
