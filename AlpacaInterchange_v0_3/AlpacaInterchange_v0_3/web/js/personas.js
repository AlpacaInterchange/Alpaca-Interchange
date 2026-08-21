// Persona cards. Same shape as a character card, blue-edged, and carrying only
// the four fields a persona needs: Name, Age, Gender, Description.

import { api } from './api.js';
import { state, showView, toast } from './state.js';
import { avatarUrl, initials } from './render.js';
import { confirmAction } from './confirm.js';

let editing = null;
let pickedImage = null;

export async function loadPersonas() {
  const data = await api.personas();
  state.personas = data.personas;
  state.activePersonaId = data.active_id;
  // Keep the active persona on hand so chats and character pages can show it.
  state.persona = data.personas.find((p) => p.id === data.active_id) || null;
  drawGrid();
}

function drawGrid() {
  const grid = document.getElementById('persona-grid');
  grid.innerHTML = '';
  document
    .getElementById('persona-empty')
    .classList.toggle('hidden', state.personas.length > 0);

  state.personas.forEach((persona) => {
    const card = document.createElement('div');
    card.className = 'card persona';

    if (persona.avatar_path) {
      const image = document.createElement('img');
      image.loading = 'lazy';
      image.src = avatarUrl(persona.avatar_path);
      image.alt = persona.name || 'persona';
      card.appendChild(image);
    } else {
      const placeholder = document.createElement('div');
      placeholder.className = 'placeholder';
      placeholder.textContent = initials(persona.name || 'user');
      card.appendChild(placeholder);
    }

    const body = document.createElement('div');
    body.className = 'card-body';

    const title = document.createElement('div');
    title.className = 'card-title';
    // A persona with no name still reads correctly: characters call you "user".
    title.textContent = persona.name || 'user';
    body.appendChild(title);

    const facts = [persona.age, persona.gender].filter(Boolean).join(' · ');
    if (facts) {
      const line = document.createElement('div');
      line.className = 'persona-facts';
      line.textContent = facts;
      body.appendChild(line);
    }

    if (persona.description) {
      const description = document.createElement('div');
      description.className = 'card-bio';
      description.textContent = persona.description;
      body.appendChild(description);
    }

    if (persona.is_active) {
      const chip = document.createElement('span');
      chip.className = 'persona-active';
      chip.textContent = 'in use';
      body.appendChild(chip);
    }

    card.appendChild(body);

    const tools = document.createElement('div');
    tools.className = 'card-body';
    tools.style.paddingTop = '0';
    tools.style.display = 'flex';
    tools.style.gap = '6px';

    if (!persona.is_active) {
      tools.appendChild(smallButton('Use', async (event) => {
        event.stopPropagation();
        await api.activatePersona(persona.id);
        await loadPersonas();
        toast(`${persona.name || 'user'} is now your persona.`);
      }));
    }
    tools.appendChild(smallButton('Edit', (event) => {
      event.stopPropagation();
      openPersonaEditor(persona);
    }));
    tools.appendChild(smallButton('Delete', async (event) => {
      event.stopPropagation();
      const ok = await confirmAction(
        `Delete the persona "${persona.name || 'user'}"?`
      );
      if (!ok) return;
      await api.deletePersona(persona.id);
      await loadPersonas();
      toast('Persona deleted.');
    }));

    card.appendChild(tools);
    card.addEventListener('click', () => openPersonaEditor(persona));
    grid.appendChild(card);
  });
}

function smallButton(label, handler) {
  const node = document.createElement('button');
  node.type = 'button';
  node.textContent = label;
  node.style.cssText =
    'background:none;border:0;color:var(--dim);font-size:12px;' +
    'cursor:pointer;padding:2px 6px;border-radius:6px;';
  node.addEventListener('click', handler);
  return node;
}

const FIELDS = ['name', 'age', 'gender', 'description'];

export function openPersonaEditor(persona) {
  editing = persona || null;
  pickedImage = null;

  showView('persona');
  const label = persona ? persona.name || 'persona' : 'New persona';
  document.getElementById('top-title').textContent = label;
  document.getElementById('persona-title').textContent =
    persona ? `Edit ${label}` : 'New persona';

  FIELDS.forEach((key) => {
    document.getElementById(`pe-${key}`).value = persona ? persona[key] || '' : '';
  });

  const preview = document.getElementById('pe-preview');
  if (persona && persona.avatar_path) {
    preview.src = avatarUrl(persona.avatar_path);
    preview.classList.remove('hidden');
  } else {
    preview.classList.add('hidden');
  }
  document.getElementById('pe-image').value = '';
}

async function save(activate) {
  const fields = {};
  FIELDS.forEach((key) => {
    fields[key] = document.getElementById(`pe-${key}`).value;
  });

  try {
    const saved = await api.savePersona(fields, pickedImage, editing && editing.id);
    if (activate) await api.activatePersona(saved.id);
    await loadPersonas();
    showView('library');
    showPane('personas');
    toast(activate ? 'Persona saved and in use.' : 'Persona saved.');
  } catch (err) {
    toast(`Save failed: ${err.message}`);
  }
}

export function showPane(which) {
  const characters = which === 'characters';
  document.getElementById('pane-characters').classList.toggle('hidden', !characters);
  document.getElementById('pane-personas').classList.toggle('hidden', characters);
  document.getElementById('tab-characters').classList.toggle('active', characters);
  document.getElementById('tab-personas').classList.toggle('active', !characters);
  state.pane = which;
}

export function wirePersonas() {
  document.getElementById('tab-characters')
    .addEventListener('click', () => showPane('characters'));
  document.getElementById('tab-personas')
    .addEventListener('click', async () => {
      showPane('personas');
      await loadPersonas();
    });

  document.getElementById('new-persona-btn')
    .addEventListener('click', () => openPersonaEditor(null));

  document.getElementById('persona-form').addEventListener('submit', (event) => {
    event.preventDefault();
    save(false);
  });
  document.getElementById('use-persona-btn')
    .addEventListener('click', () => save(true));
  document.getElementById('cancel-persona-btn').addEventListener('click', () => {
    showView('library');
    showPane('personas');
  });

  document.getElementById('pe-image').addEventListener('change', (event) => {
    pickedImage = event.target.files[0] || null;
    const preview = document.getElementById('pe-preview');
    if (pickedImage) {
      preview.src = URL.createObjectURL(pickedImage);
      preview.classList.remove('hidden');
    }
  });
}
