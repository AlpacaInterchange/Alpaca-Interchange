// Chat view: transcript rendering, streaming, version navigation, inline
// editing, and the greeting chooser.

import { state, showView, toast, updateMeter } from './state.js';
import { renderMessage, avatarNode, avatarUrl, setAvatarToggle } from './render.js';
import { api } from './api.js';

// Message width is handled entirely in the stylesheet: the column carries the
// maximum width and the bubble takes its content's width inside it. A short
// message therefore sits on one line because it is narrow, not because
// wrapping was switched off - which is what previously pushed longer lines off
// the edge of the window.

// ------------------------------------------------------------ starting

export async function startChat(character) {
  const greetings = character.alternate_greetings || [];

  // A card with one greeting opens straight into the conversation. Only cards
  // carrying alternatives get the chooser.
  if (greetings.length === 0) {
    await createChat(character, null);
    return;
  }

  state.character = character;
  showView('greeting');
  document.getElementById('top-title').textContent =
    character.title || character.name;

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

async function reload() {
  const data = await api.chat(state.chat.id);
  state.chat = data.chat;
  state.messages = data.messages;
  state.persona = data.persona;
  drawMessages();
  refreshMeter();
}

function refreshMeter() {
  if (!state.chat) return;
  api.context(state.chat.id).then(updateMeter).catch(() => {});
}

// Set once, read on every redraw, so the choice survives new messages.
setAvatarToggle(() => {
  state.settings.big_avatars = !state.settings.big_avatars;
  applyAvatarSize();
  api.saveSettings({ big_avatars: state.settings.big_avatars }).catch(() => {});
});

function applyAvatarSize() {
  document.getElementById('messages')
    .classList.toggle('big-avatars', Boolean(state.settings.big_avatars));
}

function drawMessages() {
  const container = document.getElementById('messages');
  container.innerHTML = '';
  applyAvatarSize();

  const anyEvicted = state.messages.some((m) => !m.in_context);
  let dividerDrawn = false;

  state.messages.forEach((message) => {
    // The divider marks where the character's memory ends. Everything above it
    // is still in the transcript - eviction only removes it from the prompt.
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

  const personaName = (state.persona && state.persona.name) || 'user';
  const name = isUser ? personaName : state.character.name;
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
    // No separate Regenerate control: the forward arrow already rolls a new
    // version once you are at the end of the list, so a button beside it was
    // a second name for the same action.
    tools.appendChild(versionArrows(message));
    // Carry on from where the reply stopped, without having to say anything.
    const extend = button('\u00BB', () => continueReply(message.id));
    extend.title = 'Continue this reply';
    extend.className = 'extend';
    tools.appendChild(extend);
  }
  tools.appendChild(button('Edit', () => editInPlace(message, column, bubble, tools)));
  column.appendChild(tools);

  row.appendChild(column);
  return row;
}

// ------------------------------------------------------- version arrows

function versionArrows(message) {
  const ids = message.sibling_ids || [message.id];
  const index = ids.indexOf(message.id);
  const box = document.createElement('div');
  box.className = 'versions';

  const back = document.createElement('button');
  back.type = 'button';
  back.textContent = '‹';
  back.title = 'Previous version';
  back.disabled = index <= 0;
  back.addEventListener('click', () => selectVersion(ids[index - 1]));
  box.appendChild(back);

  const count = document.createElement('span');
  count.className = 'count';
  count.textContent = `${index + 1}/${ids.length}`;
  box.appendChild(count);

  const forward = document.createElement('button');
  forward.type = 'button';
  forward.textContent = '›';
  forward.title =
    index >= ids.length - 1 ? 'Generate another version' : 'Next version';
  // At the end of the list, forward rolls a new version rather than stopping.
  forward.addEventListener('click', () =>
    index >= ids.length - 1 ? swipe(message.id) : selectVersion(ids[index + 1])
  );
  box.appendChild(forward);

  return box;
}

async function selectVersion(messageId) {
  if (!messageId || state.streaming) return;
  try {
    await api.patchChat(state.chat.id, { active_leaf_id: messageId });
    await reload();
  } catch (err) {
    toast(`Could not switch version: ${err.message}`);
  }
}

// ------------------------------------------------------- inline editing

function editInPlace(message, column, bubble, tools) {
  if (column.querySelector('.edit-box')) return;

  // Take the bubble's rendered size before it is hidden, so the editor opens
  // at exactly the shape the message already had rather than collapsing to a
  // textarea's default and jumping to a fixed row count.
  const shape = bubble.getBoundingClientRect();

  const box = document.createElement('textarea');
  box.className = 'edit-box';
  box.value = message.content_raw || message.content;
  box.style.width = `${Math.max(shape.width, 220)}px`;
  box.rows = 1;

  // Height follows the content, on open and on every keystroke, so the box is
  // the size of the text instead of a scrolling window inside the transcript.
  function fit() {
    box.style.height = 'auto';
    box.style.height = `${box.scrollHeight}px`;
  }
  box.addEventListener('input', fit);

  const actions = document.createElement('div');
  actions.className = 'edit-actions';

  const save = document.createElement('button');
  save.type = 'button';
  save.className = 'primary';
  save.textContent = 'Save';

  const cancel = document.createElement('button');
  cancel.type = 'button';
  cancel.textContent = 'Cancel';

  actions.append(save, cancel);

  bubble.classList.add('hidden');
  tools.classList.add('hidden');
  column.append(box, actions);
  fit();
  box.focus();
  box.setSelectionRange(box.value.length, box.value.length);

  function close() {
    box.remove();
    actions.remove();
    bubble.classList.remove('hidden');
    tools.classList.remove('hidden');
  }

  cancel.addEventListener('click', close);
  box.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') close();
    // Ctrl+Enter saves; plain Enter keeps its normal newline behaviour, since
    // an edit box is exactly where multi-line text matters.
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) commit();
  });
  save.addEventListener('click', commit);

  async function commit() {
    const text = box.value.trim();
    if (!text) {
      toast('An empty message cannot be saved.');
      return;
    }
    save.disabled = true;
    try {
      const result = await api.editMessage(message.id, text);
      state.chat = result.chat;
      state.messages = result.messages;
      state.persona = result.persona;
      drawMessages();
      // Editing forks the conversation, so an edited turn of yours has no
      // reply under it yet. Continue straight into one instead of leaving the
      // chat looking like it lost its answer.
      if (result.needs_generation) {
        await runStream(`/api/chats/${state.chat.id}/generate`);
      } else {
        refreshMeter();
      }
    } catch (err) {
      toast(`Edit failed: ${err.message}`);
      save.disabled = false;
    }
  }
}

function button(label, handler) {
  const node = document.createElement('button');
  node.type = 'button';
  node.textContent = label;
  node.addEventListener('click', handler);
  return node;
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

async function continueReply(messageId) {
  if (state.streaming) return;
  // The reply already on screen is replaced by the extended version, which is
  // stored as a new version - the shorter original stays on the arrows.
  await runStream(`/api/messages/${messageId}/continue`, true, true);
}

async function runStream(url, replaceLast = false, keepVisible = false) {
  state.streaming = true;
  document.getElementById('send').disabled = true;

  const container = document.getElementById('messages');
  // When continuing, the existing text stays on screen and the new words are
  // appended to it, so the reply visibly grows rather than blanking first.
  const existing = keepVisible && container.lastElementChild
    ? container.lastElementChild.querySelector('.bubble')
    : null;
  const carried = existing ? existing.textContent : '';
  if (replaceLast && !keepVisible && container.lastElementChild) {
    container.lastElementChild.remove();
  }
  if (keepVisible && container.lastElementChild) {
    container.lastElementChild.remove();
  }

  const row = document.createElement('div');
  row.className = 'msg char';
  row.appendChild(avatarNode(state.character.avatar_path, state.character.name));
  const column = document.createElement('div');
  column.className = 'col';
  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  bubble.textContent = carried || '…';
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
        bubble.innerHTML = renderMessage(
          carried ? `${carried} ${buffer}` : buffer
        );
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
  // bubble in the transcript looking like the character said nothing.
  if (failed && !buffer.trim()) row.remove();

  state.streaming = false;
  document.getElementById('send').disabled = false;

  try {
    await reload();
  } catch (err) {
    // Leave the streamed text on screen if the reload fails.
  }
}
