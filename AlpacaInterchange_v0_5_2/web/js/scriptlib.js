// Card scripts: the Scripts tab, the source editor, and the test runner.
//
// A script is JavaScript that runs once before every reply. It reads the chat
// through a `context` object and appends to the character's personality or
// scenario. The contract is JanitorAI's, so scripts move between the two.

import { api } from './api.js';
import { state, showView, showPane, toast } from './state.js';
import { confirmAction } from './confirm.js';
import { attachedChip, drawCharacterPicker, pickedCharacters } from './lore.js';

let editing = null;

// ------------------------------------------------------------ the grid

export async function loadScripts() {
  const data = await api.scripts();
  state.scripts = data.scripts;
  state.scriptEngine = data.engine;
  drawGrid();
}

function drawGrid() {
  const grid = document.getElementById('script-grid');
  grid.innerHTML = '';
  document
    .getElementById('script-empty')
    .classList.toggle('hidden', state.scripts.length > 0);

  // Without an engine a script is just a text file. Say so once, at the top,
  // rather than letting every card look like it is doing something.
  const warning = document.getElementById('engine-warning');
  warning.classList.toggle('hidden', state.scriptEngine);
  if (!state.scriptEngine) {
    warning.textContent =
      'No JavaScript engine is installed, so scripts are stored and edited ' +
      'but never run. Install it with: .venv\\Scripts\\python.exe -m pip ' +
      'install dukpy — then restart.';
  }

  state.scripts.forEach((script) => {
    const card = document.createElement('div');
    card.className = `card script${script.enabled ? '' : ' off'}`;

    const body = document.createElement('div');
    body.className = 'card-body';

    const title = document.createElement('div');
    title.className = 'card-title';
    title.textContent = script.title;
    body.appendChild(title);

    const facts = document.createElement('div');
    facts.className = 'card-name';
    facts.textContent = `${script.lines} lines`;
    body.appendChild(facts);

    body.appendChild(attachedChip(script.character_ids, 'script'));

    if (script.notes_list.length) {
      const tags = document.createElement('div');
      tags.className = 'tags';
      const tag = document.createElement('span');
      tag.className = 'tag';
      tag.textContent = script.notes_list.length === 1
        ? '1 portability note' : `${script.notes_list.length} portability notes`;
      tag.title = script.notes_list.map((n) => n.text).join('\n');
      tags.appendChild(tag);
      body.appendChild(tags);
    }

    if (!script.enabled) {
      const off = document.createElement('span');
      off.className = 'tag warn';
      off.textContent = 'switched off';
      body.appendChild(off);
    }

    card.appendChild(body);
    card.addEventListener('click', () => openScript(script.id));
    grid.appendChild(card);
  });
}

// ------------------------------------------------------------ the editor

export async function openScript(scriptId) {
  editing = await api.script(scriptId);

  showView('script');
  document.getElementById('top-title').textContent = editing.title;
  document.getElementById('script-title').textContent = editing.title;
  document.getElementById('sc-title').value = editing.title;
  document.getElementById('sc-source').value = editing.source || '';
  document.getElementById('sc-result').innerHTML = '';

  drawCharacterPicker('sc-characters', editing.character_ids);
  drawNotes(editing.notes_list);
}

function drawNotes(notes) {
  const box = document.getElementById('sc-notes');
  box.innerHTML = '';
  if (!notes || !notes.length) return;

  notes.forEach((note) => {
    const line = document.createElement('p');
    line.className = `note script-note ${note.level}`;
    line.textContent = note.text;
    box.appendChild(line);
  });
}

// ------------------------------------------------------------ test runner

async function runTest() {
  if (!editing) return;
  const box = document.getElementById('sc-result');
  box.innerHTML = '<p class="note">Running…</p>';

  let result;
  try {
    result = await api.testScript(editing.id, {
      source: document.getElementById('sc-source').value,
      message_count: Number(document.getElementById('sc-count').value) || 0,
      last_message: document.getElementById('sc-last').value,
      personality: '(the character definition)',
      scenario: '(the scenario)',
      character_name: 'Character',
      user_name: (state.persona && state.persona.name) || 'user',
    });
  } catch (err) {
    box.innerHTML = '';
    box.appendChild(resultLine('error', `Could not run it: ${err.message}`));
    return;
  }

  box.innerHTML = '';
  drawNotes(result.notes_list);

  if (!result.ok) {
    box.appendChild(resultLine('error', result.error || 'The script failed.'));
  } else {
    const added = result.personality_add || result.scenario_add;
    box.appendChild(resultLine(
      added ? 'good' : 'quiet',
      added
        ? `Ran in ${result.ms} ms and added text.`
        : `Ran in ${result.ms} ms and added nothing. That is a correct result ` +
          `if its conditions were not met on this turn.`
    ));
    if (result.replaced) {
      box.appendChild(resultLine('warn',
        'It replaced the field rather than appending to it. JanitorAI ' +
        'scripts are only meant to add.'));
    }
    if (result.personality_add) {
      box.appendChild(block('Added to personality', result.personality_add));
    }
    if (result.scenario_add) {
      box.appendChild(block('Added to scenario', result.scenario_add));
    }
  }

  if (result.logs && result.logs.length) {
    const text = result.logs.map((l) => `${l.level}: ${l.text}`).join('\n');
    box.appendChild(block('console', text));
  }
}

function resultLine(kind, text) {
  const line = document.createElement('p');
  line.className = `result-line ${kind}`;
  line.textContent = text;
  return line;
}

function block(label, text) {
  const field = document.createElement('div');
  field.className = 'def-field';
  const heading = document.createElement('div');
  heading.className = 'def-label';
  heading.textContent = label;
  const value = document.createElement('pre');
  value.className = 'result-block';
  value.textContent = text;
  field.append(heading, value);
  return field;
}

// ------------------------------------------------------------ saving

async function save(event) {
  event.preventDefault();
  if (!editing) return;

  const button = document.getElementById('save-script-btn');
  button.disabled = true;
  try {
    await api.saveScript(editing.id, {
      title: document.getElementById('sc-title').value.trim(),
      source: document.getElementById('sc-source').value,
      character_ids: pickedCharacters('sc-characters'),
    });
    await loadScripts();
    showView('library');
    showPane('scripts');
    toast('Script saved.');
  } catch (err) {
    toast(`Save failed: ${err.message}`);
  } finally {
    button.disabled = false;
  }
}

export function wireScripts() {
  document.getElementById('script-form').addEventListener('submit', save);
  document.getElementById('sc-run').addEventListener('click', runTest);

  // Tab indents rather than leaving the editor, which is what anyone writing
  // code in a textarea expects it to do.
  document.getElementById('sc-source').addEventListener('keydown', (event) => {
    if (event.key !== 'Tab') return;
    event.preventDefault();
    const box = event.target;
    const at = box.selectionStart;
    box.value = `${box.value.slice(0, at)}  ${box.value.slice(box.selectionEnd)}`;
    box.selectionStart = box.selectionEnd = at + 2;
  });

  document.getElementById('cancel-script-btn').addEventListener('click', () => {
    showView('library');
    showPane('scripts');
  });

  document.getElementById('delete-script-btn').addEventListener('click', async () => {
    if (!editing) return;
    const ok = await confirmAction(
      `Delete the script "${editing.title}"? Its file moves into ` +
      `Scripts\\_removed — put it back and rescan to restore it.`
    );
    if (!ok) return;
    await api.deleteScript(editing.id);
    await loadScripts();
    showView('library');
    showPane('scripts');
    toast('Script removed.');
  });

  document.getElementById('new-script-btn').addEventListener('click', async () => {
    try {
      const created = await api.createScript('New script');
      await loadScripts();
      await openScript(created.id);
    } catch (err) {
      toast(`Could not create it: ${err.message}`);
    }
  });

  document.getElementById('import-script').addEventListener('change', async (event) => {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    try {
      const created = await api.uploadTo('/api/scripts/import', file);
      await loadScripts();
      await openScript(created.id);
      toast('Imported. Now pick who it applies to.');
    } catch (err) {
      toast(`Import failed: ${err.message}`);
    }
  });

  document.getElementById('rescan-script-btn').addEventListener('click', async () => {
    const result = await api.rescan();
    await loadScripts();
    toast(result.scripts
      ? `Indexed ${result.scripts} script(s).`
      : 'No scripts found in the Scripts folder.');
  });
}
