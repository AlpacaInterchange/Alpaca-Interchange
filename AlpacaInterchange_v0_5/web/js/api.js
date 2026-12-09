// Thin wrappers over the local API. Same origin throughout, so there is no
// CORS surface anywhere in the app.

async function request(method, url, body) {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || response.statusText);
  }
  return response.json();
}

export const api = {
  health: () => request('GET', '/api/health'),
  // Models on one server (a base address), or on the active one if omitted.
  models: (server) => request('GET',
    `/api/models${server ? `?server=${encodeURIComponent(server)}` : ''}`),
  // Local LLM servers answering now. refresh skips the short scan cache.
  servers: (refresh) => request('GET', `/api/servers${refresh ? '?refresh=1' : ''}`),

  importChat: (file) => {
    const form = new FormData();
    form.append('file', file);
    return fetch('/api/chats/import', { method: 'POST', body: form })
      .then(async (r) => {
        if (!r.ok) throw new Error(await r.text());
        return r.json();
      });
  },
  backupNow: () => request('POST', '/api/backups'),

  consoleState: () => request('GET', '/api/console'),
  setConsole: (visible) => request('POST', '/api/console', { visible }),

  getSettings: () => request('GET', '/api/settings'),
  saveSettings: (patch) => request('PATCH', '/api/settings', patch),

  characters: (query = '') =>
    request('GET', `/api/characters?q=${encodeURIComponent(query)}`),
  character: (id) => request('GET', `/api/characters/${id}`),
  rescan: () => request('POST', '/api/library/rescan', {}),

  async importCard(file) {
    const form = new FormData();
    form.append('file', file);
    const response = await fetch('/api/characters/import', {
      method: 'POST',
      body: form,
    });
    if (!response.ok) throw new Error(await response.text());
    return response.json();
  },

  personas: () => request('GET', '/api/personas'),
  activatePersona: (id) => request('POST', `/api/personas/${id}/activate`, {}),
  deletePersona: (id) => request('DELETE', `/api/personas/${id}`),

  async savePersona(fields, imageFile, id) {
    const form = new FormData();
    Object.entries(fields).forEach(([key, value]) => form.append(key, value ?? ''));
    if (imageFile) form.append('image', imageFile);
    const response = await fetch(
      id ? `/api/personas/${id}` : '/api/personas',
      { method: id ? 'PUT' : 'POST', body: form }
    );
    if (!response.ok) throw new Error(await response.text());
    return response.json();
  },

  lorebooks: () => request('GET', '/api/lorebooks'),
  lorebook: (id) => request('GET', `/api/lorebooks/${id}`),
  createLorebook: (title) => request('POST', '/api/lorebooks', { title }),
  saveLorebook: (id, body) => request('PUT', `/api/lorebooks/${id}`, body),
  patchLorebook: (id, body) => request('PATCH', `/api/lorebooks/${id}`, body),
  deleteLorebook: (id) => request('DELETE', `/api/lorebooks/${id}`),

  scripts: () => request('GET', '/api/scripts'),
  script: (id) => request('GET', `/api/scripts/${id}`),
  createScript: (title) => request('POST', '/api/scripts', { title }),
  saveScript: (id, body) => request('PUT', `/api/scripts/${id}`, body),
  patchScript: (id, body) => request('PATCH', `/api/scripts/${id}`, body),
  deleteScript: (id) => request('DELETE', `/api/scripts/${id}`),
  testScript: (id, body) => request('POST', `/api/scripts/${id}/test`, body),

  attachments: (characterId) =>
    request('GET', `/api/characters/${characterId}/attachments`),

  async uploadTo(url, file) {
    const form = new FormData();
    form.append('file', file);
    const response = await fetch(url, { method: 'POST', body: form });
    if (!response.ok) throw new Error(await response.text());
    return response.json();
  },

  chats: (characterId) =>
    request('GET', characterId ? `/api/chats?character_id=${characterId}` : '/api/chats'),
  deleteChat: (id) => request('DELETE', `/api/chats/${id}`),

  async saveCharacter(fields, imageFile, id) {
    const form = new FormData();
    Object.entries(fields).forEach(([key, value]) => form.append(key, value ?? ''));
    if (imageFile) form.append('image', imageFile);
    const response = await fetch(
      id ? `/api/characters/${id}` : '/api/characters',
      { method: id ? 'PUT' : 'POST', body: form }
    );
    if (!response.ok) throw new Error(await response.text());
    return response.json();
  },
  deleteCharacter: (id) => request('DELETE', `/api/characters/${id}`),
  createChat: (body) => request('POST', '/api/chats', body),
  chat: (id) => request('GET', `/api/chats/${id}`),
  patchChat: (id, body) => request('PATCH', `/api/chats/${id}`, body),
  context: (id) => request('GET', `/api/chats/${id}/context`),

  send: (chatId, content) =>
    request('POST', `/api/chats/${chatId}/messages`, { content }),
  editMessage: (id, content) =>
    request('PATCH', `/api/messages/${id}`, { content }),

  // Server-sent events over POST, so EventSource is not usable here.
  async stream(url, onEvent) {
    const response = await fetch(url, { method: 'POST' });
    if (!response.ok) throw new Error(await response.text());

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let split;
      while ((split = buffer.indexOf('\n\n')) !== -1) {
        const frame = buffer.slice(0, split).trim();
        buffer = buffer.slice(split + 2);
        if (!frame.startsWith('data:')) continue;
        try {
          onEvent(JSON.parse(frame.slice(5).trim()));
        } catch (err) {
          // A malformed frame should never kill the stream.
        }
      }
    }
  },
};
