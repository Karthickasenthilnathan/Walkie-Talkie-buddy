import {
    getRepositoryConsent,
    saveRepositoryConsent
} from './src/rag-functions/ragConfig.js';

console.log(
    await getRepositoryConsent('alice/demo-project')
);

await saveRepositoryConsent('alice/demo-project', true);

console.log(
    await getRepositoryConsent('alice/demo-project')
);

await saveRepositoryConsent('alice/another-project', false);

console.log(
    await getRepositoryConsent('alice/another-project')
);