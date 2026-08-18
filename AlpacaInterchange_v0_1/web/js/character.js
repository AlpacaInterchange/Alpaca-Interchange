// Character detail: the full card definition, and every saved chat with
// that character.

import { api } from './api.js';
import { state, showView, toast } from './state.js';
import { renderMessage, avatarUrl, formatDate, formatSize } from './render.js';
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

  const image = document.getElementById('detail-image');
  image.src = avatarUrl(character.avatar_path);
  image.alt = character.title || character.name;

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
  await drawChats(characterId);
}

function drawDefinition(character) {
  const container = document.getElementById('detail-fields');
  container.innerHTML = '';

  DEFINITION.forEach(([label, key, hint]) => {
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

    const title = document.createElement('div');
    title.className = 'chat-row-title';
    title.textContent = chat.title || `Chat ${chat.id}`;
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
}
