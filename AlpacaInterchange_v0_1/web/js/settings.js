// Settings drawer. Everything here is global and sticky.

import { api } from './api.js';
import { state, toast, banner } from './state.js';

// Sliders whose value is echoed next to the label.
const SLIDERS = [
  ['temperature', 2],
  ['top_k', 0],
  ['top_p', 2],
  ['repeat_penalty', 2],
  ['max_new_tokens', 0],
  ['num_ctx', 0],
];

const CHECKS = ['normalize_output', 'normalize_input'];

export async function loadSettings() {
  state.settings = await api.getSettings();
  paint();
  await loadModels();
  await paintGpuNote();
}

function paint() {
  SLIDERS.forEach(([key, decimals]) => {
    const input = document.getElementById(`set-${key}`);
    input.value = state.settings[key];
    label(key, decimals);
    input.oninput = () => label(key, decimals);
  });

  CHECKS.forEach((key) => {
    document.getElementById(`set-${key}`).checked = Boolean(state.settings[key]);
  });

  document.getElementById('set-system_prompt').value = state.settings.system_prompt;
}

function label(key, decimals) {
  const value = Number(document.getElementById(`set-${key}`).value);
  const text = key === 'num_ctx' ? `${(value / 1024).toFixed(0)}k` : value.toFixed(decimals);
  document.getElementById(`lbl-${key}`).textContent = text;
}

async function loadModels() {
  const select = document.getElementById('set-model');
  select.innerHTML = '';

  let models = [];
  try {
    models = (await api.models()).models;
  } catch (err) {
    // Ollama unreachable; fall through to the notice below.
  }

  if (!models.length) {
    const option = document.createElement('option');
    option.value = '';
    option.textContent = 'No models found — is Ollama running?';
    select.appendChild(option);
    return;
  }

  models.forEach((model) => {
    const option = document.createElement('option');
    option.value = model.name;
    const detail = [model.parameter_size, model.quantization].filter(Boolean).join(' ');
    option.textContent = detail ? `${model.name}  (${detail})` : model.name;
    select.appendChild(option);
  });

  const saved = state.settings.model;
  if (saved && models.some((m) => m.name === saved)) {
    select.value = saved;
  } else if (saved) {
    // The last-selected model is gone; say so rather than failing silently.
    const option = document.createElement('option');
    option.value = saved;
    option.textContent = `${saved} — not installed`;
    select.appendChild(option);
    select.value = saved;
  }
}

async function paintGpuNote() {
  const note = document.getElementById('gpu-note');
  try {
    const health = await api.health();
    if (!health.ok) {
      note.textContent = 'Ollama is not reachable on 127.0.0.1:11434.';
      return;
    }
    if (!health.loaded.length) {
      note.textContent = 'No model loaded yet.';
      return;
    }
    // Anything below 100% means part of the model spilled to system RAM,
    // which is the usual cause of a fast card generating slowly.
    const loaded = health.loaded[0];
    note.textContent = `${loaded.name} — ${loaded.gpu_percent}% on GPU`;
  } catch (err) {
    note.textContent = '';
  }
}

export async function saveSettings() {
  const patch = { model: document.getElementById('set-model').value };

  SLIDERS.forEach(([key]) => {
    patch[key] = Number(document.getElementById(`set-${key}`).value);
  });
  CHECKS.forEach((key) => {
    patch[key] = document.getElementById(`set-${key}`).checked;
  });
  patch.system_prompt = document.getElementById('set-system_prompt').value;

  const contextChanged = patch.num_ctx !== state.settings.num_ctx;
  const modelChanged = patch.model !== state.settings.model;

  state.settings = await api.saveSettings(patch);
  banner(state.settings.model ? null : 'No model selected.');
  await paintGpuNote();

  // Saving is the end of the interaction, so the drawer gets out of the way.
  document.getElementById('drawer').classList.add('hidden');

  if (contextChanged || modelChanged) {
    toast('Saved. The next message reloads the model and will be slow.');
  } else {
    toast('Saved.');
  }
}
