
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';

const execFileAsync = promisify(execFile);

/**
 * Detect the Git repository from the current working directory.
 */
export async function detectRepository(cwd = process.cwd()) {   //cwd=current working directory
    let root;

    // Step 1: Find Git repository root
    try {
        const result = await execFileAsync(
            'git',
            ['rev-parse', '--show-toplevel'], //asksfor repos top level 
            { cwd }
        );  //runns tht git cmd in cwd 

        root = result.stdout.trim(); //trimmin white spaces

        if (!root) {
            throw new Error('Git returned an empty repository root.');  
        }
    } catch (error) {
        if (error.code === 'ENOENT') {  //ENONT error no .git file to extract remote
            throw new Error(
                'Git is not installed or is not available in PATH.'  
            );
        }

        throw new Error(
            'Current directory is not inside a Git repository.'
        );
    }

    // Step 2: Read origin remote
    let remote;

    try {
        const result = await execFileAsync(
            'git',
            ['remote', 'get-url', 'origin'],
            { cwd: root }
        );

        remote = result.stdout.trim();

        if (!remote) {
            throw new Error('Origin remote is empty.');
        }
    } catch (error) {
        throw new Error(
            'No Git remote named "origin" was found.'
        );
    }

    // Step 3: Normalize and validate remote
    const repository = parseGitHubRemote(remote);

    return {
        root,
        remote,   //extract owner and repo name anoll using tht parseGitHubRemote func
        ...repository,
    };
}

/**
 * Extract owner and repository from supported GitHub URLs.
 */
export function parseGitHubRemote(remote) {
    const normalized = normalizeRemote(remote);

    let pathname;

    // HTTPS and ssh:// URLs
    if (
        normalized.startsWith('https://') ||
        normalized.startsWith('ssh://')
    ) {
        let url;

        try {
            url = new URL(normalized);
        } catch {
            throw new Error('Invalid Git remote URL.');
        }

        if (url.hostname.toLowerCase() !== 'github.com') {
            throw new Error('Only GitHub repositories are supported.');
        }

        if (url.search || url.hash) {
            throw new Error('Unexpected query or fragment in Git remote.');
        }

        pathname = url.pathname;
    } else {
        // SCP-style SSH: git@github.com:owner/repo.git
        const match = normalized.match(
            /^git@github\.com:([^/]+)\/([^/]+)$/
        );

        if (!match) {
            throw new Error('Unsupported Git remote format.');
        }

        pathname = `/${match[1]}/${match[2]}`;
    }

    const parts = pathname
        .replace(/^\//, '')
        .replace(/\/$/, '')
        .split('/');

    if (parts.length !== 2) {
        throw new Error('Invalid GitHub repository path.');
    }

    const [owner, rawRepo] = parts;
    const repo = rawRepo.replace(/\.git$/i, '');

    if (
        !owner ||
        !repo ||
        owner === '.' ||
        owner === '..' ||
        repo === '.' ||
        repo === '..' ||
        /\s/.test(owner) ||
        /\s/.test(repo)
    ) {
        throw new Error('Invalid GitHub owner or repository name.');
    }

    return {
        owner,
        repo,
        fullName: `${owner}/${repo}`,
    };
}

/**
 * Normalize supported remote formats.
 */
export function normalizeRemote(remote) {
    if (typeof remote !== 'string' || !remote.trim()) {
        throw new Error('Git remote must be a non-empty string.');
    }

    return remote.trim().replace(/\/+$/, '');
}
