import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, configure, render, renderHook, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import { ToastProvider } from './context/ToastContext';
import { apiStream, clearTokens } from './api/client';
import { useChat } from './hooks/useChat';
import { chatApi } from './api/chat';
import { standalonePreview } from './lib/standalonePreview';
import { JSDOM } from 'jsdom';
import App from './App';

configure({ asyncUtilTimeout: 4000 });
const project = {
  id: 'p', title: 'Counter', stack: 'Single HTML', description: 'Count clicks',
  validationStatus: 'source_checked', status: 'completed', createdAt: '2026-01-01T12:00:00Z',
};
const file = { path: 'index.html', name: 'index.html', type: 'file', language: 'html' };
const requests = [];
const stream = events => new Response(events.map(e => 'data: ' + JSON.stringify(e) + '\r\n\r\n').join(''),
  { headers: { 'Content-Type': 'text/event-stream' } });

function open(path) {
  const user = userEvent.setup();
  render(<MemoryRouter initialEntries={[path]}><ToastProvider><AuthProvider>
    <App />
  </AuthProvider></ToastProvider></MemoryRouter>);
  return user;
}

beforeEach(() => {
  requests.length = 0;
  localStorage.setItem('devforge_auth', JSON.stringify({ token: 'fixture' }));
  vi.stubGlobal('matchMedia', () => ({ matches: false, addListener() {}, removeListener() {} }));
  vi.stubGlobal('fetch', vi.fn(async (url, options) => {
    const path = new URL(url, location.href).pathname.replace(/^\/api/, '');
    requests.push({ path, body: options.body });
    if (path === '/ai/enhance-prompt') return stream([{ received: 12 },
      { done: true, blueprint: { title: 'My blueprint', enhancedPrompt: 'Build a click counter.' } }]);
    const data = {
      '/auth/me': { user: { name: 'Alex', id: 'u', email: 'alex@example.org', settings: {} } },
      '/ai/status': { configured: true },
      '/projects': { projects: [project], total: 1, counts: {
        running: 0, validating: 0, recovering: 0, completed: 1, failed: 0, validation_failed: 0,
      } },
      '/projects/stats': { stats: {} },
      '/projects/generate': { project },
      '/projects/p': { project, fileTree: [file], isBuilding: false,
        files: [{ ...file, content: '<html><body><button>Count</button></body></html>' }] },
      '/projects/p/logs': { logs: [] },
      '/projects/p/repairs': { repairs: [] },
      '/auth/sessions': { sessions: [] },
      '/chat/conversations': { conversations: [] },
      '/reviews': { reviews: [] },
      '/projects/p/versions': { versions: [] },
      '/projects/p/architecture': { nodes: [], edges: [] },
      '/projects/p/deployment': { kind: 'static', files: [{ ...file, content: '<html></html>' }] },
    };
    return Response.json(data[path] || {});
  }));
});

afterEach(() => {
  cleanup();
  clearTokens();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('Workspace', () => {
  it('navigates all six authenticated sections', async () => {
    const user = open('/app/dashboard');
    await screen.findByText('Describe your app');
    for (const name of ['AI Tools', 'Code Reviews', 'AI Workspace', 'Settings', 'Profile', 'Dashboard']) {
      await user.click(screen.getAllByRole('link', { name })[0]);
      await waitFor(() => expect(document.title.toLowerCase()).toContain(name.toLowerCase()));
      await waitFor(() => expect(screen.queryByText('Loading workspace...')).toBeNull());
      expect(screen.getAllByRole('heading', { level: 1 }).length).toBeGreaterThan(0);
    }
  }, 15000);

  it('applies a streamed blueprint and generates the selected single-file stack', async () => {
    const user = open('/app/dashboard');
    await user.type(await screen.findByPlaceholderText(/real-time chat app/), 'Make me a counter');
    await user.click(screen.getByRole('button', { name: 'Single HTML' }));
    await user.click(screen.getByText('Enhance Blueprint'));
    await user.click(await screen.findByText('Use enhanced prompt'));
    await user.click(screen.getByText('Generate project'));
    await screen.findByRole('heading', { name: 'Counter', level: 1 });
    const request = requests.find(r => r.path === '/projects/generate');
    expect(JSON.parse(request.body)).toMatchObject({ stack: 'Single HTML', prompt: 'Build a click counter.' });
  }, 10000);

  it('opens a sandboxed preview and leaves an idle workspace disconnected', async () => {
    const user = open('/app/projects/p');
    await screen.findByRole('heading', { name: 'Counter' });
    await user.click(screen.getByText('Preview'));
    const frame = await screen.findByTitle('HTML preview');
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts');
    expect(frame.getAttribute('srcdoc')).toContain('<button>Count</button>');
    expect(frame.getAttribute('srcdoc')).toContain("default-src 'none'");
    expect(requests.some(r => r.path.endsWith('/events'))).toBe(false);
    expect(requests.filter(r => r.path === '/projects/p')).toHaveLength(1);
  });

  it('keeps storage inside one opaque preview even when the app reads it at startup', () => {
    const html = standalonePreview('<!doctype html><script>document.title = localStorage.getItem("token") || "empty"; localStorage.setItem("token", "local");</script>');
    const preview = new JSDOM(html, { runScripts: 'dangerously' });
    try {
      expect(preview.window.document.compatMode).toBe('CSS1Compat');
      expect(preview.window.document.title).toBe('empty');
      expect(preview.window.localStorage.getItem('token')).toBe('local');
      expect(preview.window.sessionStorage.getItem('token')).toBeNull();
      expect(localStorage.getItem('token')).toBeNull();
    } finally {
      preview.window.close();
    }
  });

  it('switches between project panels and offers the static deployment pack', async () => {
    const user = open('/app/projects/p');
    await screen.findByRole('heading', { name: 'Counter' });
    Element.prototype.scrollIntoView = vi.fn();
    try {
      for (const [tab, content] of [
        ['Architecture', 'No architecture graph available yet'],
        ['Files', 'index.html'],
        ['Versions', 'No versions yet'],
        ['Console', /Console output will stream/],
        ['Activity', 'No activity yet'],
        ['Build', 'Pipeline progress'],
      ]) {
        await user.click(screen.getByRole('button', { name: tab }));
        await screen.findAllByText(content);
      }
      await user.click(screen.getByText('Deploy'));
      await screen.findByText(/upload index.html to a static host/);
      expect(screen.getByText('Download pack (ZIP)').disabled).toBe(false);
    } finally {
      delete Element.prototype.scrollIntoView;
    }
  }, 18000);

  it('ignores an earlier chat that finishes loading after the selected chat', async () => {
    const { result } = renderHook(useChat, { wrapper: ToastProvider });
    let release;
    vi.spyOn(chatApi, 'getConversation')
      .mockImplementationOnce(() => new Promise(resolve => { release = resolve; }))
      .mockResolvedValueOnce({ conversation: { id: 'new' }, messages: [{ content: 'latest' }] });
    await act(async () => {
      const first = result.current.openConversation('old');
      await result.current.openConversation('new');
      release({ conversation: { id: 'old' }, messages: [] });
      await first;
    });
    expect(result.current.activeId).toBe('new');
    expect(result.current.messages[0].content).toBe('latest');
  });

  it('rejects incomplete responses even if some text arrived', async () => {
    fetch.mockResolvedValueOnce(stream([{ delta: 'partial' }]));
    const onEvent = vi.fn();
    await expect(apiStream('/chat', { onEvent })).rejects.toThrow('interrupted');
    expect(onEvent).toHaveBeenCalledWith({ delta: 'partial' });
  });
});
