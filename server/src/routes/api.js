import { Router } from 'express';
import db from '../config/db.js';
import jwt from 'jsonwebtoken';
import { publisher } from '../config/redis.js';
import { jwtSecret } from '../config/env.js';
import { getPgQueryCount } from '../config/db.js';
import { getRedisHitCount, getRedisMissCount } from '../config/redis.js';
import ragService from '../services/ragService.js';

const router = Router();

router.get('/metrics', (_req, res) => {
    res.json({
        pgQueryCount: getPgQueryCount(),
        redisHitCount: getRedisHitCount(),
        redisMissCount: getRedisMissCount(),
    });
});

//actual authentication

const auth = (req, res, next) => {
    const token = req.headers.authorization?.split(' ')[1];

    if (!token) {
        return res.status(403).json({ 'error': 'unauthorized' });
    }

    try {
        req.user = jwt.verify(token, jwtSecret);
        next();
    }
    catch {
        return res.status(401).json({ 'error': 'Invalid token' });
    }
};

router.get("/channels", async (req, res) => {
    const result = await db.query(
        "SELECT id, name FROM channels ORDER BY name"
    );

    res.json(result.rows);
});

router.post('/post', auth, async (req, res) => {
    const { name, description } = req.body;

    const result = await db.query(
        'Insert into channels (name, description, created_by) values ($1,$2,$3) returning *',
        [name, description, req.user.userId]
    );

    res.json(result.rows[0]);
});

//loading previous messages in a chat - cursor(prevents jumping around of msgs when scrolling) based pagination
router.get('/channels/:id/messages', auth, async (req, res) => {
    const { limit = 50, before } = req.query;

    const params = [req.params.id, parseInt(limit)];

    let query = `
        select m.*, u.username, u.avatar_url
        from messages m
        JOIN users u on m.sender_id =u.id
        where m.channel_id=$1
    `;

    if (before) {
        query += ` AND m.created_at < (SELECT created_at FROM messages WHERE id = $3)`;
        params.push(before);
    }

    //to pass new msgs first and then old msg at the bottom
    query += ` order by m.created_at desc limit $2`;

    const result = await db.query(query, params);

    res.json(result.rows.reverse());
});

router.get('/users', auth, async (req, res) => {
    const result = await db.query(
        'SELECT id, username, avatar_url FROM users ORDER BY username'
    );

    const users = result.rows.map(u => ({
        id: u.id,
        username: u.username,
        avatar_url: u.avatar_url
    }));

    res.json(users);
});
console.log('[RAG] About to call FastAPI:', ragService.defaults.baseURL);
router.post('/rag/devices/register', auth, async (req, res) => {
    try {
        const { fullName, deviceName } = req.body;

        // Validate client-provided repository and device details.
        if (
            typeof fullName !== 'string' ||
            fullName.trim().length < 3 ||
            fullName.trim().length > 255
        ) {
            return res.status(400).json({
                error: 'Invalid repository name',
            });
        }

        if (
            typeof deviceName !== 'string' ||
            deviceName.trim().length < 1 ||
            deviceName.trim().length > 255
        ) {
            return res.status(400).json({
                error: 'Invalid device name',
            });
        }

        // Never accept user_id from the Ink client.
        // Derive it from the verified JWT.
        const response = await ragService.post(
            '/internal/devices/register',
            {
                user_id: req.user.userId,
                full_name: fullName.trim(),
                device_name: deviceName.trim(),
            }
        );

        return res.status(201).json(response.data);

    } catch (error) {
        console.error(
            'Device registration failed:',
            error.response?.data || error.message
        );

        if (error.response) {
            return res.status(error.response.status).json({
                error: error.response.data?.detail ||
                    'Device registration failed',
            });
        }

        return res.status(502).json({
            error: 'RAG service is unavailable',
        });
    }
});


router.post('/rag/query', auth, async (req, res) => {
    try {
        const { repositoryId, fullName, question } = req.body ?? {};

        // Exactly one repository identifier must be provided.
        if ((repositoryId == null) === (fullName == null)) {
            return res.status(400).json({
                error: 'Provide either repositoryId or fullName.',
            });
        }

        // Validate repository UUID.
        if (
            repositoryId != null &&
            (
                typeof repositoryId !== 'string' ||
                !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(repositoryId)
            )
        ) {
            return res.status(400).json({
                error: 'Invalid repository ID.',
            });
        }

        // Validate GitHub owner/repository.
        if (
            fullName != null &&
            (
                typeof fullName !== 'string' ||
                fullName.trim().length < 3 ||
                fullName.trim().length > 255 ||
                !/^[^/\s]+\/[^/\s]+$/.test(fullName.trim())
            )
        ) {
            return res.status(400).json({
                error: 'Invalid repository name. Expected owner/repository.',
            });
        }

        // Validate question.
        if (
            typeof question !== 'string' ||
            !question.trim() ||
            question.trim().length > 4000
        ) {
            return res.status(400).json({
                error: 'Question must contain between 1 and 4000 characters.',
            });
        }

        // Always derive user_id from the verified JWT.
        const payload = {
            user_id: req.user.userId,
            question: question.trim(),
        };

        if (repositoryId != null) {
            payload.repository_id = repositoryId;
        } else {
            payload.full_name = fullName.trim();
        }

        const response = await ragService.post(
            '/internal/query',
            payload
        );

        return res.status(200).json(response.data);

    } catch (error) {
        console.error(
            '[RAG Query] Request failed:',
            error.response?.data || error.message
        );

        if (error.response) {
            const status = error.response.status;

            if ([400, 404, 409, 502].includes(status)) {
                return res.status(status).json({
                    error:
                        error.response.data?.detail ||
                        'Could not process repository query.',
                });
            }
        }

        return res.status(502).json({
            error: 'RAG service is unavailable.',
        });
    }
});


router.get('/dm/:userId/messages', auth, async (req, res) => {
    const { userId } = req.user; //js object destructuring again. grabbbing userid of the requester, who is looki at screen rn

    const other = req.params.userId; //person with whome they r chatting. obtained from the url

    const result = await db.query(
        `
        SELECT m.*, u.username
        FROM messages m
        JOIN users u ON m.sender_id = u.id
        WHERE (m.sender_id = $1 AND m.dm_to = $2)
           OR (m.sender_id = $2 AND m.dm_to = $1)
        ORDER BY m.created_at DESC
        LIMIT 50
        `,
        [userId, other]
    );

    res.json(result.rows.reverse());
});

export default router;

router.post('/rag/sync/local-change', auth, async (req, res) => {
    try {
        const { repositoryId, deviceToken, event } = req.body;

        // Validate request fields.
        if (
            typeof repositoryId !== 'string' ||
            typeof deviceToken !== 'string' ||
            !deviceToken.trim() ||
            !event ||
            typeof event !== 'object' ||
            Array.isArray(event)
        ) {
            return res.status(400).json({
                error: 'Invalid local sync payload.',
            });
        }

        // Every event must have a syncId for idempotency.
        if (
            typeof event.syncId !== 'string' ||
            !event.syncId.trim()
        ) {
            return res.status(400).json({
                error: 'Event syncId is required.',
            });
        }

        // Forward authenticated user and device details to FastAPI.
        const response = await ragService.post(
            '/internal/sync/local-change',
            {
                user_id: req.user.userId,
                repository_id: repositoryId,
                device_token: deviceToken,
                event,
            }
        );

        return res.status(202).json(response.data);
        

    } catch (error) {
        console.error(
            '[RAG Sync] Local change forwarding failed:',
            error.response?.data || error.message
        );

        if (error.response) {
            return res.status(error.response.status).json({
                error:
                    error.response.data?.detail ||
                    'Local sync failed.',
            });
        }

        return res.status(502).json({
            error: 'RAG service is unavailable.',
        });
    }
});

