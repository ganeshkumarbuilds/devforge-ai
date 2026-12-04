import { useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import {
  Folder,
  FolderOpen,
  FileCode2,
  ChevronRight,
  Files,
  Search,
  Plus,
  Trash2,
  Check,
  X,
} from 'lucide-react';
import { cn } from '../../lib/utils';

function filterNodes(nodes, query) {
  if (!query) return nodes;
  const q = query.toLowerCase();
  const out = [];
  for (const node of nodes || []) {
    if (node.type === 'folder') {
      const children = filterNodes(node.children, query);
      if (children.length) out.push({ ...node, children });
    } else if (node.path.toLowerCase().includes(q) || node.name.toLowerCase().includes(q)) {
      out.push(node);
    }
  }
  return out;
}

function FileTree({ nodes, selectedPath, onSelect, onDeleteFile, canEdit, depth = 0 }) {
  const [collapsed, setCollapsed] = useState({});
  const toggle = (name) => setCollapsed((c) => ({ ...c, [name]: !c[name] }));

  if (!nodes || nodes.length === 0) return null;

  return (
    <ul className="space-y-0.5">
      {nodes.map((node) => {
        if (node.type === 'folder') {
          const isCollapsed = collapsed[node.name] === true;
          const icon = isCollapsed ? (
            <Folder className="h-4 w-4 text-sky-800/80" />
          ) : (
            <FolderOpen className="h-4 w-4 text-sky-800" />
          );
          return (
            <li key={node.name}>
              <button
                type="button"
                onClick={() => toggle(node.name)}
                style={{ paddingLeft: `${depth * 16 + 8}px` }}
                className="flex w-full items-center gap-2 rounded-lg py-1.5 pr-2 text-left text-sm text-muted transition-colors hover:bg-hover"
              >
                <ChevronRight
                  className={cn(
                    'h-3.5 w-3.5 shrink-0 text-muted transition-transform duration-200',
                    !isCollapsed && 'rotate-90'
                  )}
                />
                {icon}
                <span className="truncate">{node.name}</span>
              </button>
              {!isCollapsed && (
                <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.15 }}>
                  <FileTree
                    nodes={node.children}
                    selectedPath={selectedPath}
                    onSelect={onSelect}
                    onDeleteFile={onDeleteFile}
                    canEdit={canEdit}
                    depth={depth + 1}
                  />
                </motion.div>
              )}
            </li>
          );
        }

        const active = node.path === selectedPath;
        return (
          <li key={node.path} className="group flex items-center">
            <button
              type="button"
              onClick={() => onSelect(node)}
              style={{ paddingLeft: `${(depth + 1) * 16 + 8}px` }}
              className={cn(
                'flex min-w-0 flex-1 items-center gap-2 rounded-lg py-1.5 pr-2 text-left text-sm transition-colors',
                active ? 'bg-accent/15 text-accent-soft' : 'text-muted hover:bg-hover hover:text-ink'
              )}
            >
              <FileCode2 className={cn('h-4 w-4 shrink-0', active ? 'text-accent-soft' : 'text-muted')} />
              <span className="truncate">{node.name}</span>
            </button>
            {canEdit && onDeleteFile && (
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  onDeleteFile(node.path);
                }}
                aria-label={`Delete ${node.path}`}
                className="mr-1 rounded p-1 text-muted opacity-0 transition-opacity hover:bg-rose-500/10 hover:text-rose-800 group-hover:opacity-100"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export default function FileExplorer({
  fileTree,
  selectedPath,
  onSelect,
  fileCount,
  onCreateFile,
  onDeleteFile,
  canEdit = false,
}) {
  const [query, setQuery] = useState('');
  const [creating, setCreating] = useState(false);
  const [newPath, setNewPath] = useState('');

  const visibleTree = useMemo(() => filterNodes(fileTree, query.trim()), [fileTree, query]);

  const submitNew = async (e) => {
    e.preventDefault();
    const cleaned = newPath.trim();
    if (!cleaned || !onCreateFile) return;
    await onCreateFile(cleaned);
    setNewPath('');
    setCreating(false);
  };

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex items-center justify-between px-1">
        <h3 className="flex items-center gap-2 text-sm font-bold text-ink">
          <Files className="h-4 w-4 text-accent-soft" />
          Explorer
        </h3>
        <div className="flex items-center gap-1.5">
          <span className="text-xs text-muted">{fileCount ?? 0} files</span>
          {canEdit && onCreateFile && (
            <button
              type="button"
              onClick={() => setCreating((v) => !v)}
              title="New file"
              aria-label="New file"
              className="rounded-md p-1 text-muted transition-colors hover:bg-hover hover:text-ink"
            >
              <Plus className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>

      {creating && (
        <form onSubmit={submitNew} className="flex items-center gap-1 px-1">
          <input
            value={newPath}
            onChange={(e) => setNewPath(e.target.value)}
            placeholder="src/utils/helper.js"
            autoFocus
            className="input-field py-1.5 text-xs font-mono"
          />
          <button
            type="submit"
            aria-label="Create file"
            className="rounded-lg p-1.5 text-emerald-800 hover:bg-emerald-500/10"
          >
            <Check className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => {
              setCreating(false);
              setNewPath('');
            }}
            aria-label="Cancel new file"
            className="rounded-lg p-1.5 text-muted hover:bg-hover"
          >
            <X className="h-4 w-4" />
          </button>
        </form>
      )}

      <div className="relative px-1">
        <Search className="pointer-events-none absolute left-3.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Filter files…"
          aria-label="Filter files"
          className="input-field py-1.5 pl-8 text-xs"
        />
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto pr-1">
        {visibleTree && visibleTree.length > 0 ? (
          <FileTree
            nodes={visibleTree}
            selectedPath={selectedPath}
            onSelect={onSelect}
            onDeleteFile={onDeleteFile}
            canEdit={canEdit}
          />
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-2 p-8 text-center text-sm text-muted">
            <Files className="h-6 w-6 text-muted" />
            {query ? 'No files match that filter.' : 'Files will appear here once the build produces them.'}
          </div>
        )}
      </div>
    </div>
  );
}
