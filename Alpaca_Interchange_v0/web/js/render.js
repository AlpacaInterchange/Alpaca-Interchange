// Message rendering. The fourth and last layer of house-style enforcement:
// narration wrapped in asterisks becomes italic and dimmed, dialogue stays
// plain, so the convention is visible every time a reply is read.

function escapeHtml(text) {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

export function renderMessage(text) {
  let html = escapeHtml(text || '');
  // Bold first, so its asterisks are consumed before the italic pass runs.
  html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*([^*\n]+)\*/g, '<em>$1</em>');
  return html;
}

export function initials(name) {
  return (name || '?').trim().charAt(0).toUpperCase();
}

export function avatarUrl(path) {
  return path ? `/api/avatars/${encodeURIComponent(path)}` : '';
}

function fallbackNode(name) {
  const node = document.createElement('div');
  node.className = 'fallback';
  node.textContent = initials(name);
  return node;
}

export function avatarNode(src, name) {
  if (!src) return fallbackNode(name);

  const img = document.createElement('img');
  img.className = 'avatar';
  img.src = avatarUrl(src);
  img.alt = name || '';

  // A missing or unreadable thumbnail must not leave a blank circle sitting
  // there looking like a bug. Swap in the initials instead.
  img.addEventListener('error', () => {
    img.replaceWith(fallbackNode(name));
  });

  // Click to enlarge. The avatar grows inside the flex row rather than
  // overlaying it, so it never covers the text beside it.
  img.addEventListener('click', () => img.classList.toggle('zoom'));
  return img;
}

export function formatDate(seconds) {
  if (!seconds) return 'unknown date';
  return new Date(seconds * 1000).toLocaleString(undefined, {
    year: 'numeric', month: 'short', day: 'numeric',
    hour: '2-digit', minute: '2-digit',
  });
}

export function formatSize(bytes) {
  if (!bytes) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
