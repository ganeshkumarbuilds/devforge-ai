// Runs inside the opaque iframe only. Keep the host's storage and session inaccessible.
const bootstrap = String.raw`<script>
(() => {
  for (const name of ['localStorage', 'sessionStorage']) {
    const values = new Map();
    const store = {
      get length() { return values.size; },
      key(index) { return Array.from(values.keys())[Number(index)] ?? null; },
      getItem(key) { return values.get(String(key)) ?? null; },
      setItem(key, value) { values.set(String(key), String(value)); },
      removeItem(key) { values.delete(String(key)); },
      clear() { values.clear(); }
    };
    Object.defineProperty(window, name, { value: store, configurable: true });
  }
})();
</script>`;

export function standalonePreview(html) {
  const policy = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; form-action 'none'; base-uri 'none'";
  // Set the policy before any generated markup. A leading meta alone would trigger quirks mode.
  return '<!doctype html><meta http-equiv="Content-Security-Policy" content="' + policy + '">' +
    bootstrap + html.replace(/^\s*<!doctype\s+html\s*>/i, '');
}
