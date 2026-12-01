const { EventEmitter } = require('node:events');
const { prepareSse } = require('../utils/sse');
const { requireOwnedProject } = require('../utils/projectAccess');

const updates = new EventEmitter();

function publish(projectId, event) {
  updates.emit(projectId, event);
}

async function streamWorkflow(req, res) {
  const { id } = req.params;
  await requireOwnedProject(id, req.userId);
  const { sendEvent, signal } = prepareSse(res);
  updates.on(id, sendEvent);
  const heartbeat = setInterval(() => sendEvent({ type: 'heartbeat' }), 20000);
  signal.addEventListener('abort', () => {
    clearInterval(heartbeat);
    updates.off(id, sendEvent);
  }, { once: true });
  sendEvent({ type: 'connected' });
}

module.exports = { publish, streamWorkflow };
