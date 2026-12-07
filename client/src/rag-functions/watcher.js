const quietLog = () => {};

import chokidar from 'chokidar';
import path from 'node:path';

const IGNORED_PATTERNS = [
    /(^|[\/\\])\.git([\/\\]|$)/,
    /(^|[\/\\])node_modules([\/\\]|$)/,
    /(^|[\/\\])dist([\/\\]|$)/,
    /(^|[\/\\])__pycache__([\/\\]|$)/,
    /(^|[\/\\])\.env($|\.)/,
];

export function startWatcher(repoPath, onChange) {
    if (!repoPath) {
        throw new Error('Repository path is required.');
    }

    if (typeof onChange !== 'function') {
        throw new Error('onChange must be a function.');
    }

    const absoluteRepoPath = path.resolve(repoPath);

    const watcher = chokidar.watch(absoluteRepoPath, {
        ignored: IGNORED_PATTERNS,
        ignoreInitial: true,
        persistent: true,
    });

    watcher.on('add', (filePath) => {
        onChange({
            action: 'add',
            path: filePath,
        });
    });

    watcher.on('change', (filePath) => {
        onChange({
            action: 'change',
            path: filePath,
        });
    });

    watcher.on('unlink', (filePath) => {
        onChange({
            action: 'delete',
            path: filePath,
        });
    });

    watcher.on('error', (error) => {
        quietLog('[RAG Watcher] Error:', error.message);
    });

    watcher.on('ready', () => {
        quietLog('[RAG Watcher] Ready:', absoluteRepoPath);
    });

    return watcher;
}
