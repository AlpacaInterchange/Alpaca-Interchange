// Shared application state and view switching.

export const state = {
  settings: {},
  characters: [],
  persona: null,
  chat: null,
  character: null,
  messages: [],
  streaming: false,
  view: 'library',
  pane: 'characters',
  personas: [],
  activePersonaId: null,
};

const VIEWS = ['library', 'character', 'editor', 'persona', 'greeting', 'chat'];

export function showView(name) {
  state.view = name;
  VIEWS.forEach((view) => {
    document.getElementById(`view-${view}`).classList.toggle('hidden', view !== name);
  });

  const isLibrary = name === 'library';
  document.getElementById('back-btn').classList.toggle('hidden', isLibrary);
  document.getElementById('context-meter').classList.toggle('hidden', name !== 'chat');

  // The top-bar thumbnail belongs to the chat view; elsewhere the character's
  // image is already on screen at full size.
  document.getElementById('top-avatar').classList.toggle('hidden', name !== 'chat');
  document.getElementById('top-logo').classList.toggle('hidden', name === 'chat');

  if (isLibrary) {
    document.getElementById('top-title').textContent = 'Alpaca Interchange';
    state.chat = null;
    state.character = null;
  }

  // Any view change dismisses the settings drawer, so clicking back into the
  // application never leaves it hanging open.
  document.getElementById('drawer').classList.add('hidden');
}

export function banner(message, actionLabel, action) {
  const node = document.getElementById('banner');
  node.innerHTML = '';
  if (!message) {
    node.classList.add('hidden');
    return;
  }
  const text = document.createElement('span');
  text.textContent = message;
  text.style.flex = '1';
  node.appendChild(text);
  if (actionLabel) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = actionLabel;
    button.addEventListener('click', action);
    node.appendChild(button);
  }
  node.classList.remove('hidden');
}

let toastTimer = null;

export function toast(message) {
  const node = document.getElementById('toast');
  node.textContent = message;
  node.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.add('hidden'), 4500);
}

export function updateMeter(meta) {
  if (!meta || !meta.budget) return;
  const used = meta.used || 0;
  const ratio = Math.min(used / meta.budget, 1);
  document.getElementById('meter-text').textContent =
    `${(used / 1000).toFixed(1)}k / ${(meta.num_ctx / 1000).toFixed(0)}k`;
  const fill = document.getElementById('meter-fill');
  fill.style.width = `${ratio * 100}%`;
  fill.classList.toggle('hot', ratio > 0.9);
}


// ------------------------------------------------------------- theme

// Set on <html> so every variable in the stylesheet switches at once, and
// applied before the first paint where possible so the window does not flash
// the wrong colour on load.
export function applyTheme(name) {
  document.documentElement.dataset.theme = name === 'light' ? 'light' : 'dark';
}
