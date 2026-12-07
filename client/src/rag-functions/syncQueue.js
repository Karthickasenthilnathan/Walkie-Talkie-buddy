
import crypto from 'node:crypto';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

const BASE_DELAY_MS = 1000;
const MAX_DELAY_MS = 60_000;
const MAX_ATTEMPTS = 5;
const MAX_QUEUE_ITEMS = 1000;

export async function createSyncQueue(repoPath) {
    const root = path.resolve(repoPath);

    // Give each local repository its own queue.
    const repoKey = crypto
        .createHash('sha256')
        .update(root)
        .digest('hex');

    const queueDirectory = path.join(
        os.homedir(),
        '.walkietalkie',
        'sync-queues'
    );

    const queueFile = path.join(
        queueDirectory,
        `${repoKey}.json`
    );

    await fs.mkdir(queueDirectory, {
        recursive: true,
        mode: 0o700,
    });

    await fs.chmod(queueDirectory, 0o700);

    let entries = [];
    let closed = false;
    let writeChain = Promise.resolve();

    // Recover previously queued events.
    try {
        const raw = await fs.readFile(queueFile, 'utf8');
        const parsed = JSON.parse(raw);

        if (!Array.isArray(parsed)) {
            throw new Error('Invalid queue format');
        }

        entries = parsed.filter((entry) =>
            entry &&
            typeof entry.id === 'string' &&
            typeof entry.path === 'string' &&
            ['add', 'change', 'delete'].includes(entry.action) &&
            Number.isInteger(entry.attempts) &&
            entry.attempts >= 0 &&
            typeof entry.nextAttemptAt === 'number' &&
            ['pending', 'dead'].includes(entry.status)
        ).slice(0, MAX_QUEUE_ITEMS);

    } catch (error) {
        if (error.code !== 'ENOENT') {
            throw new Error(
                `Could not load sync queue: ${error.message}`
            );
        }
    }

    async function persist() {
        const temporaryFile = `${queueFile}.${crypto.randomUUID()}.tmp`;

        try {
            const handle = await fs.open(
                temporaryFile,
                'wx',
                0o600
            );

            try {
                await handle.writeFile(
                    JSON.stringify(entries, null, 2),
                    'utf8'
                );

                await handle.sync();
            } finally {
                await handle.close();
            }

            await fs.rename(temporaryFile, queueFile);
            await fs.chmod(queueFile, 0o600);

        } catch (error) {
            await fs.rm(temporaryFile, { force: true }).catch(() => {});
            throw error;
        }
    }

    // Serialize disk writes to prevent overlapping file updates.
    function save() {
    const operation = writeChain
        .catch(() => {})
        .then(persist);

    writeChain = operation;

    return operation;
}

    function ensureOpen() {
        if (closed) {
            throw new Error('Sync queue is closed.');
        }
    }

    async function enqueue(event) {
        ensureOpen();

        if (
            !event ||
            typeof event.path !== 'string' ||
            !['add', 'change', 'delete'].includes(event.action)
        ) {
            throw new Error('Invalid sync event.');
        }

        const existingIndex = entries.findIndex(
            (entry) => entry.path === event.path
        );

        const entry = {
            id: crypto.randomUUID(),
            ...event,
            attempts: 0,
            nextAttemptAt: Date.now(),
            status: 'pending',
            createdAt: new Date().toISOString(),
            lastError: null,
        };

        if (existingIndex !== -1) {
            // Keep only the latest pending event for this file.
            entries[existingIndex] = entry;
        } else {
            if (entries.length >= MAX_QUEUE_ITEMS) {
                throw new Error('Sync queue is full.');
            }

            entries.push(entry);
        }

        await save();

        return entry;
    }

    function getDue(now = Date.now()) {
        ensureOpen();

        return entries
            .filter((entry) =>
                entry.status === 'pending' &&
                entry.nextAttemptAt <= now
            )
            .map((entry) => ({ ...entry }));
    }

    async function markFailed(id, error) {
        ensureOpen();

        const entry = entries.find((item) => item.id === id);

        if (!entry) return null;

        entry.attempts += 1;
        entry.lastError = String(error?.message ?? error);

        if (entry.attempts >= MAX_ATTEMPTS) {
            entry.status = 'dead';
        } else {
            const delay = Math.min(
                BASE_DELAY_MS * (2 ** (entry.attempts - 1)),
                MAX_DELAY_MS
            );

            entry.nextAttemptAt = Date.now() + delay;
        }

        await save();

        return { ...entry };
    }

    async function remove(id) {
        ensureOpen();

        entries = entries.filter((entry) => entry.id !== id);

        await save();
    }

    function getAll() {
        ensureOpen();

        return entries.map((entry) => ({ ...entry }));
    }

    async function close() {
        if (closed) return;

        await writeChain;
        closed = true;
    }

    return {
        enqueue,
        getDue,
        markFailed,
        remove,
        getAll,
        close,
    };
}
