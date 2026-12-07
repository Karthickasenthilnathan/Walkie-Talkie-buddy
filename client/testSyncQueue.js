
import { createSyncQueue } from './src/rag-functions/syncQueue.js';

const repoPath = process.cwd();

const queue = await createSyncQueue(repoPath);

try {
    const event = {
        action: 'change',
        path: 'src/example.js',
        hash: 'abc123',
        content: 'console.log("Hello Walkie Talkie");',
    };

    // 1. Enqueue an event.
    const entry = await queue.enqueue(event);
    console.log('Enqueued:', entry);

    // 2. Check pending events.
    console.log('Due events:', queue.getDue());

    // 3. Simulate a failed request.
    const failed = await queue.markFailed(
        entry.id,
        new Error('Simulated network failure')
    );

    console.log('After failure:', failed);

    // 4. Check whether it is immediately due again.
    console.log('Due immediately:', queue.getDue());

    // 5. Inspect the queue.
    console.log('All entries:', queue.getAll());

} finally {
    await queue.close();
}
