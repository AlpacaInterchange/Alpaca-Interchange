// Lorebooks: the Lore tab, and the editor behind each card.
//
// A book is a set of entries, each one a list of trigger keys and a block of
// text. When a key turns up in the recent conversation the text joins the
// prompt for that turn. The format is JanitorAI's, so a book edited here can
// go back there unchanged.

import { api } from './api.js';
import { state, showView, showPane, toast } from './state.js';
import { confirmAction } from './confirm.js';
import { avatarUrl, initials } from './render.js';

let editing = null;
let entries = [];

const POSITIONS = [
  ['before_char', 'Before the character'],
  ['after_char', 'After the character'],
];

const LOGIC = [
  [0, 'AND ANY — any secondary key'],
  [1, 'NOT ALL — not every secondary key'],
  [2, 'NOT ANY — no secondary key'],
  [3, 'AND ALL — every secondary key'],
];

// ------------------------------------------------------------ the grid

export async function loadLore() {
  const data = await api.lorebooks();
  state.lorebooks = data.lorebooks;
  drawGrid(data.folder);
}

function drawGrid(folder) {
  const grid = document.getElementById('lore-grid');
  grid.innerHTML = '';
  document
    .getElementById('lore-empty')
    .classList.toggle('hidden', state.lorebooks.length > 0);

  state.lorebooks.forEach((book) => {
    const card = document.createElement('div');
    card.className = `card lore${book.enabled ? '' : ' off'}`;

    const body = document.createElement('div');
    body.className = 'card-body';

    const title = document.createElement('div');
    title.className = 'card-title';
    title.textContent = book.title;
    body.appendChild(title);

    const facts = document.createElement('div');
    facts.className = 'card-name';
    const count = book.entry_count === 1 ? '1 entry' : `${book.entry_count} entries`;
    facts.textContent = `${count} · scans ${book.scan_depth} messages`;
    body.appendChild(facts);

    if (book.description) {
      const note = document.createElement('div');
      note.className = 'card-bio';
      note.textContent = book.description;
      body.appendChild(note);
    }

    body.appendChild(attachedChip(book.character_ids, 'lore'));
    if (!book.enabled) {
      const off = document.createElement('span');
      off.className = 'tag warn';
      off.textContent = 'switched off';
      body.appendChild(off);
    }

    card.appendChild(body);
    card.addEventListener('click', () => openLorebook(book.id));
    grid.appendChild(card);
  });
}

// Which characters a book or script is attached to, said in words rather than
// as a count - "attached to 2" tells you nothing you wanted to know.
export function attachedChip(ids, kind) {
  const chip = document.createElement('div');
  chip.className = 'attached';
  const names = (ids || [])
    .map((id) => state.characters.find((c) => c.id === id))
    .filter(Boolean)
    .map((c) => c.name);

  if (!names.length) {
    chip.classList.add('none');
    chip.textContent = `Not attached to any character — this ${kind} does nothing yet.`;
    return chip;
  }
  chip.textContent = names.length > 3
    ? `${names.slice(0, 3).join(', ')} +${names.length - 3} more`
    : names.join(', ');
  return chip;
}

// ------------------------------------------------------------ the editor

export async function openLorebook(bookId) {
  editing = await api.lorebook(bookId);
  entries = editing.entries.map((entry) => ({ ...entry }));

  showView('lore');
  document.getElementById('top-title').textContent = editing.title;
  document.getElementById('lore-title').textContent = editing.title;

  document.getElementById('lo-name').value = editing.name || editing.title;
  document.getElementById('lo-description').value = editing.description || '';
  // Books written elsewhere often carry a much deeper scan than is useful
  // here - one sample export asks for 30. Clamped to the offered range on the
  // way in, because a number input holding an out-of-range value quietly
  // refuses to submit the form.
  document.getElementById('lo-scan_depth').value =
    Math.max(1, Math.min(10, Number(editing.scan_depth) || 2));
  document.getElementById('lo-recursion').value = editing.recursion || 1;
  document.getElementById('lo-whole_words').checked = Boolean(editing.whole_words);

  drawCharacterPicker('lo-characters', editing.character_ids);
  drawEntries();
}

// The character list, as checkboxes. Every card in the library is offered,
// because a lorebook about a place or a faction is exactly the kind of thing
// that belongs to several of them at once.
export function drawCharacterPicker(containerId, selected) {
  const box = document.getElementById(containerId);
  box.innerHTML = '';
  const chosen = new Set(selected || []);

  if (!state.characters.length) {
    box.innerHTML = '<p class="note">No characters in the library yet.</p>';
    return;
  }

  state.characters.forEach((character) => {
    const label = document.createElement('label');
    label.className = 'pick';
    label.title = character.title || character.name;

    const input = document.createElement('input');
    input.type = 'checkbox';
    input.value = character.id;
    input.checked = chosen.has(character.id);
    label.appendChild(input);

    label.appendChild(faceNode(character));

    // The card title is the headline, as it is everywhere else in the
    // library, with the character's own name under it.
    const text = document.createElement('span');
    text.className = 'pick-text';

    const card = document.createElement('span');
    card.className = 'pick-card';
    card.textContent = character.title || character.name;
    text.appendChild(card);

    if (character.name && character.name !== (character.title || '')) {
      const who = document.createElement('span');
      who.className = 'pick-name';
      who.textContent = character.name;
      text.appendChild(who);
    }

    label.appendChild(text);
    box.appendChild(label);
  });
}

// A card with no picture gets its initial rather than the browser's broken
// image glyph, the same way the transcript avatars do.
function faceNode(character) {
  if (!character.avatar_path) {
    const stand = document.createElement('span');
    stand.className = 'pick-face fallback';
    stand.textContent = initials(character.name || character.title);
    return stand;
  }
  const image = document.createElement('img');
  image.className = 'pick-face';
  image.loading = 'lazy';
  image.src = avatarUrl(character.avatar_path);
  image.alt = '';
  image.addEventListener('error', () => {
    const stand = document.createElement('span');
    stand.className = 'pick-face fallback';
    stand.textContent = initials(character.name || character.title);
    image.replaceWith(stand);
  });
  return image;
}

export function pickedCharacters(containerId) {
  return [...document.querySelectorAll(`#${containerId} input:checked`)]
    .map((input) => Number(input.value));
}

function drawEntries() {
  const list = document.getElementById('lo-entries');
  list.innerHTML = '';
  document.getElementById('lo-count').textContent =
    entries.length === 1 ? '1 entry' : `${entries.length} entries`;

  entries.forEach((entry, index) => list.appendChild(entryRow(entry, index)));
}

// The hint is carried as hover text, not printed beside the label. An entry
// has a dozen fields and a permanent explanation on each one buries the values
// you actually came to read.
function field(labelText, hint, node) {
  const wrap = document.createElement('label');
  wrap.className = 'field';
  if (hint) wrap.title = hint;
  const span = document.createElement('span');
  span.textContent = labelText;
  wrap.append(span, node);
  return wrap;
}

function textInput(value, onChange, placeholder) {
  const input = document.createElement('input');
  input.type = 'text';
  input.value = value || '';
  if (placeholder) input.placeholder = placeholder;
  input.addEventListener('input', () => onChange(input.value));
  return input;
}

function numberInput(value, min, max, onChange) {
  const input = document.createElement('input');
  input.type = 'number';
  input.min = min;
  input.max = max;
  input.value = value;
  input.addEventListener('input', () => onChange(Number(input.value)));
  return input;
}

function select(options, value, onChange) {
  const node = document.createElement('select');
  options.forEach(([optionValue, label]) => {
    const option = document.createElement('option');
    option.value = optionValue;
    option.textContent = label;
    node.appendChild(option);
  });
  node.value = value;
  node.addEventListener('change', () => onChange(node.value));
  return node;
}

function check(labelText, value, onChange, hint) {
  const label = document.createElement('label');
  label.className = 'check';
  if (hint) label.title = hint;
  const input = document.createElement('input');
  input.type = 'checkbox';
  input.checked = Boolean(value);
  input.addEventListener('change', () => onChange(input.checked));
  label.append(input, document.createTextNode(labelText));
  return label;
}

function entryRow(entry, index) {
  const box = document.createElement('details');
  box.className = `entry${entry.enabled ? '' : ' off'}`;

  const summary = document.createElement('summary');
  const head = document.createElement('span');
  head.className = 'entry-head';
  head.textContent = entry.name || `entry ${index + 1}`;
  summary.appendChild(head);

  const keys = document.createElement('span');
  keys.className = 'entry-keys';
  keys.textContent = entry.constant
    ? 'always on'
    : (entry.keys || []).slice(0, 5).join(', ') || 'no keys — never fires';
  summary.appendChild(keys);
  box.appendChild(summary);

  const body = document.createElement('div');
  body.className = 'entry-body';

  body.appendChild(field('Label', 'Your own name for this entry. Never sent to the model.',
    textInput(entry.name, (v) => { entry.name = v; head.textContent = v; })));

  body.appendChild(field('Keys', 'Comma separated. Any one of them appearing in the recent conversation fires the entry.',
    textInput((entry.keys || []).join(', '), (v) => {
      entry.keys = v.split(',').map((k) => k.trim()).filter(Boolean);
      keys.textContent = entry.constant ? 'always on'
        : entry.keys.slice(0, 5).join(', ') || 'no keys — never fires';
    }, 'laptop, screen, typing')));

  const content = document.createElement('textarea');
  content.rows = 8;
  content.value = entry.content || '';
  content.addEventListener('input', () => { entry.content = content.value; });
  body.appendChild(field('Text', 'What joins the prompt when this entry fires.', content));

  const grid = document.createElement('div');
  grid.className = 'row-fields';
  grid.appendChild(field('Position',
    'Where this sits relative to the character definition. Only applies to always-on entries unless faithful placement is switched on in Settings.',
    select(POSITIONS, entry.position, (v) => { entry.position = v; })));
  grid.appendChild(field('Order',
    'Lower numbers sit closer to the character, and are the last to be dropped if lore has to be trimmed.',
    numberInput(entry.insertion_order, 0, 9999,
      (v) => { entry.insertion_order = v; })));
  grid.appendChild(field('Probability',
    'Percent chance this entry fires when its keys match. Rolled once per turn.',
    numberInput(entry.probability, 0, 100, (v) => { entry.probability = v; })));
  body.appendChild(grid);

  body.appendChild(check('Enabled', entry.enabled, (v) => {
    entry.enabled = v;
    box.classList.toggle('off', !v);
  }, 'Switch this entry off without deleting it.'));
  body.appendChild(check('Always on',
    entry.constant, (v) => {
      entry.constant = v;
      keys.textContent = v ? 'always on'
        : (entry.keys || []).slice(0, 5).join(', ') || 'no keys — never fires';
    }, 'Fires on every turn, ignoring the keys. Always-on entries sit in the cached part of the prompt, so they cost nothing to keep.'));

  const advanced = document.createElement('details');
  advanced.className = 'advanced';
  const advancedHead = document.createElement('summary');
  advancedHead.textContent = 'Secondary and excluded keys';
  advanced.appendChild(advancedHead);

  advanced.appendChild(check('Require secondary keys too', entry.selective,
    (v) => { entry.selective = v; },
    'On, a primary key alone is not enough — the secondary keys below have to agree as well.'));
  advanced.appendChild(field('Secondary keys', 'Comma separated. Combined with the primary keys using the logic below.',
    textInput((entry.secondary_keys || []).join(', '), (v) => {
      entry.secondary_keys = v.split(',').map((k) => k.trim()).filter(Boolean);
    })));
  advanced.appendChild(field('Secondary logic', 'How the secondary keys are combined with a primary key match.',
    select(LOGIC, entry.selective_logic,
      (v) => { entry.selective_logic = Number(v); })));
  advanced.appendChild(field('Excluded keys', 'If any of these appears, the entry is suppressed even when its keys match.',
    textInput((entry.exclude_keys || []).join(', '), (v) => {
      entry.exclude_keys = v.split(',').map((k) => k.trim()).filter(Boolean);
    })));
  advanced.appendChild(check('Case sensitive', entry.case_sensitive,
    (v) => { entry.case_sensitive = v; },
    'Match the keys exactly as written, including capitals.'));
  body.appendChild(advanced);

  const remove = document.createElement('button');
  remove.type = 'button';
  remove.className = 'btn ghost danger';
  remove.textContent = 'Delete entry';
  remove.addEventListener('click', async () => {
    if (!await confirmAction(`Delete the entry "${entry.name}"?`)) return;
    entries.splice(index, 1);
    drawEntries();
  });
  body.appendChild(remove);

  box.appendChild(body);
  return box;
}

// ------------------------------------------------------------ saving

async function save(event) {
  event.preventDefault();
  if (!editing) return;

  const body = {
    name: document.getElementById('lo-name').value.trim(),
    description: document.getElementById('lo-description').value,
    scan_depth: Number(document.getElementById('lo-scan_depth').value) || 2,
    token_budget: editing.token_budget || 0,
    recursion: Number(document.getElementById('lo-recursion').value) || 1,
    whole_words: document.getElementById('lo-whole_words').checked,
    character_ids: pickedCharacters('lo-characters'),
    entries,
  };

  const button = document.getElementById('save-lore-btn');
  button.disabled = true;
  try {
    await api.saveLorebook(editing.id, body);
    await loadLore();
    showView('library');
    showPane('lore');
    toast('Lorebook saved.');
  } catch (err) {
    toast(`Save failed: ${err.message}`);
  } finally {
    button.disabled = false;
  }
}

export function wireLore() {
  document.getElementById('lore-form').addEventListener('submit', save);

  document.getElementById('lo-add').addEventListener('click', () => {
    entries.push({
      id: Math.max(0, ...entries.map((e) => e.id || 0)) + 1,
      name: 'new entry',
      keys: [],
      secondary_keys: [],
      exclude_keys: [],
      content: '',
      enabled: true,
      constant: false,
      selective: false,
      selective_logic: 0,
      case_sensitive: false,
      position: 'before_char',
      insertion_order: 100,
      probability: 100,
      recursion_depth: 1,
      stiched_to: -1,
    });
    drawEntries();
    // A new entry opens straight away; it is empty and needs filling in.
    const list = document.getElementById('lo-entries');
    const last = list.lastElementChild;
    if (last) {
      last.open = true;
      last.scrollIntoView({ block: 'nearest' });
    }
  });

  document.getElementById('cancel-lore-btn').addEventListener('click', () => {
    showView('library');
    showPane('lore');
  });

  document.getElementById('delete-lore-btn').addEventListener('click', async () => {
    if (!editing) return;
    const ok = await confirmAction(
      `Delete the lorebook "${editing.title}"? Its file moves into ` +
      `Lore\\_removed — put it back and rescan to restore it.`
    );
    if (!ok) return;
    await api.deleteLorebook(editing.id);
    await loadLore();
    showView('library');
    showPane('lore');
    toast('Lorebook removed.');
  });

  document.getElementById('new-lore-btn').addEventListener('click', async () => {
    try {
      const created = await api.createLorebook('New lorebook');
      await loadLore();
      await openLorebook(created.id);
    } catch (err) {
      toast(`Could not create it: ${err.message}`);
    }
  });

  document.getElementById('import-lore').addEventListener('change', async (event) => {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    try {
      const created = await api.uploadTo('/api/lorebooks/import', file);
      await loadLore();
      await openLorebook(created.id);
      toast(`Imported ${created.entry_count} entries. Now pick who it applies to.`);
    } catch (err) {
      toast(`Import failed: ${err.message}`);
    }
  });

  document.getElementById('rescan-lore-btn').addEventListener('click', async () => {
    const result = await api.rescan();
    await loadLore();
    toast(result.lorebooks
      ? `Indexed ${result.lorebooks} lorebook(s).`
      : 'No lorebooks found in the Lore folder.');
  });
}
