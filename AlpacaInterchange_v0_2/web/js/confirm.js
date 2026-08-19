// A single reusable "are you sure" dialog.

export function confirmAction(message) {
  return new Promise((resolve) => {
    const modal = document.getElementById('confirm');
    const yes = document.getElementById('confirm-yes');
    const no = document.getElementById('confirm-no');
    document.getElementById('confirm-text').textContent = message;
    modal.classList.remove('hidden');

    function close(answer) {
      modal.classList.add('hidden');
      yes.removeEventListener('click', onYes);
      no.removeEventListener('click', onNo);
      modal.removeEventListener('click', onBackdrop);
      resolve(answer);
    }
    function onYes() { close(true); }
    function onNo() { close(false); }
    function onBackdrop(event) { if (event.target === modal) close(false); }

    yes.addEventListener('click', onYes);
    no.addEventListener('click', onNo);
    modal.addEventListener('click', onBackdrop);
  });
}
