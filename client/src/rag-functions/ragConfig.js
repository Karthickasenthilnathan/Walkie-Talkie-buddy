//consent for localSync
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { randomUUID } from 'node:crypto';

const CONFIG_DIR = path.join(os.homedir(), '.walkietalkie');
const CONFIG_FILE = path.join(CONFIG_DIR, 'config.json');

const DEFAULT_CONFIG = {
    repositories: {},
};

async function readConfig() {
    try {
        const content = await fs.readFile(CONFIG_FILE, 'utf8');
        const config = JSON.parse(content);

        // Basic structure validation
        if (
            !config ||
            typeof config !== 'object' ||
            Array.isArray(config)
        ) {
            throw new Error('Invalid Walkie Talkie config format.');
        }

        if (
            !config.repositories ||
            typeof config.repositories !== 'object' ||
            Array.isArray(config.repositories)
        ) {
            config.repositories = {};
        }

        return config;
    } catch (error) {
        if (error.code === 'ENOENT') {
            return structuredClone(DEFAULT_CONFIG);
        }

        throw error;
    }
}

async function writeConfig(config) {
    await fs.mkdir(CONFIG_DIR, {
        recursive: true,
        mode: 0o700,
    });

    const tempFile = path.join(
        CONFIG_DIR,
        `config.${randomUUID()}.tmp`
    );

    try {
        await fs.writeFile(
            tempFile,
            JSON.stringify(config, null, 2),
            {
                encoding: 'utf8',
                mode: 0o600,
                flag: 'wx',
            }
        );

        await fs.rename(tempFile, CONFIG_FILE);
    } catch (error) {
        await fs.rm(tempFile, { force: true }).catch(() => {});
        throw error;
    }
}

export async function getRepositoryConsent(fullName) {
    if (typeof fullName !== 'string' || !fullName.trim()) {
        throw new Error('A valid repository name is required.');
    }

    const config = await readConfig();

    return config.repositories[fullName]?.localSyncConsent;
}

export async function setRepositoryConsent(fullName, consent) {
    if (typeof fullName !== 'string' || !fullName.trim()) {
        throw new Error('A valid repository name is required.');
    }

    if (typeof consent !== 'boolean') {
        throw new Error('Consent must be true or false.');
    }

    const config = await readConfig();

    config.repositories[fullName] = {
        ...config.repositories[fullName],
        localSyncConsent: consent,
    };

    await writeConfig(config);
}
