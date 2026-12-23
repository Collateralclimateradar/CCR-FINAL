// CCR — Drives an active portfolio screening run.
//
// The server works in short batches, and this module asks for the next one.
// It lives outside the page, so screening continues while the user looks at
// other pages. If the tab closes, the run stays saved and can be resumed.

import { screeningApi } from '../api/endpoints.js';

const PROVIDER_WAIT_MS = 30_000;
const MAX_PROVIDER_PAUSES = 5;

const idle = { runId: null, state: 'idle', run: null, error: null };
let current = { ...idle };
let controller = null;
const listeners = new Set();

const update = (patch) => {
  current = { ...current, ...patch };
  listeners.forEach((listener) => listener(current));
};

export const runnerState = () => current;

export function onRunner(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function stopRunner() {
  controller?.abort();
  controller = null;
  update({ ...idle });
}

const wait = (ms, signal) => new Promise((resolve) => {
  const timer = setTimeout(resolve, ms);
  signal.addEventListener('abort', () => { clearTimeout(timer); resolve(); }, { once: true });
});

/** state: 'running' | 'waiting' (source unavailable) | 'stopped' | 'finished' */
export async function continueRun(orgId, runId) {
  if (current.runId === runId && ['running', 'waiting'].includes(current.state)) return;

  controller?.abort();
  controller = new AbortController();
  const { signal } = controller;
  update({ runId, state: 'running', run: null, error: null });

  let pauses = 0;
  while (!signal.aborted) {
    let run;
    try {
      run = await screeningApi.process(orgId, runId, signal);
    } catch (error) {
      if (!signal.aborted) update({ state: 'stopped', error });
      return;
    }
    if (signal.aborted) return;

    if (run.status !== 'active') {
      update({ run, state: 'finished' });
      return;
    }

    if (run.provider_unavailable) {
      pauses += 1;
      if (pauses >= MAX_PROVIDER_PAUSES) {
        update({ run, state: 'stopped' });
        return;
      }
      update({ run, state: 'waiting' });
      await wait(PROVIDER_WAIT_MS, signal);
      if (!signal.aborted) update({ state: 'running' });
    } else {
      pauses = 0;
      update({ run, state: 'running' });
      // Another worker may hold the remaining items, so do not spin.
      if (run.counts.pending === 0) await wait(3000, signal);
    }
  }
}
