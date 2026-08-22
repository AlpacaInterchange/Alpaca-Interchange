// Entry point. Wires the views together and ensures a persona exists.

import { api } from './api.js';
import { state, showView, toast, banner, applyTheme } from './state.js';
import { loadLibrary, importCard, rescan } from './library.js';
import { openCharacter, wireCharacterView } from './character.js';
import { openEditor, wireEditor } from './editor.js';
import { sendMessage } from './chat.js';
import { loadPersonas, wirePersonas, showPane } from './personas.js';
import { loadSettings, saveSettings, wireConsoleToggle, wireBackupButton } from './settings.js';
import { startLive, wireDot } from './live.js';

async function goBack() {
  // Chat, greeting and editor all belong to a character, so back goes to that
  // character's page. From the character page, back goes to the library.
  const target = state.view;
  if (target === 'persona') {
    showView('library');
    showPane('personas');
    await loadPersonas();
    return;
  }
  if (target === 'character' || !state.character) {
    showView('library');
    await loadLibrary(document.getElementById('search').value);
    return;
  }
  await openCharacter(state.character.id);
}

function wireTopBar() {
  document.getElementById('back-btn').addEventListener('click', goBack);

  const drawer = document.getElementById('drawer');
  document.getElementById('settings-btn').addEventListener('click', async () => {
    await loadSettings();
    drawer.classList.remove('hidden');
  });
  document.getElementById('drawer-close').addEventListener('click', () => {
    drawer.classList.add('hidden');
  });

  // Clicking back into the main window dismisses the drawer, so it never sits
  // open behind whatever you moved on to.
  document.addEventListener('mousedown', (event) => {
    if (drawer.classList.contains('hidden')) return;
    if (drawer.contains(event.target)) return;
    if (event.target.closest('#settings-btn')) return;
    drawer.classList.add('hidden');
  });
  document.getElementById('save-settings').addEventListener('click', saveSettings);
}

function wireLibrary() {
  let searchTimer = null;
  document.getElementById('search').addEventListener('input', (event) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => loadLibrary(event.target.value), 180);
  });

  document.getElementById('new-btn').addEventListener('click', () => openEditor(null));

  document.getElementById('import-file').addEventListener('change', (event) => {
    const file = event.target.files[0];
    if (file) importCard(file);
    event.target.value = '';
  });

  document.getElementById('rescan-btn').addEventListener('click', rescan);
}

function wireComposer() {
  const input = document.getElementById('input');

  input.addEventListener('input', () => {
    input.style.height = 'auto';
    input.style.height = `${Math.min(input.scrollHeight, 180)}px`;
  });

  input.addEventListener('keydown', (event) => {
    // Enter sends, Shift+Enter breaks the line.
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      submit();
    }
  });

  document.getElementById('composer').addEventListener('submit', (event) => {
    event.preventDefault();
    submit();
  });

  function submit() {
    const text = input.value.trim();
    if (text) sendMessage(text);
  }
}

export async function checkModel() {
  state.settings = await api.getSettings();
  if (state.settings.model) {
    banner(null);
    return true;
  }
  banner(
    'No model selected, so replies cannot be generated. ' +
    'Is Ollama running?',
    'Open settings',
    async () => {
      await loadSettings();
      document.getElementById('drawer').classList.remove('hidden');
    }
  );
  return false;
}

async function openSettings() {
  await loadSettings();
  document.getElementById('drawer').classList.remove('hidden');
}

async function start() {
  wireTopBar();
  // Opened before anything else, because it is what tells the server a
  // browser is here. Until it connects the server will not hide its console,
  // so a failure during startup stays readable.
  startLive();
  wireDot(openSettings);

  document.getElementById('theme-toggle').addEventListener('click', () => {
    const next = state.settings.theme === 'light' ? 'dark' : 'light';
    state.settings.theme = next;
    applyTheme(next);
    api.saveSettings({ theme: next }).catch(() => {});
  });
  wireConsoleToggle();
  wireBackupButton();
  wireLibrary();
  wireComposer();
  wireCharacterView();
  wireEditor();
  wirePersonas();

  try {
    state.settings = await api.getSettings();
    applyTheme(state.settings.theme);
    // No persona is created for you. Without one, characters simply call you
    // "user", which is a perfectly valid way to run the application.
    await loadPersonas();
    await loadLibrary();
    showView('library');
    showPane('characters');

    await checkModel();
  } catch (err) {
    toast(`Startup failed: ${err.message}`);
  }
}

start();
