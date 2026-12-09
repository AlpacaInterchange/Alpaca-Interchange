// The connection that keeps the application running, and the status dot it
// feeds.
//
// One EventSource, held open for the life of the page. Closing the tab drops
// it, which is how the server learns there is nobody left to serve. A refresh
// drops and remakes it inside the server's grace period, so it survives.
//
// This is deliberately not a heartbeat on a timer: browsers throttle timers in
// a background tab to about once a minute, so a timed ping would look exactly
// like a closed tab every time the window was minimised. Network connections
// are not throttled.

const LABEL = {
  green: 'Connected to the model server',
  amber: 'The model server is running, but no model is selected',
  red: 'Cannot reach a local LLM server',
};

let source = null;

function paint(status) {
  const dot = document.getElementById('ollama-dot');
  if (!dot) return;
  const state = status && status.state ? status.state : 'red';
  dot.dataset.state = state;
  dot.title = (status && status.detail) || LABEL[state] || LABEL.red;
}

export function startLive() {
  if (source) return;
  source = new EventSource('/api/live');

  source.addEventListener('message', (event) => {
    try {
      const payload = JSON.parse(event.data);
      if (payload.event === 'status') paint(payload);
    } catch (err) {
      // A malformed frame is not worth breaking the page over.
    }
  });

  // EventSource reconnects on its own. If the server has gone the retries are
  // harmless; if it is merely restarting, the page reattaches without a
  // reload. Either way the dot goes red until something answers.
  source.addEventListener('error', () => paint({ state: 'red',
    detail: 'Not connected to Alpaca Interchange.' }));
}

export function wireDot(openSettings) {
  const dot = document.getElementById('ollama-dot');
  if (dot) dot.addEventListener('click', openSettings);
}
