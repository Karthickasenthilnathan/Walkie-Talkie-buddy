const quietLog = () => {};

const DEFAULT_POLL_INTERVAL_MS = 10000;

export function createRetryWorker({
    queue,
    onChange,
    pollIntervalMs = DEFAULT_POLL_INTERVAL_MS,
    onError = (error) => {
        quietLog('[RAG Retry Worker]', error.message);
    },
}) {
    if (!queue) {
        throw new Error('A sync queue is required.');
    }

    if (typeof onChange !== 'function') {
        throw new Error('onChange must be a function.');
    }

    let running = false;
    let closed = false;
    let timer = null;
    let activeRun = null;

    async function processDueEvents() {
        const events = queue.getDue();

        for (const event of events) {
            if (closed) break;

            try {
                // Remove internal queue metadata from the API payload.
                const {
                    id,
                    attempts,
                    nextAttemptAt,
                    status,
                    createdAt,
                    lastError,
                    ...payload
                } = event;

                // Use the queue ID as an idempotency key.
                await onChange({
                    ...payload,
                    syncId: id,
                });

                // Remove only this exact event.
                // A newer event for the same path has a different ID.
                await queue.remove(id);

                quietLog(
                    `[RAG Retry Worker] Synced: ${event.path}`
                );

            } catch (error) {
                try {
                    const updated = await queue.markFailed(
                        event.id,
                        error
                    );

                    if (updated?.status === 'dead') {
                        quietLog(
                            `[RAG Retry Worker] Max retries reached: ${event.path}`
                        );
                    } else if (updated) {
                        quietLog(
                            `[RAG Retry Worker] Retry scheduled: ${event.path}`
                        );
                    }
                } catch (queueError) {
                    onError(queueError);
                }

                onError(error);
            }
        }
    }

    async function runOnce() {
        if (closed) return;

        // Prevent overlapping processing cycles.
        if (activeRun) {
            return activeRun;
        }

        activeRun = processDueEvents();

        try {
            await activeRun;
        } finally {
            activeRun = null;
        }
    }

    function start() {
        if (closed) {
            throw new Error('Retry worker is closed.');
        }

        if (running) return;

        running = true;

        // Process recovered events immediately.
        void runOnce();

        timer = setInterval(() => {
            void runOnce();
        }, pollIntervalMs);

        quietLog('[RAG Retry Worker] Started.');
    }

    async function stop() {
        if (closed) return;

        closed = true;
        running = false;

        if (timer) {
            clearInterval(timer);
            timer = null;
        }

        // Wait for an active synchronization attempt to finish.
        if (activeRun) {
            await activeRun;
        }

        quietLog('[RAG Retry Worker] Stopped.');
    }

    return {
        start,
        stop,
        runOnce,
    };
}
