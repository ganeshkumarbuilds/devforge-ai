import { useMemo } from 'react';
import CodeMirror from '@uiw/react-codemirror';
import { javascript } from '@codemirror/lang-javascript';
import { python } from '@codemirror/lang-python';
import { json } from '@codemirror/lang-json';
import { css } from '@codemirror/lang-css';
import { html } from '@codemirror/lang-html';

function language(path) {
  const extension = path.split('.').pop().toLowerCase();
  if (['js', 'jsx', 'ts', 'tsx', 'mjs'].includes(extension)) {
    return [javascript({ jsx: extension.endsWith('x'), typescript: extension.startsWith('t') })];
  }
  const loader = { py: python, json, css, html }[extension];
  return typeof loader === 'function' ? [loader()] : [];
}

export default function SourceEditor({ path, value, onChange, onSave, disabled }) {
  const extensions = useMemo(() => language(path), [path]);
  return (
    <div className="min-h-0 flex-1 overflow-hidden text-sm" onKeyDownCapture={event => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        event.preventDefault();
        if (!disabled) onSave();
      }
    }}>
      <CodeMirror className="h-full" height="100%" value={value} extensions={extensions}
        editable={!disabled} onChange={onChange} aria-label={'Edit ' + path} />
    </div>
  );
}
