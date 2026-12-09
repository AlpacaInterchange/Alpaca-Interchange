// Character detail: the full card definition, and every saved chat with
// that character.

import { api } from './api.js';
import { state, showView, toast } from './state.js';
import { renderMessage, avatarUrl, setPicture, formatDate, formatSize } from './render.js';
import { confirmAction } from './confirm.js';
import { openChat, startChat } from './chat.js';
import { loadPersonas } from './personas.js';
import { openEditor } from './editor.js';

// Definition fields, in the order a card is normally read.
const DEFINITION = [
  ['Character Bio', 'bio', 'Not sent to the model.'],
  ['Personality', 'personality', 'The main prompt block.'],
  ['Scenario', 'scenario', 'Where you are, when, and how you know each other.'],
  ['Initial Message', 'initial_message', 'The opening turn.'],
  ['Example Dialogs', 'example_dialogs', 'Dropped first when context fills.'],
];

export async function openCharacter(characterId) {
  const character = await api.character(characterId);
  state.character = character;
  showView('character');
  document.getElementById('top-title').textContent =
    character.title || character.name;

  setPicture(document.getElementById('detail-image'), character.avatar_path,
             character.title || character.name);

  document.getElementById('detail-title').textContent =
    character.title || character.name;
  document.getElementById('detail-name').textContent = character.name;
  document.getElementById('detail-chatname').textContent = character.chat_name
    ? `Speaks as "${character.chat_name}"`
    : '';

  // Say plainly who this character will address, so the active persona is
  // never a surprise once the conversation starts.
  await loadPersonas();
  const who = (state.persona && state.persona.name) || 'user';
  document.getElementById('detail-persona').textContent =
    `Will call you "${who}"`;

  const tags = document.getElementById('detail-tags');
  tags.innerHTML = '';
  if (!character.has_definition) {
    const warn = document.createElement('span');
    warn.className = 'tag warn';
    warn.textContent = 'no definition';
    tags.appendChild(warn);
  }
  character.tags.forEach((label) => {
    const tag = document.createElement('span');
    tag.className = 'tag';
    tag.textContent = label;
    tags.appendChild(tag);
  });

  drawDefinition(character);
  await drawAttachments(characterId);
  await drawChats(characterId);
}

// What this character carries beyond its own card. Kept on the character page
// rather than only on the Lore and Scripts tabs, because "what will actually
// be in this conversation" is a question you ask from here.
async function drawAttachments(characterId) {
  const list = document.getElementById('attachment-list');
  list.innerHTML = '';

  let data;
  try {
    data = await api.attachments(characterId);
  } catch (err) {
    return;
  }

  if (!data.lorebooks.length && !data.scripts.length) {
    const note = document.createElement('p');
    note.className = 'note';
    note.textContent =
      'Nothing attached. Open a book on the Lore tab or a script on the ' +
      'Scripts tab and tick this character to attach one.';
    list.appendChild(note);
    return;
  }

  const rows = [
    ...data.lorebooks.map((book) => ({
      kind: 'lore',
      id: book.id,
      title: book.title,
      meta: book.entry_count === 1 ? '1 entry' : `${book.entry_count} entries`,
      enabled: book.enabled,
    })),
    ...data.scripts.map((script) => ({
      kind: 'script',
      id: script.id,
      title: script.title,
      meta: data.engine ? 'runs before every reply' : 'no engine — will not run',
      enabled: script.enabled && data.engine,
    })),
  ];

  rows.forEach((row) => {
    const node = document.createElement('div');
    node.className = `chat-row attachment ${row.kind}`;

    const main = document.createElement('div');
    main.className = 'chat-row-main';

    const title = document.createElement('div');
    title.className = 'chat-row-title';
    title.textContent = row.title;
    main.appendChild(title);

    const meta = document.createElement('div');
    meta.className = 'chat-row-meta';
    meta.textContent = row.enabled
      ? `${row.kind === 'lore' ? 'Lorebook' : 'Script'} · ${row.meta}`
      : `${row.kind === 'lore' ? 'Lorebook' : 'Script'} · ${row.meta} · switched off`;
    main.appendChild(meta);

    main.addEventListener('click', async () => {
      if (row.kind === 'lore') {
        const { openLorebook } = await import('./lore.js');
        await openLorebook(row.id);
      } else {
        const { openScript } = await import('./scriptlib.js');
        await openScript(row.id);
      }
    });

    node.appendChild(main);
    list.appendChild(node);
  });
}

function greetingField(character) {
  const openings = [character.initial_message || '']
    .concat(character.alternate_greetings || [])
    .map((text) => (text || '').trim());

  const field = document.createElement('div');
  field.className = 'def-field';

  const heading = document.createElement('div');
  heading.className = 'def-label';
  heading.textContent = openings.length > 1
    ? `Opening Messages — ${openings.length} to choose from when a chat starts.`
    : 'Opening Message — the opening turn.';
  field.appendChild(heading);

  const body = document.createElement('div');
  body.className = 'def-value';

  function show(index) {
    body.innerHTML = openings[index]
      ? renderMessage(openings[index])
      : '<span class="empty-value">empty</span>';
    [...strip.children].forEach((tab, i) =>
      tab.classList.toggle('active', i === index));
  }

  const strip = document.createElement('div');
  strip.className = 'folder-tabs greeting-tabs';
  openings.forEach((_, index) => {
    const tab = document.createElement('button');
    tab.type = 'button';
    tab.className = 'folder-tab';
    tab.textContent = index === 0 ? 'First' : `Alt ${index}`;
    tab.addEventListener('click', () => show(index));
    strip.appendChild(tab);
  });

  // A card with a single opening needs no tabs at all.
  if (openings.length > 1) field.appendChild(strip);
  field.appendChild(body);
  show(0);
  return field;
}

function drawDefinition(character) {
  const container = document.getElementById('detail-fields');
  container.innerHTML = '';

  DEFINITION.forEach(([label, key, hint]) => {
    // The opening message is not one value but a set, so it gets the same tab
    // strip the editor uses - read-only here, but showing at a glance that a
    // card has more than one way to begin.
    if (key === 'initial_message') {
      container.appendChild(greetingField(character));
      return;
    }

    const field = document.createElement('div');
    field.className = 'def-field';

    const heading = document.createElement('div');
    heading.className = 'def-label';
    heading.textContent = hint ? `${label} — ${hint}` : label;
    field.appendChild(heading);

    const value = document.createElement('div');
    const text = (character[key] || '').trim();
    if (text) {
      // Bios sometimes arrive containing HTML. Rendering it as
      // marked-up text would let a downloaded card inject markup, so tags are
      // stripped and only the words are shown.
      value.className = 'def-value';
      value.innerHTML =
        key === 'bio'
          ? renderMessage(text.replace(/<[^>]+>/g, ''))
          : renderMessage(text);
    } else {
      value.className = 'def-value empty-value';
      value.textContent = 'empty';
    }
    field.appendChild(value);
    container.appendChild(field);
  });
}

async function drawChats(characterId) {
  const { chats } = await api.chats(characterId);
  const list = document.getElementById('chat-list');
  list.innerHTML = '';
  document.getElementById('chat-list-empty').classList.toggle('hidden', chats.length > 0);

  chats.forEach((chat) => {
    const row = document.createElement('div');
    row.className = 'chat-row';

    const main = document.createElement('div');
    main.className = 'chat-row-main';

    // Who you were in this conversation, not who you were talking to - the
    // character's name is already the heading of the page these rows sit on,
    // so repeating it on every row says nothing. The persona is what actually
    // distinguishes one chat from another.
    const title = document.createElement('div');
    title.className = 'chat-row-title';
    title.textContent =
      (chat.persona_name || '').trim() || 'user';
    main.appendChild(title);

    const meta = document.createElement('div');
    meta.className = 'chat-row-meta';
    meta.textContent =
      `Started ${formatDate(chat.started_at || chat.created_at)} · ` +
      `${chat.message_count} messages · ${formatSize(chat.size_bytes)}`;
    main.appendChild(meta);

    main.addEventListener('click', async () => {
      openChat(await api.chat(chat.id));
    });
    row.appendChild(main);

    // Export sits next to delete because they are the two things you do to a
    // whole conversation, and because having a copy is what makes deleting
    // one a comfortable decision.
    const save = document.createElement('button');
    save.className = 'trash';
    save.type = 'button';
    save.title = 'Save this chat to a file';
    save.textContent = '\u2913';
    save.addEventListener('click', (event) => {
      event.stopPropagation();
      window.location.href = `/api/chats/${chat.id}/export`;
    });
    row.appendChild(save);

    const trash = document.createElement('button');
    trash.className = 'trash';
    trash.type = 'button';
    trash.title = 'Delete this chat';
    trash.textContent = '🗑';
    trash.addEventListener('click', async (event) => {
      event.stopPropagation();
      const ok = await confirmAction(
        `Delete "${chat.title || `Chat ${chat.id}`}"? ` +
        `${chat.message_count} messages will be removed from the list.`
      );
      if (!ok) return;
      await api.deleteChat(chat.id);
      await drawChats(characterId);
      toast('Chat deleted.');
    });
    row.appendChild(trash);

    list.appendChild(row);
  });
}

export function wireCharacterView() {
  document.getElementById('start-chat-btn').addEventListener('click', () => {
    startChat(state.character);
  });
  document.getElementById('edit-char-btn').addEventListener('click', () => {
    openEditor(state.character);
  });

  document.getElementById('delete-char-btn').addEventListener('click', async () => {
    const character = state.character;
    if (!character) return;
    const label = character.title || character.name;
    const ok = await confirmAction(
      `Delete "${label}" permanently? Its card files are deleted from the ` +
      `folder and its chats are hidden. This cannot be undone.`
    );
    if (!ok) return;
    try {
      const result = await api.deleteCharacter(character.id);
      const { loadLibrary } = await import('./library.js');
      showView('library');
      await loadLibrary(document.getElementById('search').value);
      toast(result.files_deleted.length
        ? `Deleted ${result.files_deleted.join(' and ')}.`
        : 'Deleted.');
    } catch (err) {
      toast(`Could not delete: ${err.message}`);
    }
  });
}
