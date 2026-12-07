
// Checks if a file is allowed to sync

import fs from 'node:fs/promises';
import path from 'node:path';

const MAX_FILE_SIZE = 1 * 1024 * 1024; // 1 MB

// Common binary signatures.
const BINARY_SIGNATURES = [
    [0x50, 0x4B, 0x03, 0x04], // ZIP
    [0x89, 0x50, 0x4E, 0x47], // PNG
    [0xFF, 0xD8, 0xFF],       // JPEG
    [0x47, 0x49, 0x46, 0x38], // GIF
    [0x25, 0x50, 0x44, 0x46], // PDF
];

function hasBinarySignature(buffer) {
    return BINARY_SIGNATURES.some((signature) =>
        signature.every((byte, index) => buffer[index] === byte)
    );
}

function isBinaryBuffer(buffer) {
    // Detect common binary formats.
    if (hasBinarySignature(buffer)) {
        return true;
    }

    // Null bytes are a strong binary indicator.
    if (buffer.includes(0)) {
        return true;
    }

    // Reject invalid UTF-8 sequences.
    const decoded = new TextDecoder('utf-8', {
        fatal: true,
    });

    try {
        decoded.decode(buffer);
        return false;
    } catch {
        return true;
    }
}

export async function validateFile(
    filePath,
    { includeBuffer = false } = {}
) {
    try {
        // Inspect metadata before reading file content.
        const stats = await fs.lstat(filePath);

        if (!stats.isFile()) {
            return {
                allowed: false,
                reason: 'Not a regular file',
            };
        }

        if (stats.size > MAX_FILE_SIZE) {
            return {
                allowed: false,
                reason: 'File exceeds 1 MB limit',
            };
        }

        // Read only after size validation.
        const buffer = await fs.readFile(filePath);

        if (isBinaryBuffer(buffer)) {
            return {
                allowed: false,
                reason: 'Binary file detected',
            };
        }

        return {
            allowed: true,
            size: stats.size,
            extension: path.extname(filePath),
            buffer: includeBuffer ? buffer : undefined,
        };

    } catch (error) {
        return {
            allowed: false,
            reason: error.message,
        };
    }
}
