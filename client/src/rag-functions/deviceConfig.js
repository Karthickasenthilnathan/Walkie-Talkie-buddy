
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { randomUUID } from 'node:crypto';

const CONFIG_DIR = path.join(os.homedir(), '.walkietalkie');
const DEVICE_FILE = path.join(CONFIG_DIR, 'device.json');

async function readDevices() {
    try {
        const content = await fs.readFile(DEVICE_FILE, 'utf8');
        const data = JSON.parse(content);

        if (
            !data ||
            typeof data !== 'object' ||
            Array.isArray(data) ||
            !data.devices ||
            typeof data.devices !== 'object' ||
            Array.isArray(data.devices)
        ) {
            throw new Error('Invalid device configuration format.');
        }

        return data;
    } catch (error) {
        if (error.code === 'ENOENT') {
            return { devices: {} };
        }

        throw error;
    }
}

async function writeDevices(data) {
    await fs.mkdir(CONFIG_DIR, {
        recursive: true,
        mode: 0o700,
    });

    const tempFile = path.join(
        CONFIG_DIR,
        `device.${randomUUID()}.tmp`
    );

    try {
        await fs.writeFile(
            tempFile,
            JSON.stringify(data, null, 2),
            {
                encoding: 'utf8',
                mode: 0o600,
                flag: 'wx',
            }
        );

        await fs.rename(tempFile, DEVICE_FILE);
    } catch (error) {
        await fs.rm(tempFile, { force: true }).catch(() => {});
        throw error;
    }
}

export async function getDeviceCredentials(fullName) {
    if (typeof fullName !== 'string' || !fullName.trim()) {
        throw new Error('A valid repository name is required.');
    }

    const data = await readDevices();
    return data.devices[fullName];
}


export async function saveDeviceCredentials(fullName, credentials) {
    if (typeof fullName !== 'string' || !fullName.trim()) {
        throw new Error('A valid repository name is required.');
    }

    if (
        !credentials ||
        typeof credentials.deviceId !== 'string' ||
        !credentials.deviceId.trim() ||
        typeof credentials.deviceToken !== 'string' ||
        !credentials.deviceToken.trim() ||
        typeof credentials.repositoryId !== 'string' ||
        !credentials.repositoryId.trim()
    ) {
        throw new Error('Invalid device credentials.');
    }

    const data = await readDevices();

    data.devices[fullName] = {
        deviceId: credentials.deviceId,
        deviceToken: credentials.deviceToken,
        repositoryId: credentials.repositoryId,
    };

    await writeDevices(data);
}
