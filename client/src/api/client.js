const BASE_URL = import.meta.env.VITE_API_BASE_URL || (import.meta.env.DEV ? '/api' : 'https://devforge-ai-mcmt.onrender.com/api');

export function apiOrigin() {
  try {
    return new URL(BASE_URL, window.location.origin).origin;
  } catch {
    return '';
  }
}

let accessToken = null;
let sessionToken = null;

export function setTokens(token, session) {
  accessToken = token || null;
  sessionToken = session || null;
}

export function getTokens() {
  return { accessToken, sessionToken };
}

export function clearTokens() {
  accessToken = null;
  sessionToken = null;
}

function notifyUnauthorized() {
  clearTokens();
  window.dispatchEvent(new CustomEvent('devforge:unauthorized'));
}

class ApiError extends Error {
  constructor(status, message, details = null) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

export async function apiFetch(path, { method = 'GET', body, headers = {}, timeout = 30000 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);

  const finalHeaders = { ...headers };
  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
  if (body && typeof body !== 'string' && !isFormData) {
    finalHeaders['Content-Type'] = 'application/json';
  }
  if (accessToken) {
    finalHeaders.Authorization = `Bearer ${accessToken}`;
  }
  if (sessionToken) {
    finalHeaders['X-Session-Token'] = sessionToken;
  }

  try {
    const res = await fetch(`${BASE_URL}${path}`, {
      method,
      headers: finalHeaders,
      body: body && typeof body !== 'string' && !isFormData ? JSON.stringify(body) : body,
      signal: controller.signal,
    });

    const session = res.headers.get('x-session-token');
    if (session) sessionToken = session;

    if (res.status === 401) notifyUnauthorized();

    const text = await res.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = text;
      }
    }

    if (!res.ok) {
      const message = data && typeof data === 'object' && data.error
        ? data.error
        : `Request failed (${res.status})`;
      const details = data && typeof data === 'object' && data.details ? data.details : null;
      throw new ApiError(res.status, message, details);
    }

    return data;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (err.name === 'AbortError') throw new ApiError(408, 'Request timed out');
    throw new ApiError(0, 'Network error — is the server running?');
  } finally {
    clearTimeout(timer);
  }
}

export { ApiError };

export async function apiBlob(path, { method = 'GET', timeout = 60000 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);

  const finalHeaders = {};
  if (accessToken) {
    finalHeaders.Authorization = `Bearer ${accessToken}`;
  }
  if (sessionToken) {
    finalHeaders['X-Session-Token'] = sessionToken;
  }

  try {
    const res = await fetch(`${BASE_URL}${path}`, {
      method,
      headers: finalHeaders,
      signal: controller.signal,
    });

    const session = res.headers.get('x-session-token');
    if (session) sessionToken = session;

    if (res.status === 401) notifyUnauthorized();

    if (!res.ok) {
      let message = `Request failed (${res.status})`;
      let details = null;
      try {
        const data = await res.json();
        if (data && data.error) message = data.error;
        if (data && data.details) details = data.details;
      } catch { /* keep default */ }
      throw new ApiError(res.status, message, details);
    }

    const blob = await res.blob();
    const expectedHash = res.headers.get('x-archive-sha256');
    if (expectedHash && globalThis.crypto?.subtle) {
      const digest = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer());
      const actualHash = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
      if (actualHash !== expectedHash) throw new ApiError(502, 'ZIP integrity check failed. Please retry the download.');
    }

    const disposition = res.headers.get('content-disposition') || '';
    const match = disposition.match(/filename="?([^"]+)"?/);
    const filename = match ? match[1] : 'download';

    return { blob, filename };
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (err.name === 'AbortError') throw new ApiError(408, 'Request timed out');
    throw new ApiError(0, 'Network error — is the server running?');
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Stream a Server-Sent Events (SSE) endpoint. Invokes `onEvent` with each parsed
 * payload object and resolves once the stream ends or is aborted.
 */
export async function apiStream(path, { method = 'POST', body, onEvent, signal, timeout = 120000 } = {}) {
  const controller = new AbortController();
  const externalSignal = signal || null;
  // Apply the timeout to silence, not to a healthy, streaming response.
  let timer;
  const restartTimer = () => {
    clearTimeout(timer);
    timer = setTimeout(() => controller.abort(), timeout);
  };
  restartTimer();

  const onAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) controller.abort();
    else externalSignal.addEventListener('abort', onAbort, { once: true });
  }

  const finalHeaders = { Accept: 'text/event-stream' };
  if (body) finalHeaders['Content-Type'] = 'application/json';
  if (accessToken) finalHeaders.Authorization = `Bearer ${accessToken}`;
  if (sessionToken) finalHeaders['X-Session-Token'] = sessionToken;

  try {
    const res = await fetch(`${BASE_URL}${path}`, {
      method,
      headers: finalHeaders,
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });

    const session = res.headers.get('x-session-token');
    if (session) sessionToken = session;

    if (res.status === 401) notifyUnauthorized();

    if (!res.ok) {
      let message = `Request failed (${res.status})`;
      try {
        const data = await res.json();
        if (data && data.error) message = data.error;
      } catch { /* keep default */ }
      throw new ApiError(res.status, message);
    }

    if (!res.body) {
      throw new ApiError(0, 'Streaming is not supported by this browser');
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let complete = false;

    const handleFrame = (frame) => {
      const lines = frame.split('\n');
      for (const line of lines) {
        if (!line.startsWith('data:')) continue;
        const raw = line.slice(5).trim();
        if (!raw || raw === '[DONE]') continue;
        let event;
        try {
          event = JSON.parse(raw);
        } catch {
          throw new ApiError(502, 'The server sent an invalid stream event.');
        }
        if (event.done || event.error) complete = true;
        onEvent(event);
      }
    };

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      restartTimer();
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop();
      for (const frame of frames) handleFrame(frame);
    }
    buffer += decoder.decode();
    if (buffer.trim()) handleFrame(buffer);
    if (method === 'POST' && !complete) {
      throw new ApiError(502, 'The response was interrupted. Please retry.');
    }
  } catch (err) {
    if (externalSignal && externalSignal.aborted) {
      throw new ApiError(499, 'Stream aborted');
    }
    if (err instanceof ApiError) throw err;
    if (err.name === 'AbortError') throw new ApiError(408, 'Request timed out');
    throw new ApiError(0, 'Network error — is the server running?');
  } finally {
    clearTimeout(timer);
    if (externalSignal) externalSignal.removeEventListener('abort', onAbort);
  }
}
