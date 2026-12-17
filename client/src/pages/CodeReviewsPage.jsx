import { useSearchParams } from 'react-router-dom';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ShieldCheck,
  ShieldAlert,
  Upload,
  FileArchive,
  FolderGit2,
  Trash2,
  FileDown,
  Loader2,
  CheckCircle2,
  XCircle,
  Copy,
  Check,
  Sparkles,
  FileCode2,
} from 'lucide-react';
import { reviewsApi } from '../api/reviews';
import { projectsApi, downloadArtifact } from '../api/projects';
import { useToast } from '../context/ToastContext';
import { usePolling } from '../hooks/usePolling';
import { cn, copyText, formatDateTime } from '../lib/utils';
import Badge from '../components/ui/Badge';
import Button from '../components/ui/Button';
import Card from '../components/ui/Card';
import Modal from '../components/ui/Modal';
import { FullPageLoader } from '../components/ui/Spinner';

const SEVERITY_META = {
  critical: { tone: 'red', label: 'Critical', rank: 0 },
  high: { tone: 'red', label: 'High', rank: 1 },
  medium: { tone: 'amber', label: 'Medium', rank: 2 },
  low: { tone: 'blue', label: 'Low', rank: 3 },
  info: { tone: 'slate', label: 'Info', rank: 4 },
};

function ScoreRing({ label, value }) {
  const numeric = typeof value === 'number' ? Math.max(0, Math.min(100, value)) : null;
  const radius = 24;
  const circumference = 2 * Math.PI * radius;
  const offset = numeric !== null ? circumference * (1 - numeric / 100) : circumference;
  const strokeClass =
    numeric === null
      ? 'stroke-track'
      : numeric >= 85
        ? 'stroke-emerald-600'
        : numeric >= 65
          ? 'stroke-amber-600'
          : 'stroke-rose-600';

  return (
    <div className="flex flex-col items-center gap-1.5 rounded-xl border border-line bg-inset/60 p-3">
      <div className="relative flex h-14 w-14 items-center justify-center">
        <svg className="h-14 w-14 -rotate-90" viewBox="0 0 60 60" aria-hidden="true">
          <circle cx="30" cy="30" r={radius} fill="none" strokeWidth="5" className="stroke-track" />
          <circle
            cx="30"
            cy="30"
            r={radius}
            fill="none"
            strokeWidth="5"
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={offset}
            className={cn('transition-all duration-500', strokeClass)}
          />
        </svg>
        <span className="absolute text-xs font-bold text-ink">{numeric !== null ? numeric : '—'}</span>
      </div>
      <span className="text-[11px] font-semibold capitalize text-muted">{label}</span>
    </div>
  );
}

export default function CodeReviewsPage() {
  const toast = useToast();
  const fileInputRef = useRef(null);

  const [reviews, setReviews] = useState([]);
  const [projects, setProjects] = useState([]);
  const [loading, setLoading] = useState(true);
  const [params] = useSearchParams();
  const [selectedId, setSelectedId] = useState(() => params.get('review'));
  const detailVersion = useRef(0);
  const [activeReview, setActiveReview] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const [selectedProjectId, setSelectedProjectId] = useState('');
  const [reviewName, setReviewName] = useState('');
  const [pickedFiles, setPickedFiles] = useState([]);
  const [submitting, setSubmitting] = useState(false);
  const [auditingProject, setAuditingProject] = useState(false);
  const [severityFilter, setSeverityFilter] = useState('all');
  const [copiedIdx, setCopiedIdx] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [exporting, setExporting] = useState(false);
  const [dragging, setDragging] = useState(false);

  const loadList = useCallback(async () => {
    try {
      const data = await reviewsApi.list();
      const list = data.reviews || [];
      setReviews(list);
      setSelectedId(prev => list.some(r => r.id === prev) ? prev : list[0]?.id || null);
    } catch (err) {
      toast.error('Failed to load reviews', err.message);
    } finally {
      setLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    loadList();
    projectsApi
      .list()
      .then((data) => {
        const list = (data.projects || []).filter((p) => (p.fileCount ?? 0) > 0);
        setProjects(list);
        if (list[0]) setSelectedProjectId(list[0].id);
      })
      .catch(() => {});
  }, [loadList]);

  const loadDetail = useCallback(async (id, silent = false) => {
    const version = ++detailVersion.current;
    if (!id) {
      setActiveReview(null);
      setDetailLoading(false);
      return;
    }
    if (!silent) {
      setActiveReview(null);
      setDetailLoading(true);
    }
    try {
      const data = await reviewsApi.get(id);
      if (version === detailVersion.current) setActiveReview(data.review);
    } catch (err) {
      if (!silent && version === detailVersion.current) toast.error("Review unavailable", err.message);
    } finally {
      if (version === detailVersion.current) setDetailLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    setSeverityFilter("all");
    loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  const hasProcessing = useMemo(
    () => reviews.some((r) => r.status === 'processing') || activeReview?.status === 'processing',
    [reviews, activeReview]
  );

  usePolling(
    async () => {
      if (!hasProcessing) return;
      await Promise.all([loadList(), activeReview?.status === 'processing' && loadDetail(selectedId, true)]);
    },
    3000,
    { immediate: false, enabled: hasProcessing }
  );

  const handleUpload = async (e) => {
    e.preventDefault();
    if (!pickedFiles.length) {
      toast.error('Select files or a ZIP archive first');
      return;
    }
    setSubmitting(true);
    try {
      const fd = new FormData();
      fd.append('name', reviewName.trim() || pickedFiles[0].name || 'Code review');
      for (const file of pickedFiles) {
        fd.append('files', file);
        fd.append('paths', file.webkitRelativePath || file.name);
      }
      const data = await reviewsApi.upload(fd);
      toast.success('Code review started', 'AI is analyzing your source files.');
      setPickedFiles([]);
      setReviewName('');
      await loadList();
      if (data.review?.id) setSelectedId(data.review.id);
    } catch (err) {
      toast.error('Upload failed', err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const handleAuditProject = async () => {
    if (!selectedProjectId) return;
    setAuditingProject(true);
    try {
      const data = await reviewsApi.auditProject(selectedProjectId);
      toast.success('Project audit started', 'Security & quality scan is running.');
      await loadList();
      if (data.review?.id) setSelectedId(data.review.id);
    } catch (err) {
      toast.error('Audit failed', err.message);
    } finally {
      setAuditingProject(false);
    }
  };

  const handleExportPdf = async () => {
    if (!activeReview) return;
    setExporting(true);
    try {
      await downloadArtifact(() => reviewsApi.exportPdf(activeReview.id), 'code-review.pdf');
      toast.success('PDF exported');
    } catch (err) {
      toast.error('Export failed', err.message);
    } finally {
      setExporting(false);
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    try {
      await reviewsApi.remove(deleteTarget.id);
      toast.success('Review deleted');
      if (selectedId === deleteTarget.id) setSelectedId(null);
      setDeleteTarget(null);
      await loadList();
    } catch (err) {
      toast.error('Delete failed', err.message);
    }
  };

  const findings = useMemo(() => {
    const raw = Array.isArray(activeReview?.results) ? activeReview.results : [];
    const sorted = [...raw].sort(
      (a, b) =>
        (SEVERITY_META[String(a.severity || '').toLowerCase()]?.rank ?? 9) -
        (SEVERITY_META[String(b.severity || '').toLowerCase()]?.rank ?? 9)
    );
    if (severityFilter === 'all') return sorted;
    return sorted.filter((f) => String(f.severity || '').toLowerCase() === severityFilter);
  }, [activeReview, severityFilter]);

  const severityCounts = useMemo(() => {
    const counts = { all: 0, critical: 0, high: 0, medium: 0, low: 0, info: 0 };
    const raw = Array.isArray(activeReview?.results) ? activeReview.results : [];
    counts.all = raw.length;
    for (const item of raw) {
      const sev = String(item.severity || 'info').toLowerCase();
      if (sev in counts) counts[sev] += 1;
    }
    return counts;
  }, [activeReview]);

  const scoreEntries = useMemo(() => {
    const s = activeReview?.scores;
    if (!s || typeof s !== 'object') return [];
    return Object.entries(s).filter(([, v]) => typeof v === 'number');
  }, [activeReview]);

  if (loading) return <FullPageLoader label="Loading code review studio…" />;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="flex items-center gap-3 text-2xl font-extrabold text-ink sm:text-3xl">
            <ShieldCheck className="h-7 w-7 text-accent-soft" />
            AI Code Review &amp; Security Studio
          </h1>
          <p className="mt-1 text-sm text-muted">
            Audit generated DevForge projects or upload any codebase/ZIP for automated security, correctness, and maintainability scoring.
          </p>
        </div>
      </div>

      {/* Intake row */}
      <div className="grid gap-5 lg:grid-cols-2">
        {/* 1-click project audit */}
        <Card className="flex flex-col justify-between p-5">
          <div>
            <div className="mb-3 flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-accent/15 text-accent-soft">
                <FolderGit2 className="h-4.5 w-4.5" />
              </div>
              <div>
                <h2 className="text-sm font-bold text-ink">Audit a DevForge project</h2>
                <p className="text-xs text-muted">Scan all generated source files in one click.</p>
              </div>
            </div>
            {projects.length === 0 ? (
              <p className="rounded-xl border border-dashed border-line bg-inset/50 p-4 text-xs text-muted">
                Generate a project first to run a one-click project audit.
              </p>
            ) : (
              <div className="space-y-3">
                <label className="block">
                  <span className="label-field">Select project</span>
                  <select
                    value={selectedProjectId}
                    onChange={(e) => setSelectedProjectId(e.target.value)}
                    className="input-field"
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.title} ({p.fileCount} files · {p.stack})
                      </option>
                    ))}
                  </select>
                </label>
                <Button onClick={handleAuditProject} loading={auditingProject} disabled={!selectedProjectId}>
                  <Sparkles className="h-4 w-4" /> Run Security &amp; Quality Audit
                </Button>
              </div>
            )}
          </div>
        </Card>

        {/* Upload files or ZIP */}
        <Card className="p-5">
          <form onSubmit={handleUpload} className="space-y-3">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-accent/15 text-accent-soft">
                <FileArchive className="h-4.5 w-4.5" />
              </div>
              <div>
                <h2 className="text-sm font-bold text-ink">Upload source files or ZIP</h2>
                <p className="text-xs text-muted">Up to 200 text files or 5 MB archive.</p>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <input
                value={reviewName}
                onChange={(e) => setReviewName(e.target.value)}
                placeholder="Review title (optional)"
                maxLength={120}
                className="input-field"
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  if (e.dataTransfer.files?.length) setPickedFiles(Array.from(e.dataTransfer.files));
                }}
                className={cn(
                  'flex items-center justify-center gap-2 rounded-xl border border-dashed px-3 py-2 text-xs font-medium transition-colors',
                  dragging
                    ? 'border-accent bg-accent/10 text-ink'
                    : 'border-line bg-inset/70 text-muted hover:border-accent/50 hover:text-ink'
                )}
              >
                <Upload className="h-4 w-4 shrink-0" />
                <span className="truncate">
                  {pickedFiles.length ? `${pickedFiles.length} file(s) selected` : 'Pick files or drop .zip'}
                </span>
              </button>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                className="hidden"
                onChange={(e) => setPickedFiles(Array.from(e.target.files || []))}
              />
            </div>

            <div className="flex justify-end">
              <Button type="submit" variant="secondary" loading={submitting} disabled={!pickedFiles.length}>
                <ShieldCheck className="h-4 w-4" /> Start Code Review
              </Button>
            </div>
          </form>
        </Card>
      </div>

      {/* Main split: history + detail */}
      <div className="grid gap-6 lg:grid-cols-[300px_1fr]">
        <Card className="h-fit space-y-2 p-4">
          <div className="flex items-center justify-between px-1 pb-1">
            <h2 className="text-sm font-bold text-ink">Review history</h2>
            <Badge tone="slate">{reviews.length}</Badge>
          </div>
          {reviews.length === 0 ? (
            <p className="py-8 text-center text-xs text-muted">No code reviews yet.</p>
          ) : (
            <div className="max-h-[60vh] space-y-1.5 overflow-y-auto pr-1">
              {reviews.map((r) => {
                const active = r.id === selectedId;
                return (
                  <button
                    key={r.id}
                    type="button"
                    onClick={() => setSelectedId(r.id)}
                    className={cn(
                      'w-full rounded-xl border p-3 text-left transition-all',
                      active
                        ? 'border-accent/50 bg-accent/10'
                        : 'border-line bg-inset/40 hover:bg-hover'
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-xs font-bold text-ink">{r.name}</span>
                      {r.status === 'processing' ? (
                        <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-accent" />
                      ) : r.status === 'completed' ? (
                        <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-700" />
                      ) : (
                        <XCircle className="h-3.5 w-3.5 shrink-0 text-rose-700" />
                      )}
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[11px] text-muted">
                      <span>{r.fileCount ?? 0} files</span>
                      <span>{formatDateTime(r.createdAt)}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </Card>

        <Card className="min-w-0 p-6">
          {!selectedId ? (
            <div className="flex min-h-[320px] flex-col items-center justify-center gap-3 text-center">
              <ShieldCheck className="h-10 w-10 text-muted" />
              <p className="font-semibold text-ink">Select or run a code review</p>
              <p className="max-w-sm text-xs text-muted">
                Inspect security scores, line-level findings, and AI-suggested fixes.
              </p>
            </div>
          ) : detailLoading && !activeReview ? (
            <div className="flex min-h-[320px] items-center justify-center">
              <Loader2 className="h-6 w-6 animate-spin text-accent" />
            </div>
          ) : activeReview ? (
            <div className="space-y-6">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line pb-4">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="truncate text-lg font-bold text-ink">{activeReview.name}</h2>
                    <Badge
                      tone={
                        activeReview.status === 'completed'
                          ? 'green'
                          : activeReview.status === 'processing'
                            ? 'amber'
                            : 'red'
                      }
                    >
                      {activeReview.status}
                    </Badge>
                  </div>
                  <p className="mt-1 text-xs text-muted">
                    {activeReview.fileCount ?? 0} files scanned · {formatDateTime(activeReview.createdAt)}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={handleExportPdf}
                    loading={exporting}
                    disabled={activeReview.status !== 'completed'}
                  >
                    <FileDown className="h-4 w-4" /> Export PDF
                  </Button>
                  <Button variant="danger" size="sm" onClick={() => setDeleteTarget(activeReview)}>
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              </div>

              {activeReview.status === 'processing' && (
                <div className="flex items-center gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-800">
                  <Loader2 className="h-5 w-5 animate-spin shrink-0" />
                  <span>Analyzing files for vulnerabilities, bugs, and architectural improvements…</span>
                </div>
              )}

              {activeReview.status === 'failed' && (
                <div className="flex items-center gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-800">
                  <ShieldAlert className="h-5 w-5 shrink-0" />
                  <span>{activeReview.error || 'Review failed.'}</span>
                </div>
              )}

              {scoreEntries.length > 0 && (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                  {scoreEntries.map(([key, val]) => (
                    <ScoreRing key={key} label={key} value={val} />
                  ))}
                </div>
              )}

              {activeReview.summary && (
                <div className="rounded-xl border border-line bg-inset/50 p-4">
                  <p className="mb-1 text-xs font-semibold uppercase tracking-wider text-muted">Executive Summary</p>
                  <p className="text-sm leading-relaxed text-ink">{activeReview.summary}</p>
                </div>
              )}

              {activeReview.status === 'completed' && (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-sm font-bold text-ink">Findings ({findings.length})</h3>
                    <div className="flex flex-wrap gap-1.5">
                      {['all', 'critical', 'high', 'medium', 'low', 'info'].map((sev) => (
                        <button
                          key={sev}
                          type="button"
                          onClick={() => setSeverityFilter(sev)}
                          className={cn(
                            'rounded-full border px-3 py-1 text-xs font-medium capitalize transition-colors',
                            severityFilter === sev
                              ? 'border-accent/60 bg-accent/15 text-accent-soft'
                              : 'border-line bg-inset/50 text-muted hover:text-ink'
                          )}
                        >
                          {sev} ({severityCounts[sev]})
                        </button>
                      ))}
                    </div>
                  </div>

                  {findings.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-line p-8 text-center text-sm text-muted">
                      No findings match this severity filter.
                    </div>
                  ) : (
                    <div className="space-y-3">
                      {findings.map((f, idx) => {
                        const sevKey = String(f.severity || 'info').toLowerCase();
                        const meta = SEVERITY_META[sevKey] || SEVERITY_META.info;
                        return (
                          <div key={idx} className="rounded-xl border border-line bg-surface p-4 space-y-2.5">
                            <div className="flex flex-wrap items-center gap-2">
                              <Badge tone={meta.tone}>{meta.label}</Badge>
                              {f.category && <Badge tone="violet">{f.category}</Badge>}
                              <h4 className="text-sm font-bold text-ink">{f.title || 'Finding'}</h4>
                              {f.file && (
                                <span className="ml-auto inline-flex items-center gap-1 rounded-md bg-inset px-2 py-0.5 font-mono text-[11px] text-muted">
                                  <FileCode2 className="h-3 w-3" />
                                  {f.file}
                                  {f.line ? `:${f.line}` : ''}
                                </span>
                              )}
                            </div>
                            {f.description && <p className="text-sm leading-relaxed text-muted">{f.description}</p>}
                            {f.recommendation && (
                              <p className="rounded-lg bg-emerald-500/10 px-3 py-2 text-xs text-emerald-900">
                                <span className="font-semibold">Recommendation:</span> {f.recommendation}
                              </p>
                            )}
                            {f.fixedSnippet && (
                              <div className="overflow-hidden rounded-lg border border-line bg-canvas">
                                <div className="flex items-center justify-between border-b border-line bg-inset px-3 py-1.5">
                                  <span className="text-[10px] font-semibold uppercase tracking-wider text-muted">
                                    Suggested patch
                                  </span>
                                  <button
                                    type="button"
                                    onClick={async () => {
                                      if (await copyText(f.fixedSnippet)) {
                                        setCopiedIdx(idx);
                                        setTimeout(() => setCopiedIdx(null), 1500);
                                      }
                                    }}
                                    className="inline-flex items-center gap-1 text-xs text-muted hover:text-ink"
                                  >
                                    {copiedIdx === idx ? <Check className="h-3.5 w-3.5 text-emerald-800" /> : <Copy className="h-3.5 w-3.5" />}
                                    {copiedIdx === idx ? 'Copied' : 'Copy'}
                                  </button>
                                </div>
                                <pre className="max-h-56 overflow-auto p-3 font-mono text-[11.5px] leading-relaxed text-ink">
                                  <code>{f.fixedSnippet}</code>
                                </pre>
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </div>
          ) : null}
        </Card>
      </div>

      <Modal
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        title="Delete code review?"
        description="This permanently removes the review report."
        size="sm"
        footer={
          <>
            <Button variant="ghost" onClick={() => setDeleteTarget(null)}>Cancel</Button>
            <Button variant="danger" onClick={confirmDelete}>
              <Trash2 className="h-4 w-4" /> Delete
            </Button>
          </>
        }
      >
        <p className="text-sm text-muted">
          Delete <span className="font-semibold text-ink">"{deleteTarget?.name}"</span>?
        </p>
      </Modal>
    </div>
  );
}
