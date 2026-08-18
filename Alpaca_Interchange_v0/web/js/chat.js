// Chat view: transcript rendering, streaming, swipes, edits, greeting choice.

import { api } from './api.js';
import { state, showView, toast, updateMeter } from './state.js';
import { renderMessage, avatarNode, avatarUrl } from './render.js';

// ------------------------------------------------------------ starting

export async function startChat(character) {
  const greetings = character.alternate_greetings || [];

  // A card with one greeting opens straight into the conversation. Only
  // cards carrying alternatives get the chooser.
  if (greetings.length === 0) {
    await createChat(character, null);
    return;
  }

  state.character = character;
  showView('greeting');
  document.getElementById('top-title').textContent = character.name;

  const list = document.getElementById('greeting-list');
  list.innerHTML = '';

  const options = [character.initial_message, ...greetings].filter(Boolean);
  options.forEach((text, index) => {
    const node = document.createElement('div');
    node.className = 'greeting-option';
    node.innerHTML = renderMessage(text);
    node.addEventListener('click', () =>
      createChat(character, index === 0 ? null : index - 1)
    );
    list.appendChild(node);
  });
}

async function createChat(character, greetingIndex) {
  try {
    const body = { character_id: character.id };
    if (greetingIndex !== null) body.greeting_index = greetingIndex;
    openChat(await api.createChat(body));
  } catch (err) {
    toast(`Could not start chat: ${err.message}`);
  }
}

// ------------------------------------------------------------ rendering

export function openChat(data) {
  state.chat = data.chat;
  state.character = data.character;
  state.persona = data.persona;
  state.messages = data.messages;

  showView('chat');
  document.getElementById('top-title').textContent = data.character.name;

  const avatar = document.getElementById('top-avatar');
  avatar.src = avatarUrl(data.character.avatar_path);
  avatar.classList.remove('hidden');

  drawMessages();
  refreshMeter();
}

function refreshMeter() {
  if (!state.chat) return;
  api.context(state.chat.id).then(updateMeter).catch(() => {});
}

function drawMessages() {
  const container = document.getElementById('messages');
  container.innerHTML = '';

  const anyEvicted = state.messages.some((m) => !m.in_context);
  let dividerDrawn = false;

  state.messages.forEach((message) => {
    // The divider marks where the character's memory ends. Everything above
    // it is still in the transcript - eviction only removes it from the
    // prompt, never from the database.
    if (anyEvicted && !dividerDrawn && message.in_context) {
      const divider = document.createElement('div');
      divider.className = 'divider';
      divider.textContent = 'earlier messages are no longer in the character’s memory';
      container.appendChild(divider);
      dividerDrawn = true;
    }
    container.appendChild(buildMessage(message));
  });

  container.scrollTop = container.scrollHeight;
}

function buildMessage(message) {
  const isUser = message.role === 'user';
  const row = document.createElement('div');
  row.className = `msg ${isUser ? 'user' : 'char'}${message.in_context ? '' : ' evicted'}`;
  row.dataset.id = message.id;

  const name = isUser
    ? (state.persona && state.persona.name) || 'You'
    : state.character.name;
  const avatarSrc = isUser
    ? (state.persona && state.persona.avatar_path) || null
    : state.character.avatar_path;
  row.appendChild(avatarNode(avatarSrc, name));

  const column = document.createElement('div');
  column.className = 'col';

  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  bubble.innerHTML = renderMessage(message.content);
  column.appendChild(bubble);

  const tools = document.createElement('div');
  tools.className = 'msg-tools';

  const isLast = state.messages[state.messages.length - 1].id === message.id;
  if (!isUser && isLast) {
    tools.appendChild(button('Regenerate', () => swipe(message.id)));
    if (message.siblings > 1) {
      const count = document.createElement('span');
      count.className = 'swipe-count';
      count.textContent = `${message.siblings} versions`;
      tools.appendChild(count);
    }
  }
  tools.appendChild(button('Edit', () => edit(message)));
  column.appendChild(tools);

  row.appendChild(column);
  return row;
}

function button(label, handler) {
  const node = document.createElement('button');
  node.type = 'button';
  node.textContent = label;
  node.addEventListener('click', handler);
  return node;
}

async function edit(message) {
  const next = window.prompt('Edit message', message.content_raw || message.content);
  if (next === null || !next.trim()) return;
  try {
    // Editing creates a sibling rather than mutating, so the original branch
    // survives and can be returned to.
    openChat(await api.editMessage(message.id, next));
  } catch (err) {
    toast(`Edit failed: ${err.message}`);
  }
}

// ------------------------------------------------------------ generation

export async function sendMessage(text) {
  if (!state.chat || state.streaming) return;

  const input = document.getElementById('input');
  input.value = '';
  input.style.height = 'auto';

  try {
    const data = await api.send(state.chat.id, text);
    state.messages = data.messages;
    drawMessages();
  } catch (err) {
    toast(`Could not send: ${err.message}`);
    return;
  }

  await runStream(`/api/chats/${state.chat.id}/generate`);
}

async function swipe(messageId) {
  if (state.streaming) return;
  await runStream(`/api/messages/${messageId}/swipe`, true);
}

async function runStream(url, replaceLast = false) {
  state.streaming = true;
  document.getElementById('send').disabled = true;

  const container = document.getElementById('messages');
  if (replaceLast && container.lastElementChild) {
    container.lastElementChild.remove();
  }

  // A placeholder bubble that fills as tokens arrive.
  const row = document.createElement('div');
  row.className = 'msg char';
  row.appendChild(avatarNode(state.character.avatar_path, state.character.name));
  const column = document.createElement('div');
  column.className = 'col';
  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  bubble.textContent = '…';
  column.appendChild(bubble);
  row.appendChild(column);
  container.appendChild(row);
  container.scrollTop = container.scrollHeight;

  let buffer = '';
  let failed = false;
  try {
    await api.stream(url, (event) => {
      if (event.event === 'token') {
        buffer += event.text;
        bubble.innerHTML = renderMessage(buffer);
        container.scrollTop = container.scrollHeight;
      } else if (event.event === 'context') {
        updateMeter(event);
      } else if (event.event === 'error') {
        failed = true;
        toast(event.message);
      } else if (event.event === 'done' && event.tokens_per_second) {
        toast(`${event.tokens_per_second} tok/s`);
      }
    });
  } catch (err) {
    failed = true;
    toast(`Generation failed: ${err.message}`);
  }

  // Nothing came back: drop the placeholder rather than leaving an empty
  // bubble sitting in the transcript looking like the character said nothing.
  if (failed && !buffer.trim()) row.remove();

  state.streaming = false;
  document.getElementById('send').disabled = false;

  try {
    // Reload so ids, sibling counts and in_context flags are authoritative.
    const data = await api.chat(state.chat.id);
    state.messages = data.messages;
    state.chat = data.chat;
    drawMessages();
    refreshMeter();
  } catch (err) {
    // Leave the streamed text on screen if the reload fails.
  }
}
