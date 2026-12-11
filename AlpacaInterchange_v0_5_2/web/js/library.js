// Library view: the card gallery.

import { api } from './api.js';
import { state, showView, toast } from './state.js';
import { avatarUrl, setPicture } from './render.js';
import { openCharacter } from './character.js';

export async function loadLibrary(query = '') {
  const data = await api.characters(query);
  state.characters = data.characters;
  drawGrid();
}

function drawGrid() {
  const grid = document.getElementById('grid');
  grid.innerHTML = '';
  document
    .getElementById('library-empty')
    .classList.toggle('hidden', state.characters.length > 0);

  state.characters.forEach((character) => {
    const card = document.createElement('div');
    card.className = 'card';

    const image = document.createElement('img');
    image.loading = 'lazy';
    setPicture(image, character.avatar_path, character.title || character.name);
    image.alt = character.title || character.name;
    card.appendChild(image);

    const body = document.createElement('div');
    body.className = 'card-body';

    // The card title is the headline - it names the scene, which is what a
    // collection is actually browsed by. The character's own name sits under
    // it in a lighter weight.
    const title = document.createElement('div');
    title.className = 'card-title';
    title.textContent = character.title || character.name;
    body.appendChild(title);

    if (character.name && character.name !== (character.title || '')) {
      const name = document.createElement('div');
      name.className = 'card-name';
      name.textContent = character.name;
      body.appendChild(name);
    }

    if (character.bio) {
      const bio = document.createElement('div');
      bio.className = 'card-bio';
      // Bio is user-facing only and never reaches the model.
      bio.textContent = character.bio.replace(/<[^>]+>/g, '');
      body.appendChild(bio);
    }

    const tags = document.createElement('div');
    tags.className = 'tags';

    // A card exported from a bot whose creator hid the definition arrives
    // with an empty Personality. Say so here rather than letting it surface
    // as a character that behaves like nobody in particular.
    if (!character.has_definition) {
      const warn = document.createElement('span');
      warn.className = 'tag warn';
      warn.textContent = 'no definition';
      warn.title =
        'This card has no Personality text. The creator hid it before export. ' +
        'Open it and write one, or it will chat from its greeting alone.';
      tags.appendChild(warn);
    }

    character.tags.slice(0, 3).forEach((label) => {
      const tag = document.createElement('span');
      tag.className = 'tag';
      tag.textContent = label;
      tags.appendChild(tag);
    });

    if (tags.childElementCount) body.appendChild(tags);

    card.appendChild(body);
    // Clicking a card opens its page, not a chat - that is where the
    // definition and the existing conversations live.
    card.addEventListener('click', () => openCharacter(character.id));
    grid.appendChild(card);
  });
}

// A saved chat and a bare character card are both .json, so the one Import
// control has to tell them apart. The chat format announces itself, which is
// cheaper and more reliable than asking the user to pick the right button.
async function looksLikeChatFile(file) {
  if (!file.name.toLowerCase().endsWith('.json')) return false;
  try {
    const text = await file.slice(0, 4096).text();
    return text.includes('"alpaca_interchange_chat"');
  } catch (err) {
    return false;
  }
}

export async function importCard(file) {
  if (await looksLikeChatFile(file)) {
    try {
      const result = await api.importChat(file);
      await loadLibrary(document.getElementById('search').value);
      toast(`Restored ${result.chats} chat(s), ${result.messages} messages.`);
      return null;
    } catch (err) {
      toast(`Could not restore that chat: ${err.message}`);
      return null;
    }
  }

  try {
    const created = await api.importCard(file);
    await loadLibrary(document.getElementById('search').value);
    if (file.name.toLowerCase().endsWith('.json')) {
      toast(
        'Imported. A bare .json carries no image — put the .json and its .png ' +
        'together in the Character Card folder and Rescan to get the picture too.'
      );
    } else {
      toast('Card imported.');
    }
    return created;
  } catch (err) {
    toast(`Import failed: ${err.message}`);
    return null;
  }
}

export async function rescan() {
  const result = await api.rescan();
  await loadLibrary(document.getElementById('search').value);
  toast(result.added ? `Indexed ${result.added} new card(s).` : 'No new cards found.');
}
