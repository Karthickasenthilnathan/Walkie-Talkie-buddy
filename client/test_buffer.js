
import fs from 'node:fs/promises';
import path from 'node:path';

import { validateFile } from './src/rag-functions/fileValidator.js';

const testPath = path.resolve('client/test-buffer.txt');

await fs.writeFile(
    testPath,
    'Hello Walkie Talkie',
    'utf8'
);

const result = await validateFile(testPath, {
    includeBuffer: true,
});

console.log('Allowed:', result.allowed);
console.log('Size:', result.size);
console.log('Is Buffer:', Buffer.isBuffer(result.buffer));
console.log('Content:', result.buffer?.toString('utf8'));

await fs.unlink(testPath);
