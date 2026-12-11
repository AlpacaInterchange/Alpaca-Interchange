// Character editor. Every card field, in the order they are normally read.

import { api } from './api.js';
import { state, showView, toast } from './state.js';
import { avatarUrl } from './render.js';
import { confirmAction } from './confirm.js';

const FIELDS = [
  'title',
  'name',
    'bio',
  'tags',
  'personality',
  'scenario',
  'initial_message',
  'example_dialogs',
];

// Same starting estimate the backend uses before it calibrates itself.
const CHARS_PER_TOKEN = 3.5;

let editing = null;
let pickedImage = null;

// Every opening message this card has, the first being the one used unless a
// chooser offers the rest. One textarea serves all of them - the visible text
// is written back into this array before any switch, so nothing is lost by
// moving between tabs.
let greetings = [''];
let activeGreeting = 0;

function greetingBox() {
  return document.getElementById('ed-initial_message');
}

function stashGreeting() {
  greetings[activeGreeting] = greetingBox().value;
}

function showGreeting(index) {
  activeGreeting = Math.max(0, Math.min(index, greetings.length - 1));
  greetingBox().value = greetings[activeGreeting] || '';
  drawGreetingTabs();
}

function drawGreetingTabs() {
  const strip = document.getElementById('greeting-tabs');
  strip.innerHTML = '';

  greetings.forEach((_, index) => {
    const tab = document.createElement('button');
    tab.type = 'button';
    tab.className = `folder-tab${index === activeGreeting ? ' active' : ''}`;
    tab.textContent = index === 0 ? 'First' : `Alt ${index}`;
    tab.addEventListener('click', () => { stashGreeting(); showGreeting(index); });

    // A card must keep one opening message, so the last tab has no close.
    if (greetings.length > 1) {
      const close = document.createElement('span');
      close.className = 'tab-close';
      close.textContent = '\u00D7';
      close.title = 'Delete this opening message';
      close.addEventListener('click', async (event) => {
        event.stopPropagation();
        const label = index === 0 ? 'the first opening message' : `alternate ${index}`;
        if (!await confirmAction(`Delete ${label}? This cannot be undone.`)) return;
        stashGreeting();
        greetings.splice(index, 1);
        showGreeting(activeGreeting > index ? activeGreeting - 1 : activeGreeting);
      });
      tab.appendChild(close);
    }
    strip.appendChild(tab);
  });

  const add = document.createElement('button');
  add.type = 'button';
  add.className = 'folder-tab add';
  add.textContent = '+';
  add.title = 'Add another opening message';
  add.addEventListener('click', () => {
    stashGreeting();
    greetings.push('');
    showGreeting(greetings.length - 1);
  });
  strip.appendChild(add);
}

export function openEditor(character) {
  editing = character || null;
  pickedImage = null;

  showView('editor');
  const label = character ? character.title || character.name : '';
  document.getElementById('top-title').textContent =
    character ? `Editing ${label}` : 'New character';
  document.getElementById('editor-title').textContent =
    character ? `Edit ${label}` : 'New character';

  FIELDS.forEach((key) => {
    const input = document.getElementById(`ed-${key}`);
    if (!character) {
      input.value = '';
    } else if (key === 'tags') {
      input.value = (character.tags || []).join(', ');
    } else {
      input.value = character[key] || '';
    }
  });

  greetings = [(character && character.initial_message) || ''];
  if (character && Array.isArray(character.alternate_greetings)) {
    greetings.push(...character.alternate_greetings);
  }
  showGreeting(0);

  const preview = document.getElementById('ed-preview');
  if (character && character.avatar_path) {
    preview.src = avatarUrl(character.avatar_path);
    preview.classList.remove('hidden');
  } else {
    preview.classList.add('hidden');
  }
  document.getElementById('ed-image').value = '';

  countTokens();
}

function countTokens() {
  ['personality', 'scenario'].forEach((key) => {
    const text = document.getElementById(`ed-${key}`).value || '';
    const tokens = Math.round(text.length / CHARS_PER_TOKEN);
    const label = document.getElementById(`tok-${key}`);
    if (label) {
      label.textContent = tokens.toLocaleString();
      // Around 2,500 tokens is a sensible ceiling for the main block.
      label.style.color = key === 'personality' && tokens > 2500 ? '#e08a76' : '';
    }
  });
}

async function save(event) {
  event.preventDefault();

  const fields = {};
  FIELDS.forEach((key) => {
    fields[key] = document.getElementById(`ed-${key}`).value;
  });

  // The first tab is the initial message; the rest are the alternates. Empty
  // tabs are dropped rather than saved as blank greetings.
  stashGreeting();
  const kept = greetings.map((g) => (g || '').trim());
  fields.initial_message = kept[0] || '';
  fields.alternate_greetings = JSON.stringify(kept.slice(1).filter(Boolean));

  if (!fields.name.trim()) {
    toast('A character needs a name.');
    return;
  }

  const button = document.getElementById('save-char-btn');
  button.disabled = true;
  try {
    const saved = await api.saveCharacter(fields, pickedImage, editing && editing.id);
    toast(editing ? 'Character updated.' : 'Character created.');
    const { openCharacter } = await import('./character.js');
    await openCharacter(saved.id);
  } catch (err) {
    toast(`Save failed: ${err.message}`);
  } finally {
    button.disabled = false;
  }
}

export function wireEditor() {
  document.getElementById('editor').addEventListener('submit', save);

  document.getElementById('cancel-char-btn').addEventListener('click', async () => {
    if (editing) {
      const { openCharacter } = await import('./character.js');
      await openCharacter(editing.id);
    } else {
      showView('library');
    }
  });

  document.getElementById('ed-image').addEventListener('change', (event) => {
    pickedImage = event.target.files[0] || null;
    greetings = [(character && character.initial_message) || ''];
  if (character && Array.isArray(character.alternate_greetings)) {
    greetings.push(...character.alternate_greetings);
  }
  showGreeting(0);

  const preview = document.getElementById('ed-preview');
    if (pickedImage) {
      preview.src = URL.createObjectURL(pickedImage);
      preview.classList.remove('hidden');
    }
  });

  ['personality', 'scenario'].forEach((key) => {
    document.getElementById(`ed-${key}`).addEventListener('input', countTokens);
  });
}
