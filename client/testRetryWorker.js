
import { createSyncQueue } from './src/rag-functions/syncQueue.js';
import { createRetryWorker } from './src/rag-functions/retryWorker.js';

const queue = await createSyncQueue(process.cwd());
// Remove only previous test fixtures.
for (const entry of queue.getAll()) {
    if (
        entry.path === 'src/example.js' ||
        entry.path === 'src/retry-test.js'
    ) {
        await queue.remove(entry.id);
    }
}

let requestCount = 0;

const worker = createRetryWorker({
    queue,

    onChange: async (event) => {
        requestCount++;

        console.log('[TEST] Received event:', event.path);
        console.log('[TEST] Attempt:', requestCount);

        // Simulate a network failure on the first request.
        if (requestCount === 1) {
            throw new Error('Simulated network failure');
        }

        console.log('[TEST] Simulated server success!');
    },
});

try {
    await queue.enqueue({
        action: 'change',
        path: 'src/retry-test.js',
        hash: 'test-hash',
        content: 'console.log("Retry test");',
    });

    console.log('\n--- First worker run ---');

    await worker.runOnce();

    console.log('\nQueue after first attempt:');
    console.log(queue.getAll());

    // Wait for the one-second retry delay.
    await new Promise((resolve) => setTimeout(resolve, 1200));

    console.log('\n--- Second worker run ---');

    await worker.runOnce();

    console.log('\nQueue after successful retry:');
    console.log(queue.getAll());

    console.log('\nTotal requests:', requestCount);

} finally {
    await worker.stop();
    await queue.close();
}
