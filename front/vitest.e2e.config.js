import { defineConfig } from 'vitest/config'

// Suite e2e séparée (exclue de `npm run test` via vitest.config.js) : le spec
// démarre le serveur Flask bouchonné (tests/python/stub_server.py) et vérifie
// le contrat front <-> back en HTTP réel.
export default defineConfig({
  test: {
    environment: 'node',
    include: ['e2e/**/*.spec.js'],
    testTimeout: 30000,
    hookTimeout: 60000
  }
})
