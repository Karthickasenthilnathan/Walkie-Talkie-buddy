
import axios from 'axios';
import {
    ragServiceUrl,
    ragInternalServiceToken,
} from '../config/env.js';

const ragService = axios.create({
    baseURL: ragServiceUrl,
    timeout: 15000,
    headers: {
        Authorization: `Bearer ${ragInternalServiceToken}`,
        'Content-Type': 'application/json',
    },
});

export default ragService;
