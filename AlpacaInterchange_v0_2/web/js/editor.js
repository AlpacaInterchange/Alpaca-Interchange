// Character editor. Every card field, in the order they are normally read.

import { api } from './api.js';
import { state, showView, toast } from './state.js';
import { avatarUrl } from './render.js';

const FIELDS = [
  'title',
  'name',
  'chat_name',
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
