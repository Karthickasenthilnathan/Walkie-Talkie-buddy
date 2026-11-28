import {
    detectRepository,
    parseGitHubRemote,
} from './src/rag-functions/repository.js';

// Test 1: HTTPS
/*
console.log(
    parseGitHubRemote(
        'https://github.com/alice/demo-project.git'
    )
);
*/

/* Test 2: SSH
console.log(
    parseGitHubRemote(
        'git@github.com:alice/demo-project.git'
    )
);
*/


// Test 3: Detect actual repository
try {
    const repository = await detectRepository();

    console.log('\nDetected repository:');
    console.log(repository);
} catch (error) {
    console.error(error.message);
}