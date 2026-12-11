// Settings drawer. Everything here is global and sticky.

import { api } from './api.js';
import { state, toast, banner } from './state.js';

// Sliders whose value is echoed next to the label.
const SLIDERS = [
  ['temperature', 2],
  ['top_k', 0],
  ['top_p', 2],
  ['repeat_penalty', 2],
  ['num_ctx', 0],
];

// The two dual-grip ranges. Each is two inputs sharing one track.
const RANGES = ['speech', 'narration'];

// Minimum separation between grips. A collapsed range is not just odd - min
// equal to max is a fixed target, and a fixed target is what causes padding.
const GAP = 30;
const BOUND_MIN = 5;
const BOUND_MAX = 2000;
const POS_MAX = 1000;

// The bar is logarithmic. On a linear 5-2000 scale the useful settings all
// bunch into the first few percent of the track and fine adjustment is
// impossible; on a curve the midpoint of the bar is 100 words, so the range
// people actually work in occupies the middle of the travel while 2000 is
// still reachable at the end.
const RATIO = BOUND_MAX / BOUND_MIN;

function toWords(position) {
  const raw = BOUND_MIN * Math.pow(RATIO, Number(position) / POS_MAX);
  const snapped = Math.round(raw / 5) * 5;
  return Math.max(BOUND_MIN, Math.min(BOUND_MAX, snapped));
}

function toPosition(words) {
  const clamped = Math.max(BOUND_MIN, Math.min(BOUND_MAX, Number(words)));
  return Math.round(POS_MAX * Math.log(clamped / BOUND_MIN) / Math.log(RATIO));
}

// Positions are integers and words are snapped to fives, so converting a word
// count to a position and back can land a step short. These walk to the first
// position that genuinely satisfies the bound, which is what keeps the
// separation exact rather than approximate.
function positionAtLeast(words) {
  let position = toPosition(words);
  while (position < POS_MAX && toWords(position) < words) position += 1;
  return position;
}

function positionAtMost(words) {
  let position = toPosition(words);
  while (position > 0 && toWords(position) > words) position -= 1;
  return position;
}

// A band this narrow relative to its own midpoint produces near-uniform
// replies, which is worth mentioning rather than preventing.
const NARROW_RATIO = 0.25;

const CHECKS = ['normalize_output', 'normalize_input', 'lore_faithful'];

export function wireBackupButton() {
  const button = document.getElementById('backup-now');
  const result = document.getElementById('backup-result');
  button.addEventListener('click', async () => {
    button.disabled = true;
    result.textContent = 'Copying...';
    try {
      // VACUUM INTO, so this is safe mid-session - a plain file copy could
      // miss whatever is still sitting in the write-ahead log.
      const info = await api.backupNow();
      result.textContent = `Saved ${info.name} (${Math.round(info.bytes / 1024)} KB).`;
    } catch (err) {
      result.textContent = `Backup failed: ${err.message}`;
    }
    button.disabled = false;
  });
}

export function wireConsoleToggle() {
  const box = document.getElementById('set-console_visible');
  box.addEventListener('change', () => {
    api.setConsole(box.checked).catch(() => {});
  });
}

export async function loadSettings() {
  state.settings = await api.getSettings();
  paint();
  await loadServers(false);
  await loadModels(false);
  await paintGpuNote();
}

// The servers found on the last scan, keyed by base address.
let servers = {};
let activeServer = null;

function serverValue() {
  return document.getElementById('set-backend').value || 'auto';
}

// The server the model list and notes describe: the pinned one, or whichever
// auto-detection chose.
function shownServer() {
  const value = serverValue();
  return value === 'auto' ? activeServer : servers[value] || null;
}

async function loadServers(refresh) {
  const select = document.getElementById('set-backend');
  const note = document.getElementById('server-note');
  const button = document.getElementById('rescan-servers');

  button.onclick = async (event) => {
    event.preventDefault();
    button.disabled = true;
    button.textContent = 'Scanning...';
    try {
      await loadServers(true);
      await loadModels(false);
      await paintGpuNote();
    } finally {
      button.disabled = false;
      button.textContent = 'Rescan';
    }
  };

  let info = { servers: [], active: null, choice: 'auto' };
  try {
    info = await api.servers(refresh);
  } catch (err) {
    note.textContent = `Could not scan for servers: ${err.message}`;
  }
  servers = {};
  info.servers.forEach((server) => { servers[server.url] = server; });
  activeServer = info.active;

  // Keep whatever is on screen across a rescan, so an unsaved choice is not
  // thrown away; otherwise start from the saved one.
  const previous = refresh && select.options.length ? select.value : info.choice;
  select.innerHTML = '';

  const auto = document.createElement('option');
  auto.value = 'auto';
  auto.textContent = 'Auto-detect';
  select.appendChild(auto);

  info.servers.forEach((server) => {
    const option = document.createElement('option');
    option.value = server.url;
    const count = server.models === 1 ? '1 model' : `${server.models} models`;
    option.textContent = `${server.label} - ${count}`;
    select.appendChild(option);
  });

  if (previous && previous !== 'auto' && !servers[previous]) {
    // A pinned server that is not answering stays pinned, and says so.
    const option = document.createElement('option');
    option.value = previous;
    option.textContent = `${previous} - not answering`;
    select.appendChild(option);
  }
  select.value = previous || 'auto';

  select.onchange = async () => {
    paintServerNote();
    await loadModels(true);
    paintContextNote();
  };
  paintServerNote();
  paintContextNote();
}

function paintServerNote() {
  const note = document.getElementById('server-note');
  const found = Object.values(servers);
  if (!found.length) {
    note.textContent = 'No local LLM server found. Start Ollama, xOllama, ' +
      'llama.cpp (llama-server), LM Studio, KoboldCpp, Jan or another ' +
      'local server, then press Rescan.';
    return;
  }
  const names = found.map((server) => server.label).join(', ');
  if (serverValue() === 'auto') {
    note.textContent = activeServer
      ? `Using ${activeServer.label}. Found: ${names}.`
      : `Found: ${names}.`;
  } else if (servers[serverValue()]) {
    note.textContent = `Found: ${names}.`;
  } else {
    note.textContent = `That server is not answering. Found instead: ${names}.`;
  }
}

function paintContextNote() {
  const note = document.getElementById('ctx-note');
  const server = shownServer();
  if (server && server.kind === 'openai') {
    note.textContent = server.context
      ? `${server.name} was started with a context window of ` +
        `${Math.round(server.context / 1024)}k tokens and sets its own size. ` +
        'Prompts are built to fit whichever of the two is smaller.'
      : `${server.name} sets its own context size when it loads a model, ` +
        'so this slider cannot change it. Keep it no larger than the ' +
        "server's window.";
  } else {
    note.textContent = '';
  }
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

  RANGES.forEach(paintRange);
  document.getElementById('set-system_prompt').value = state.settings.system_prompt;
  document.getElementById('set-custom_server_url').value =
    state.settings.custom_server_url || '';

  // The stored setting is "hide", the control reads "show", and on anything
  // that is not Windows there is no console window to act on at all.
  const consoleBox = document.getElementById('set-console_visible');
  consoleBox.checked = !state.settings.hide_console;
  api.consoleState().then((info) => {
    consoleBox.disabled = !info.available;
    consoleBox.checked = info.available ? info.visible : false;
  }).catch(() => { consoleBox.disabled = true; });
}

function paintRange(name) {
  const lo = document.getElementById(`set-${name}_min`);
  const hi = document.getElementById(`set-${name}_max`);
  lo.value = toPosition(state.settings[`${name}_min`]);
  hi.value = toPosition(state.settings[`${name}_max`]);

  function clamp(moved) {
    let low = toWords(lo.value);
    let high = toWords(hi.value);
    // The separation is enforced in words, not in track position, so it means
    // the same thing at both ends of the curve. Whichever grip was dragged
    // keeps its place; the other yields.
    if (high - low < GAP) {
      if (moved === 'min') {
        hi.value = positionAtLeast(Math.min(BOUND_MAX, low + GAP));
        // If the ceiling stopped it moving far enough, the other grip yields.
        if (toWords(hi.value) - low < GAP) {
          lo.value = positionAtMost(toWords(hi.value) - GAP);
        }
      } else {
        lo.value = positionAtMost(Math.max(BOUND_MIN, high - GAP));
        if (high - toWords(lo.value) < GAP) {
          hi.value = positionAtLeast(toWords(lo.value) + GAP);
        }
      }
    }
    draw();
  }

  function draw() {
    const low = toWords(lo.value);
    const high = toWords(hi.value);
    const fill = document.getElementById(`fill-${name}`);
    fill.style.left = `${(Number(lo.value) / POS_MAX) * 100}%`;
    fill.style.width = `${((Number(hi.value) - Number(lo.value)) / POS_MAX) * 100}%`;
    document.getElementById(`lbl-${name}`).textContent = `${low} – ${high} words`;

    const midpoint = (low + high) / 2;
    const narrow = (high - low) / Math.max(midpoint, 1) < NARROW_RATIO;
    document.getElementById(`hint-${name}`).textContent =
      narrow ? 'Narrow range — replies will be near-uniform length.' : '';
    updatePreview();
  }

  lo.oninput = () => clamp('min');
  hi.oninput = () => clamp('max');
  draw();
}

function updatePreview() {
  const value = (key) => toWords(document.getElementById(`set-${key}`).value);
  const sMax = value('speech_max');
  const nMax = value('narration_max');
  // Words are not tokens, and a reply cut mid-sentence is worse than one that
  // runs long, so the ceiling is deliberately generous.
  document.getElementById('length-cap').textContent =
    Math.max(256, Math.round((sMax + nMax) * 2.5)).toLocaleString();
}

function label(key, decimals) {
  const value = Number(document.getElementById(`set-${key}`).value);
  const text = key === 'num_ctx' ? `${(value / 1024).toFixed(0)}k` : value.toFixed(decimals);
  document.getElementById(`lbl-${key}`).textContent = text;
}

async function loadModels(switched) {
  const select = document.getElementById('set-model');
  select.innerHTML = '';

  const value = serverValue();
  let models = [];
  try {
    models = (await api.models(value === 'auto' ? '' : value)).models;
  } catch (err) {
    // No server answering; fall through to the notice below.
  }

  if (!models.length) {
    const option = document.createElement('option');
    option.value = '';
    option.textContent = Object.keys(servers).length
      ? 'No models found on this server'
      : 'No models found - is a local LLM server running?';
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
  } else if (switched) {
    // A different server was just picked: start on its first model rather
    // than on one it does not have.
    select.value = models[0].name;
  } else if (saved) {
    // The last-selected model is gone; say so rather than failing silently.
    const option = document.createElement('option');
    option.value = saved;
    option.textContent = `${saved} - not on this server`;
    select.appendChild(option);
    select.value = saved;
  }
}

async function paintGpuNote() {
  const note = document.getElementById('gpu-note');
  try {
    const health = await api.health();
    if (!health.ok) {
      note.textContent = health.error || 'No local LLM server is answering.';
      return;
    }
    const server = health.server || {};
    if (!health.loaded.length) {
      note.textContent = server.kind === 'openai'
        ? `${server.label}. It does not report what is loaded.`
        : 'No model loaded yet.';
      return;
    }
    const loaded = health.loaded[0];
    if (loaded.gpu_percent === null || loaded.gpu_percent === undefined) {
      note.textContent = `${loaded.name} - loaded in ${server.name}`;
      return;
    }
    // Anything below 100% means part of the model spilled to system RAM,
    // which is the usual cause of a fast card generating slowly.
    note.textContent = `${loaded.name} - ${loaded.gpu_percent}% on GPU`;
  } catch (err) {
    note.textContent = '';
  }
}

export async function saveSettings() {
  const patch = {
    backend: serverValue(),
    custom_server_url: document.getElementById('set-custom_server_url').value.trim(),
    model: document.getElementById('set-model').value,
  };

  SLIDERS.forEach(([key]) => {
    patch[key] = Number(document.getElementById(`set-${key}`).value);
  });
  CHECKS.forEach((key) => {
    patch[key] = document.getElementById(`set-${key}`).checked;
  });
  RANGES.forEach((name) => {
    patch[`${name}_min`] = toWords(document.getElementById(`set-${name}_min`).value);
    patch[`${name}_max`] = toWords(document.getElementById(`set-${name}_max`).value);
  });
  patch.system_prompt = document.getElementById('set-system_prompt').value;

  const contextChanged = patch.num_ctx !== state.settings.num_ctx;
  const modelChanged = patch.model !== state.settings.model;
  const addressChanged =
    patch.custom_server_url !== (state.settings.custom_server_url || '');

  state.settings = await api.saveSettings(patch);
  banner(state.settings.model ? null : 'No model selected.');
  if (addressChanged) await loadServers(true);
  await paintGpuNote();

  // Saving is the end of the interaction, so the drawer gets out of the way.
  document.getElementById('drawer').classList.add('hidden');

  if (contextChanged || modelChanged) {
    toast('Saved. The next message reloads the model and will be slow.');
  } else {
    toast('Saved.');
  }
}
