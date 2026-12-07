

//debouncer 


import fs from 'node:fs/promises';
import path from 'node:path';
import ignore from 'ignore';

// Files and directories that must never be synchronized.
const BLOCKED_NAMES = new Set([
    '.git',
    'node_modules',
    'dist',
    '__pycache__',
    '.next',
    'coverage',
    '.env',
    '.env.local',
    '.env.production',
    'id_rsa',
    'id_ed25519',
    'credentials.json',
    'service-account.json',
]);

const BLOCKED_EXTENSIONS = new Set([
    '.pem',
    '.key',
    '.p12',
    '.pfx',
]);

function isPathInside(root, target) {
    const relative = path.relative(root, target);

    return (
        relative !== '' &&
        relative !== '..' &&
        !relative.startsWith(`..${path.sep}`) &&
        !path.isAbsolute(relative)
    );
}

function hasBlockedName(relativePath) {
    const segments = relativePath.split('/');

    return segments.some((segment) => {
        const name = segment.toLowerCase();

        if (BLOCKED_NAMES.has(name)) return true;

        if (name.startsWith('.env')) return true;

        if (name.endsWith('.pem') ||
            name.endsWith('.key') ||
            name.endsWith('.p12') ||
            name.endsWith('.pfx')) {
            return true;
        }

        return false;
    });
}

async function readGitignore(directory) {
    try {
        return await fs.readFile(
            path.join(directory, '.gitignore'),
            'utf8'
        );
    } catch (error) {
        if (error.code === 'ENOENT') return null;
        throw error;
    }
}

export function createFileFilter(repoPath) {
    const root = path.resolve(repoPath);

    return async function shouldIgnoreFile(filePath) {
        const absolutePath = path.resolve(filePath);

        // 1. Reject paths outside the repository.
        if (!isPathInside(root, absolutePath)) {
            return true;
        }

        const relativePath = path
            .relative(root, absolutePath)
            .split(path.sep)
            .join('/');

        // 2. Reject sensitive files and blocked directories.
        if (hasBlockedName(relativePath)) {
            return true;
        }

        // 3. Reject blocked file extensions.
        const extension = path.extname(relativePath).toLowerCase();

        if (BLOCKED_EXTENSIONS.has(extension)) {
            return true;
        }

        // 4. Apply .gitignore rules from root to nested directories.
        const directory = path.dirname(absolutePath);
        const directories = [root];

        let current = root;

        const relativeDirectory = path.relative(root, directory);

        if (relativeDirectory) {
            for (const segment of relativeDirectory.split(path.sep)) {
                current = path.join(current, segment);
                directories.push(current);
            }
        }

        for (const baseDirectory of directories) {
            const rules = await readGitignore(baseDirectory);

            if (!rules) continue;

            const ig = ignore();
            ig.add(rules);

            const relativeToBase = path
                .relative(baseDirectory, absolutePath)
                .split(path.sep)
                .join('/');

            if (ig.ignores(relativeToBase)) {
                return true;
            }
        }

        return false;
    };
}
