const quietLog = () => {};

import crypto from 'node:crypto';
import path from 'node:path';

import { createFileFilter } from './fileFilter.js';
import { validateFile } from './fileValidator.js';
import { createSyncQueue } from './syncQueue.js';
import { createRetryWorker } from './retryWorker.js';

const DEBOUNCE_MS = 500;

export async function createChangeSyncManager(repoPath, onChange) {
    if (!repoPath) {
        throw new Error('Repository path is required.');
    }

    if (typeof onChange !== 'function') {
        throw new Error('onChange must be a function.');
    }

    const root = path.resolve(repoPath);
    const shouldIgnoreFile = createFileFilter(root);

    // Persistent queue: recovers unsent events after a restart.
    const queue = await createSyncQueue(root);

    // Hashes represent the latest successfully queued content.
    const queuedHashes = new Map();

    const pending = new Map();
    const activeTasks = new Set();
    const fileTaskChains = new Map();

    let closed = false;
    let workerStarted = false;

    // The worker sends queued events through the supplied callback.
    const worker = createRetryWorker({
        queue,
        onChange,
        onError: (error) => {
            quietLog('[RAG Sync] Worker error:', error.message);
        },
    });
    function startWorker() {
    if (workerStarted) return;

    worker.start();
    workerStarted = true;
}

    async function processEvent(event) {
        const absolutePath = path.resolve(event.path);

        // Filter before reading any file content.
        if (await shouldIgnoreFile(absolutePath)) {
            return;
        }

        const relativePath = path.relative(root, absolutePath)
            .split(path.sep)
            .join('/');

        // Reject paths outside the repository.
        if (
            relativePath === '..' ||
            relativePath.startsWith('../') ||
            path.isAbsolute(relativePath)
        ) {
            return;
        }

        // Deletions do not need file validation.
        if (event.action === 'delete') {
            const previousHash =
                queuedHashes.get(relativePath) ?? null;

            await queue.enqueue({
                action: 'delete',
                path: relativePath,
                previousHash,
            });

            queuedHashes.delete(relativePath);

            quietLog(`[RAG Sync] Queued deletion: ${relativePath}`);
            return;
        }

        if (!['add', 'change'].includes(event.action)) {
            return;
        }

        const validation = await validateFile(absolutePath, {
            includeBuffer: true,
        });

        if (!validation.allowed) {
            quietLog(
                `[RAG Sync] Skipped ${relativePath}: ${validation.reason}`
            );
            return;
        }

        const hash = crypto
            .createHash('sha256')
            .update(validation.buffer)
            .digest('hex');

        const previousHash =
            queuedHashes.get(relativePath) ?? null;

        // Skip content already queued with the same hash.
        if (previousHash === hash) {
            return;
        }

        // Persist locally before attempting network delivery.
        await queue.enqueue({
            action: event.action,
            path: relativePath,
            hash,
            previousHash,
            size: validation.size,
            content: validation.buffer.toString('utf8'),
        });

        // Update only after enqueue has succeeded.
        queuedHashes.set(relativePath, hash);

        quietLog(`[RAG Sync] Queued ${event.action}: ${relativePath}`);
    }

    // Serialize processing for each file to preserve event order.
    function processEventInOrder(event) {
        const absolutePath = path.resolve(event.path);

        const previousTask =
            fileTaskChains.get(absolutePath) ?? Promise.resolve();

        const task = previousTask
            .catch(() => {})
            .then(() => processEvent({
                ...event,
                path: absolutePath,
            }));

        fileTaskChains.set(absolutePath, task);

        task.then(
            () => {
                if (fileTaskChains.get(absolutePath) === task) {
                    fileTaskChains.delete(absolutePath);
                }
            },
            () => {
                if (fileTaskChains.get(absolutePath) === task) {
                    fileTaskChains.delete(absolutePath);
                }
            }
        );

        const trackedTask = task.catch((error) => {
            quietLog(
                '[RAG Sync] Processing failed:',
                error.message
            );
        });

        activeTasks.add(trackedTask);

        trackedTask.then(() => {
            activeTasks.delete(trackedTask);
        });

        return trackedTask;
    }

    function schedule(event) {
        if (closed) return;

        const absolutePath = path.resolve(event.path);
        const existing = pending.get(absolutePath);

        if (existing) {
            clearTimeout(existing.timer);
        }

        const timer = setTimeout(() => {
            pending.delete(absolutePath);
            processEventInOrder({
                ...event,
                path: absolutePath,
            });
        }, DEBOUNCE_MS);

        pending.set(absolutePath, {
            timer,
            event: {
                ...event,
                path: absolutePath,
            },
        });
    }

    async function flush() {
        const events = [...pending.values()];
        pending.clear();

        for (const item of events) {
            clearTimeout(item.timer);
            processEventInOrder(item.event);
        }

        // Wait for all currently processing filesystem events.
        await Promise.all([...activeTasks]);

        // Try delivering due events immediately.
        if (workerStarted) {
    await worker.runOnce();
}
    }

    async function close() {
        if (closed) return;

        closed = true;

        for (const item of pending.values()) {
            clearTimeout(item.timer);
        }

        pending.clear();

        // Stop network processing, then close persistent storage.
        await worker.stop();
        await queue.close();
    }

    // Start the worker and recover previously queued events.
    

    quietLog('[RAG Sync] Change sync manager initialized.');

    return {
        schedule,
        flush,
        close,
        startWorker,
    };

}
