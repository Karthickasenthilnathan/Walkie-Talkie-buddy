#!/usr/bin/env node

import React, { useEffect, useMemo, useState,useRef } from 'react';
import { render, Box, Text, useInput, useApp, useWindowSize } from 'ink';

import { clearToken, getToken, startAuthFlow } from './services/auth.js';
import { connectSocket } from './services/socket.js';

import { detectRepository } from './rag-functions/repository.js';
import {
    getRepositoryConsent,
    setRepositoryConsent,
} from './rag-functions/ragConfig.js';
import axios from 'axios';
import os from 'node:os';
import {
    getDeviceCredentials,
    saveDeviceCredentials,
} from './rag-functions/deviceConfig.js';
import { startWatcher } from './rag-functions/watcher.js';
import { createChangeSyncManager } from './rag-functions/changeSync.js';

const INDENT = '    ';
const IS_DEVELOPMENT = process.env.NODE_ENV !== 'production';
const MAX_SPAM_MESSAGES = 1000;
const SERVER_URL = process.env.SERVER_URL || 'http://localhost:3000';
// Ink owns the terminal while this app is mounted. Console output would write
// into its screen buffer and cause redraw/cursor artifacts.
const debug = () => {};

const getMessageKey = (message, index) =>
    message.id ?? message.seq ?? `${message.created_at}-${message.username}-${index}`;

// The terminal renderer receives plain text from this formatter, so wrapping
// and the row estimate use the same visible characters (no Markdown/ANSI codes).
const visibleWidth = (value) => [...String(value)].reduce((width, char) => {
    const code = char.codePointAt(0);
    return width + (code >= 0x1100 && (
        code <= 0x115f || code === 0x2329 || code === 0x232a ||
        (code >= 0x2e80 && code <= 0xa4cf) ||
        (code >= 0xac00 && code <= 0xd7a3) ||
        (code >= 0xf900 && code <= 0xfaff) ||
        (code >= 0xfe10 && code <= 0xfe6f) ||
        (code >= 0xff00 && code <= 0xff60) ||
        (code >= 0x1f300 && code <= 0x1faff)
    ) ? 2 : 1);
}, 0);

const formatMessage = (value, width) => {
    const source = String(value ?? '')
        .replace(/\u001b\[[0-?]*[ -/]*[@-~]/g, '')
        .replace(/\r\n?/g, '\n');
    const output = [];
    let inCode = false;
    for (const sourceLine of source.split('\n')) {
        if (/^\s*```/.test(sourceLine)) { inCode = !inCode; continue; }
        let line = sourceLine;
        let prefix = '';
        if (!inCode) {
            const list = line.match(/^(\s*)(?:([-+*])\s+|(\d+[.)])\s+)(.*)$/);
            if (list) {
                const marker = list[2] ? '• ' : `${list[3]} `;
                prefix = `${list[1]}${marker}`;
                line = list[4];
            } else {
                line = line.replace(/^\s{0,3}#{1,6}\s+/, '');
                line = line.replace(/^\s*>\s?/, '│ ');
            }
            line = line.replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
                .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '$1 ($2)')
                .replace(/(`+)(.*?)\1/g, '$2')
                .replace(/(\*\*|__)(.*?)\1/g, '$2')
                .replace(/([*_~])(.*?)\1/g, '$2');
        } else {
            prefix = '  ';
        }
        const continuation = ' '.repeat(visibleWidth(prefix));
        const firstWidth = Math.max(1, width - visibleWidth(prefix));
        const restWidth = Math.max(1, width - visibleWidth(continuation));
        const words = line.trim().split(/\s+/).filter(Boolean).flatMap((word) => {
            if (visibleWidth(word) <= Math.max(firstWidth, restWidth)) return [word];
            const pieces = [];
            let piece = '';
            let pieceWidth = 0;
            for (const char of word) {
                const charWidth = visibleWidth(char);
                if (pieceWidth && pieceWidth + charWidth > Math.max(firstWidth, restWidth)) {
                    pieces.push(piece);
                    piece = '';
                    pieceWidth = 0;
                }
                piece += char;
                pieceWidth += charWidth;
            }
            if (piece) pieces.push(piece);
            return pieces;
        });
        let current = prefix;
        let capacity = firstWidth;
        let used = 0;
        for (const word of words) {
            const wordWidth = visibleWidth(word);
            if (used && used + 1 + wordWidth > capacity) {
                output.push(current);
                current = continuation;
                capacity = restWidth;
                used = 0;
            }
            if (used) { current += ' '; used += 1; }
            current += word;
            used += wordWidth;
        }
        output.push(current);
    }
    return output;
};

const tokenizeCodeLine = (line) => {
    const tokens = [];
    const regex = /(\/\/.*$)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(\b(?:const|let|var|function|return|if|else|for|while|switch|case|break|continue|true|false|null|undefined|new|class|import|from|export|async|await|try|catch|throw|extends)\b)|(\b\d+(?:\.\d+)?\b)|([{}()[\];,.\-+*/%=<>!?:])/g;
    let lastIndex = 0;
    let match;

    while ((match = regex.exec(line)) !== null) {
        if (match.index > lastIndex) {
            tokens.push({ text: line.slice(lastIndex, match.index), color: undefined });
        }

        if (match[1]) tokens.push({ text: match[1], color: 'gray' });
        else if (match[2]) tokens.push({ text: match[2], color: 'green' });
        else if (match[3]) tokens.push({ text: match[3], color: 'cyan' });
        else if (match[4]) tokens.push({ text: match[4], color: 'yellow' });
        else if (match[5]) tokens.push({ text: match[5], color: 'magenta' });

        lastIndex = regex.lastIndex;
    }

    if (lastIndex < line.length) {
        tokens.push({ text: line.slice(lastIndex), color: undefined });
    }

    return tokens.length > 0 ? tokens : [{ text: '', color: undefined }];
};

const getIndentForNextLine = (line) => {
    const base = line.match(/^\s*/)?.[0] ?? '';
    const trimmed = line.trimEnd();
    if (/[{[(]$/.test(trimmed)) {
        return base + INDENT;
    }
    return base;
};

const clamp = (value, min, max) => Math.max(min, Math.min(max, value));

const createEditorState = (initialValue = '') => {
    const lines = initialValue.length > 0 ? initialValue.split('\n') : [''];
    return { lines, row: 0, col: lines[0]?.length ?? 0 };
};

const getEditorText = (editor) => editor.lines.join('\n');

const setCursorToEnd = (lines) => ({
    lines,
    row: lines.length - 1,
    col: lines[lines.length - 1]?.length ?? 0,
});

const insertText = (editor, text) => {
    const lines = [...editor.lines];
    const current = lines[editor.row] ?? '';
    const before = current.slice(0, editor.col);
    const after = current.slice(editor.col);
    const inserted = text.split('\n');

    if (inserted.length === 1) {
        lines[editor.row] = before + text + after;
        return { lines, row: editor.row, col: editor.col + text.length };
    }

    lines[editor.row] = before + inserted[0];
    let targetRow = editor.row;

    for (let i = 1; i < inserted.length; i += 1) {
        targetRow += 1;
        lines.splice(targetRow, 0, inserted[i]);
    }

    lines[targetRow] = lines[targetRow] + after;
    return { lines, row: targetRow, col: inserted[inserted.length - 1].length };
};

const backspace = (editor) => {
    if (editor.col > 0) {
        const lines = [...editor.lines];
        const line = lines[editor.row];
        lines[editor.row] = line.slice(0, editor.col - 1) + line.slice(editor.col);
        return { lines, row: editor.row, col: editor.col - 1 };
    }

    if (editor.row > 0) {
        const lines = [...editor.lines];
        const prevLine = lines[editor.row - 1];
        const current = lines[editor.row];
        const col = prevLine.length;
        lines[editor.row - 1] = prevLine + current;
        lines.splice(editor.row, 1);
        return { lines, row: editor.row - 1, col };
    }

    return editor;
};

const deleteForward = (editor) => {
    const lines = [...editor.lines];
    const line = lines[editor.row];

    if (editor.col < line.length) {
        lines[editor.row] = line.slice(0, editor.col) + line.slice(editor.col + 1);
        return { lines, row: editor.row, col: editor.col };
    }

    if (editor.row < lines.length - 1) {
        lines[editor.row] = line + lines[editor.row + 1];
        lines.splice(editor.row + 1, 1);
        return { lines, row: editor.row, col: editor.col };
    }

    return editor;
};

const moveCursor = (editor, rowDelta, colDelta) => {
    const row = clamp(editor.row + rowDelta, 0, editor.lines.length - 1);
    const col = clamp(editor.col + colDelta, 0, editor.lines[row].length);
    return { ...editor, row, col };
};

const moveHome = (editor) => {
    const line = editor.lines[editor.row];
    const firstContent = line.search(/\S|$/);
    const target = editor.col === firstContent ? 0 : firstContent;
    return { ...editor, col: target };
};

const moveEnd = (editor) => ({
    ...editor,
    col: editor.lines[editor.row].length,
});

const detectBracketPair = (ch) => ({ '(': ')', '[': ']', '{': '}' }[ch]);

const findMatchingBracket = (text, startIndex) => {
    const open = text[startIndex];
    const close = detectBracketPair(open);
    if (!close) return null;

    const direction = 1;
    let depth = 0;
    for (let i = startIndex; i < text.length; i += 1) {
        const ch = text[i];
        if (ch === open) depth += 1;
        if (ch === close) depth -= 1;
        if (depth === 0) return i;
    }
    return null;
};

const App = () => {
    const { columns, rows } = useWindowSize();
    const [token, setToken] = useState(getToken());
    const [socket, setSocket] = useState(null);
    const [messages, setMessages] = useState([]);
    const [inputMode, setInputMode] = useState('text');
    const [editor, setEditor] = useState(createEditorState(''));
    const [currentChannel, setCurrentChannel] = useState(null);
    const [mode, setMode] = useState('text');
    const [status, setStatus] = useState('');
    const [codeLanguage, setCodeLanguage] = useState('text');
    const [channelLoadState, setChannelLoadState] = useState('loading');
    const [pendingRepository, setPendingRepository] = useState(null);
    const consentSaving = useRef(false);
    const watcherRef = useRef(null);
    const syncManagerRef = useRef(null);
    const activeRepositoryRef = useRef(null);
    const [messageScrollOffset, setMessageScrollOffset] = useState(0);
    const lastCursor = useRef(null);
    const { exit } = useApp();
    
const startLocalWatcher = async (repository, credentials) => {
    if (
    !credentials?.deviceToken ||
    !credentials?.repositoryId
) {
    throw new Error(
        'Device credentials are incomplete. Repository registration needs to be refreshed.'
    );
}
    debug('[DEBUG] Starting local watcher...', repository);

    const repoPath = repository.root;
    const fullName = repository.fullName;

    debug('[DEBUG] Root path:', repoPath);

    // Keep the rest of your implementation here.

    if (!repoPath || !fullName) {
        throw new Error('Repository path or identity is missing.');
    }
    //

    // Avoid starting duplicate watchers.
    debug('[DEBUG] Active repository:', activeRepositoryRef.current);
    debug('[DEBUG] Existing watcher:', !!watcherRef.current);
    debug('[DEBUG] Creating change sync manager...');
    if (
        activeRepositoryRef.current === fullName &&
        watcherRef.current
    ) {
        setStatus(`Watcher already running for ${fullName}.`);
        return;
    }

    // Stop a previous repository watcher, if any.
    await stopLocalWatcher();

  
   //
   debug('[DEBUG] Creating change sync manager...');

let manager;

try {
    
manager = await createChangeSyncManager(
    repoPath,
    async (event) => {
        debug('[RAG Sync] Sending local change:', event);

        try {
            const response = await axios.post(
                `${SERVER_URL}/api/rag/sync/local-change`,
                {
                    repositoryId: credentials.repositoryId,
                    deviceToken: credentials.deviceToken,
                    event,
                },
                {
                    headers: {
                        Authorization: `Bearer ${token}`,
                        'Content-Type': 'application/json',
                    },
                }
            );

            debug(
                '[RAG Sync] Server accepted event:',
                response.data
            );

            return response.data;

        } catch (error) {
            debug(
                '[RAG Sync] Delivery failed:',
                error.response?.data || error.message
            );

            throw error;
        }
    }
);
debug('[DEBUG] Change sync manager created');
manager.startWorker();

debug('[RAG Sync] Retry worker started.');

    

} catch (error) {
    debug('[DEBUG] Manager creation failed:', error);
    throw error;
}

    let watcher;

try {
    watcher = startWatcher(
        repoPath,
        (event) => {
            debug('[DEBUG] Filesystem event:', event);
            manager.schedule(event);
        }
    );

    debug('[DEBUG] Chokidar watcher created');

} catch (error) {
    debug('[DEBUG] Watcher creation failed:', error);
    await manager.close();
    throw error;
}

    syncManagerRef.current = manager;
    watcherRef.current = watcher;
    activeRepositoryRef.current = fullName;

    setStatus(`Local watcher started for ${fullName}.`);
};

const stopLocalWatcher = async () => {
    const watcher = watcherRef.current;
    const manager = syncManagerRef.current;

    // Clear references first to prevent duplicate shutdowns.
    watcherRef.current = null;
    syncManagerRef.current = null;
    activeRepositoryRef.current = null;

    if (watcher) {
        await watcher.close();
    }

    if (manager) {
        await manager.flush();
        await manager.close();
    }
};


    useEffect(() => {
        if (!token) {
            startAuthFlow().then(setToken);
            return;
        }

        const s = connectSocket(token);
        setSocket(s);
        const channelRetryTimers = [];
        const requestChannels = () => {
            if (s.connected) s.emit('channels:list');
        };

        s.on('connect_error', (err) => {
            if (err.message === 'Invalid Token') {
                clearToken();
                s.disconnect();
                setStatus('Session expired. Starting GitHub login...');
                setToken(null);
                return;
            }
            setChannelLoadState('error');
            setStatus(`Connection failed: ${err.message}`);
        });
       s.on('connect', () => {
    setChannelLoadState('loading');
    requestChannels();
    [250, 1000, 2500].forEach((delay) => {
        channelRetryTimers.push(setTimeout(requestChannels, delay));
    });
});

       s.on("channels:list", (channels) => {
    if (!Array.isArray(channels) || channels.length === 0) {
        setChannelLoadState('empty');
        setStatus('No channels are available. Press R to retry, or Ctrl+C to exit.');
        return;
    }

    const channel = channels[0];

    setChannelLoadState('ready');
    channelRetryTimers.forEach(clearTimeout);
    setCurrentChannel(channel);
    s.emit("channel:join", channel.id);
});
s.on('channels:error', (message) => {
    setChannelLoadState('error');
    setStatus(`Could not load channels: ${message}. Press R to retry, or Ctrl+C to exit.`);
});
s.on("channel:joined", (channelId) => {
    s.emit("resume", {
        channelId,
        lastCursor: lastCursor.current,
    });
});
const handleMessage = (msg) => {
    setMessages((prev) => {
        const identity = msg.id ?? msg.seq ?? `${msg.created_at}-${msg.username}-${msg.content}`;
        const next = new Map(
            prev.map((message) => [
                message.id ?? message.seq ?? `${message.created_at}-${message.username}-${message.content}`,
                message,
            ]),
        );
        next.set(identity, msg);
        return [...next.values()]
            .sort((left, right) => {
                const leftSeq = Number(left.seq);
                const rightSeq = Number(right.seq);
                if (Number.isFinite(leftSeq) && Number.isFinite(rightSeq)) return leftSeq - rightSeq;
                return new Date(left.created_at).getTime() - new Date(right.created_at).getTime();
            })
            .slice(-100);
    });

    if (
        msg.seq != null &&
        (lastCursor.current == null || Number(msg.seq) > Number(lastCursor.current))
    ) {
        lastCursor.current = msg.seq;
    }
};
s.on('message:new', handleMessage);
s.on('messages:replay', (messages) => {
    if (Array.isArray(messages)) messages.forEach(handleMessage);
});

        return () => {
    channelRetryTimers.forEach(clearTimeout);

    void stopLocalWatcher();

    s.disconnect();
};
    }, [token]);

    const handleCommand = async (value) => {
        const [cmd, ...args] = value.trim().split(/\s+/);
        switch (cmd.toLowerCase()) {
            case '/code':
                if (args.length === 0) {
                    setStatus('Usage: /code <language>');
                    break;
                }
                setCodeLanguage(args[0].toLowerCase());
                setMode('code');
                setInputMode('code');
                setEditor(createEditorState(''));
                setStatus(`Switched to Code Mode (${args[0]})`);
                break;
            case '/text':
                setMode('text');
                setCodeLanguage('text');
                setInputMode('text');
                setEditor(createEditorState(''));
                setStatus('Switched to Text Mode');
                break;

case '/ask': {
    const question = args.join(' ').trim();

    if (!question) {
        setStatus('Usage: /ask <your question>');
        break;
    }

    if (!token) {
        setStatus('Please log in before querying a repository.');
        break;
    }

    try {
        setStatus('Searching your repository...');

        // Identify the GitHub repository.
        const repository = await detectRepository();

        if (!repository?.fullName) {
            throw new Error(
                'Could not identify a GitHub repository. Run this command inside a Git repository.'
            );
        }

        // Send the query through the authenticated Node API.
        // No device credentials or local sync are required.
        const response = await axios.post(
            `${SERVER_URL}/api/rag/query`,
            {
                fullName: repository.fullName,
                question,
            },
            {
                headers: {
                    Authorization: `Bearer ${token}`,
                    'Content-Type': 'application/json',
                },
            }
        );

        const data = response.data;

        const sourceText = Array.isArray(data.sources) && data.sources.length > 0
            ? data.sources.map((source) =>
                `- ${source.path} (lines ${source.start_line}-${source.end_line}, ${source.scope})`
            ).join('\n')
            : 'No source files returned.';

        const content = `${data.answer}\n\nSources:\n${sourceText}`;

        // Display the RAG response locally in the existing chat UI.
        // Do NOT emit message:send through Socket.IO.
        setMessages((previous) => [
            ...previous,
            {
                id: `rag-${Date.now()}`,
                username: 'Walkie Talkie',
                created_at: new Date().toISOString(),
                type: 'text',
                content,
            },
        ].slice(-100));

        setStatus(`RAG response received for ${repository.fullName}.`);

    } catch (error) {
        debug(
            '[RAG Query] Failed:',
            error.response?.data || error.message
        );

        setStatus(
            error.response?.data?.error ||
            error.response?.data?.detail ||
            error.message ||
            'Repository query failed.'
        );
    }

    break;
}

            
case '/rag': {
    // Handle watcher shutdown first.
    if (args[0]?.toLowerCase() === 'off') {
        await stopLocalWatcher();
        setStatus('Local repository watching stopped.');
        break;
    }

    (async () => {
        try {
            const repository = await detectRepository();
            const fullName = repository.fullName;

            const consent = await getRepositoryConsent(fullName);

            if (consent === undefined) {
                setPendingRepository(fullName);
                setStatus('');
                return;
            }

           if (consent === true) {
    debug('[DEBUG] Consent granted');

    const credentials = await getDeviceCredentials(fullName);

    debug('[DEBUG] Device credentials:', !!credentials);

    if (!credentials) {
        setPendingRepository(fullName);
        setStatus('Device registration is required. Press Y to continue.');
        return;
    }

    debug('[DEBUG] Starting watcher now');

    await startLocalWatcher(repository, credentials);
    

    setStatus(`Local sync active for ${fullName}.`);
    return;
}
            if (consent === false) {
                setStatus(
                    `Local sync declined for ${fullName}. Committed-code RAG remains available.`
                );
            }
        } catch (error) {
            setStatus(`RAG Error: ${error.message}`);
        }
    })();

    break;
}

            default:
                setStatus(`Unknown command: ${cmd}`);
        }
        setTimeout(() => setStatus(''), 2000);
    };

    const sendMessage = async (value) => {
        const rawValue = value;
        const trimmed = rawValue.trim();
        if (!trimmed) return;
        if (!socket) {
            setStatus('Socket is not ready yet.');
            return;
        }
        if (!currentChannel) {
            setStatus('No channel selected.');
            return;
        }

        const spamMatch = trimmed.match(/^\/spam\s+(\d+)$/i);
        if (IS_DEVELOPMENT && spamMatch) {
            const count = clamp(Number(spamMatch[1]), 1, MAX_SPAM_MESSAGES);

            for (let index = 1; index <= count; index += 1) {
                socket.emit('message:send', {
                    channelId: currentChannel.id,
                    type: 'text',
                    content: `Spam ${index}`,
                });
            }

            setStatus(`Sent ${count} development test messages.`);
            setTimeout(() => setStatus(''), 2000);
            setEditor(createEditorState(''));
            return;
        }

        if (trimmed.startsWith('/')) {
    await handleCommand(trimmed);
    setEditor(createEditorState(''));
    return;
}

        const payload = {
            channelId: currentChannel.id,
            type: mode === 'code' ? 'code_snippet' : 'text',
            content: rawValue,
            language: mode === 'code' ? codeLanguage : undefined,
        };
        

        socket.emit('message:send', payload);
        setEditor(createEditorState(''));
    };

    const codePreview = useMemo(() => {
        if (mode !== 'code') return null;
        const currentLine = editor.lines[editor.row] ?? '';
        const bracketIndex = editor.col > 0 ? findMatchingBracket(currentLine, editor.col - 1) : null;
        return { currentLine, bracketIndex };
    }, [editor, mode]);

    useInput((input, key) => {
        if (key.ctrl && input === 'c') {
            exit();
            return;
        }
            // Handle repository consent before normal editor input
    
if (pendingRepository) {
    if (consentSaving.current) return;

    const choice = input.toLowerCase();

    if (choice !== 'y' && choice !== 'n') {
        return;
    }

    consentSaving.current = true;

    const consent = choice === 'y';
    const repository = pendingRepository;

    (async () => {
        try {
            // Save the user's consent decision.
            await setRepositoryConsent(repository, consent);

            if (consent) {
                // Reuse credentials if this repository is already registered.
                let credentials = await getDeviceCredentials(repository);

                
if (!credentials) {
    if (!token) {
        throw new Error('You must be logged in to register a device.');
    }

    // Register the device through the authenticated Node API.
    const response = await axios.post(
        `${SERVER_URL}/api/rag/devices/register`,
        {
            fullName: repository,
            deviceName: `${os.hostname()} (${os.platform()})`,
        },
        {
            headers: {
                Authorization: `Bearer ${token}`,
                'Content-Type': 'application/json',
            },
        }
    );

    credentials = {
    deviceId: response.data.device_id,
    deviceToken: response.data.device_token,
    repositoryId: response.data.repository_id,
};

    // Persist device credentials locally.
    await saveDeviceCredentials(repository, credentials);
}

// Start watcher for both new and previously registered devices.
const registeredRepository = await detectRepository();

if (registeredRepository.fullName !== repository) {
    throw new Error('Repository identity changed during registration.');
}

await startLocalWatcher(registeredRepository, credentials);

setStatus(`Local sync active for ${repository}.`);

            } else {
                setStatus(
                    `Local sync declined for ${repository}. Committed-code RAG remains available.`
                );
            }
        
            setPendingRepository(null);

        } catch (error) {
            setStatus(
                `RAG registration failed: ${
                    error.response?.data?.error ||
                    error.message
                }`
            );
        } finally {
            consentSaving.current = false;
        }
    })();

    return;
}


        if ((key.ctrl && key.upArrow) || (key.alt && key.upArrow) || key.pageUp) {
            setMessageScrollOffset((current) => current + Math.max(1, Math.floor(messageViewportHeight / 2)));
            return;
        }

        if ((key.ctrl && key.downArrow) || (key.alt && key.downArrow) || key.pageDown) {
            setMessageScrollOffset((current) => Math.max(
                0,
                current - Math.max(1, Math.floor(messageViewportHeight / 2)),
            ));
            return;
        }

        if ((channelLoadState === 'empty' || channelLoadState === 'error') && input.toLowerCase() === 'r') {
            if (!socket) {
                setStatus('Socket is not ready yet. Press R again in a moment.');
                return;
            }

            setChannelLoadState('loading');
            if (socket.connected) {
                setStatus('Retrying channel list...');
                socket.emit('channels:list');
            } else {
                setStatus('Reconnecting...');
                socket.connect();
            }
            return;
        }

        if (inputMode === 'text') {
            if (key.return) {
                sendMessage(getEditorText(editor));
                return;
            }
            if (key.backspace) {
                setEditor(backspace(editor));
                return;
            }
            if (key.leftArrow) {
                setEditor(moveCursor(editor, 0, -1));
                return;
            }
            if (key.rightArrow) {
                setEditor(moveCursor(editor, 0, 1));
                return;
            }
            if (key.upArrow) {
                setEditor(moveCursor(editor, -1, 0));
                return;
            }
            if (key.downArrow) {
                setEditor(moveCursor(editor, 1, 0));
                return;
            }
            if (input) {
                setEditor(insertText(editor, input));
            }
            return;
        }

        if (key.escape) {
            setEditor(createEditorState(''));
            setStatus('Code draft cleared');
            setTimeout(() => setStatus(''), 1200);
            return;
        }

        if (key.ctrl && input === 'd') {
            sendMessage(getEditorText(editor));
            return;
        }

        if (key.return) {
            const currentLine = editor.lines[editor.row] ?? '';
            const before = currentLine.slice(0, editor.col);
            const after = currentLine.slice(editor.col);
            const indentation = getIndentForNextLine(before);
            const nextEditor = insertText(editor, `\n${indentation}`);
            const updatedLines = [...nextEditor.lines];
            updatedLines[nextEditor.row] = updatedLines[nextEditor.row] + after;
            setEditor({
                lines: updatedLines,
                row: nextEditor.row,
                col: indentation.length,
            });
            return;
        }

        if (key.tab) {
            setEditor(insertText(editor, INDENT));
            return;
        }

        if (key.backspace) {
            setEditor(backspace(editor));
            return;
        }

        if (key.delete) {
            setEditor(deleteForward(editor));
            return;
        }

        if (key.leftArrow) {
            if (editor.col > 0) {
                setEditor({ ...editor, col: editor.col - 1 });
                return;
            }
            if (editor.row > 0) {
                const prevRow = editor.row - 1;
                setEditor({
                    ...editor,
                    row: prevRow,
                    col: editor.lines[prevRow].length,
                });
            }
            return;
        }

        if (key.rightArrow) {
            const line = editor.lines[editor.row];
            if (editor.col < line.length) {
                setEditor({ ...editor, col: editor.col + 1 });
                return;
            }
            if (editor.row < editor.lines.length - 1) {
                setEditor({ ...editor, row: editor.row + 1, col: 0 });
            }
            return;
        }

        if (key.upArrow) {
            const row = Math.max(0, editor.row - 1);
            const col = clamp(editor.col, 0, editor.lines[row].length);
            setEditor({ ...editor, row, col });
            return;
        }

        if (key.downArrow) {
            const row = Math.min(editor.lines.length - 1, editor.row + 1);
            const col = clamp(editor.col, 0, editor.lines[row].length);
            setEditor({ ...editor, row, col });
            return;
        }

        if (key.home) {
            setEditor(moveHome(editor));
            return;
        }

        if (key.end) {
            setEditor(moveEnd(editor));
            return;
        }

        if (input) {
            setEditor(insertText(editor, input));
        }
    });

    const renderEditorLine = (line, index) => {
        const isCurrent = index === editor.row;
        const cursorCol = isCurrent ? editor.col : -1;
        const tokens = tokenizeCodeLine(line);

        return (
            <Box key={`editor-line-${index}`}>
                <Text color={isCurrent ? 'cyan' : 'gray'}>
                    {String(index + 1).padStart(3, ' ')} |
                </Text>
                <Text> </Text>
                <Box>
                    {tokens.map((token, tokenIndex) => {
                        const beforeCursor = isCurrent && cursorCol >= 0 && cursorCol <= line.length && token.text.length > 0;
                        return (
                            <Text key={`${index}-${tokenIndex}`} color={token.color}>
                                {token.text}
                            </Text>
                        );
                    })}
                    {isCurrent && cursorCol === line.length ? <Text inverse> </Text> : null}
                </Box>
            </Box>
        );
    };

    const terminalRows = rows || 24;
    const terminalColumns = columns || 80;
    const editorBoxHeight = mode === 'code'
        ? Math.max(2, Math.min(12, terminalRows - 12))
        : 1;
    const promptHeight = editorBoxHeight + 5 + (!currentChannel && channelLoadState !== 'loading' ? 1 : 0);
    const extraRows = (status ? 1 : 0) + (editor.lines.some((line) => line.length > 0) ? 1 : 0) +
        (mode === 'code' && codePreview?.bracketIndex !== null ? 1 : 0) + (pendingRepository ? 8 : 0);
    const messageViewportHeight = Math.max(1, terminalRows - 4 - promptHeight - extraRows);
    const messageWidth = Math.max(1, terminalColumns - 6);
    const messageRows = messages.flatMap((message, index) => {
        const time = new Date(message.created_at).toLocaleTimeString();
        const contentWidth = Math.max(1, messageWidth - 2);
        const contentLines = message.type === 'code_snippet'
            ? [`[${message.language || 'text'}]`, ...String(message.content).split('\n').map((line) => `  ${line}`)]
            : formatMessage(message.content, contentWidth);
        return [
            { key: `${getMessageKey(message, index)}-header`, text: `${message.username}  ${time}`, header: true },
            ...contentLines.map((text, lineIndex) => ({
                key: `${getMessageKey(message, index)}-body-${lineIndex}`,
                text: `  ${text}`,
                code: message.type === 'code_snippet',
            })),
        ];
    });
    const maxMessageScrollOffset = Math.max(0, messageRows.length - messageViewportHeight);
    const safeScrollOffset = Math.min(messageScrollOffset, maxMessageScrollOffset);
    const messageEndIndex = messageRows.length - safeScrollOffset;
    const visibleMessageRows = messageRows.slice(
        Math.max(0, messageEndIndex - messageViewportHeight),
        messageEndIndex,
    );

    return (
        <Box flexDirection="column" height={terminalRows}>
            <Box borderStyle="single" paddingX={1}>
                <Text bold color="green">
                    ⬡ terminal-chat
                </Text>
                <Text>{' '}— #{currentChannel?.name ?? 'Loading...'}</Text>
            </Box>

            <Text>
                MODE: {mode.toUpperCase()}
                {mode === 'code' && ` (${codeLanguage})`}
            </Text>
            {status && <Text color="green">{status}</Text>}
            {pendingRepository && (
    <Box
        borderStyle="round"
        borderColor="yellow"
        paddingX={2}
        paddingY={1}
        flexDirection="column"
    >
        <Text bold color="yellow">
            Walkie Talkie — RAG Mode
        </Text>

        <Text>
            Repository: <Text color="cyan">{pendingRepository}</Text>
        </Text>

        <Text>
            RAG can include your uncommitted local changes.
            This watches this folder and syncs changes to your
            private overlay. Allow?
        </Text>

        <Text color="green">
            Y — Enable local sync
        </Text>

        <Text color="yellow">
            N — Committed code only
        </Text>
    </Box>
)}

            <Box flexDirection="column" height={messageViewportHeight} flexShrink={1} paddingX={1} overflowY="hidden">
                {visibleMessageRows.map((row) => (
                    <Text key={row.key} color={row.header ? 'cyan' : row.code ? 'yellow' : undefined} bold={row.header} dimColor={row.header} wrap="truncate">
                        {row.text}
                    </Text>
                ))}
            </Box>

            <Box borderStyle="single" paddingX={1} paddingY={1} flexDirection="column">
                {!currentChannel && channelLoadState !== 'loading' && (
                    <Text color="red">No channel selected — press R to retry or Ctrl+C to exit.</Text>
                )}
                <Text color="cyan">
                    {mode === 'code' ? `[${codeLanguage}] ` : '> '}
                    {mode === 'code' ? 'Ctrl+D send, Esc clear, Tab indent' : 'Enter send · Alt+Up/Alt+Down scroll'}
                </Text>
                <Box flexDirection="column" height={editorBoxHeight} overflowY="hidden">
                    {mode === 'code'
                        ? editor.lines.map((line, index) => renderEditorLine(line, index))
                        : (
                            <Box>
                                <Text>{editor.lines[0] ?? ''}</Text>
                                <Text inverse>{' '}</Text>
                            </Box>
                        )}
                </Box>
            </Box>

            {editor.lines.some((line) => line.length > 0) && (
                <Box paddingX={1}>
                    <Text dimColor>
                        Draft: {getEditorText(editor)}
                    </Text>
                </Box>
            )}

            {mode === 'code' && codePreview?.bracketIndex !== null && (
                <Box paddingX={1}>
                    <Text dimColor>
                        Bracket match on line {editor.row + 1}
                    </Text>
                </Box>
            )}
        </Box>
    );
};

render(<App />);
