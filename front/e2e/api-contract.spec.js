import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'

// Hors widget Grist, aucun jeton n'est disponible : apiFetch fait alors un fetch simple
vi.mock('../src/utils/gristContext', () => ({
  clearWidgetToken: () => {},
  getApiBaseUrlFromDocBaseUrl: () => null,
  getWidgetToken: async () => null
}))

import { api } from '../src/utils/InternalApi'

const PORT = Number(process.env.STUB_PORT ?? 5055)
const BASE = `http://127.0.0.1:${PORT}`
const ROOT = fileURLToPath(new URL('../../', import.meta.url))
// .venv en local ; en CI (poetry), le venv n'est pas .venv → `python` du PATH
const PYTHON = process.env.STUB_PYTHON
  ?? (existsSync(`${ROOT}.venv/bin/python`) ? `${ROOT}.venv/bin/python` : 'python')

let stubProcess = null
// Chaque requête partie pendant le test : { url, method, status }
const requests = []

beforeAll(async () => {
  // Démarre le serveur Flask bouchonné (vues mockées, routage réel)
  stubProcess = spawn(PYTHON, [`${ROOT}tests/python/stub_server.py`], {
    cwd: ROOT,
    env: { ...process.env, STUB_PORT: String(PORT) },
    stdio: 'ignore'
  })

  for (let attempt = 0;attempt < 60;attempt++) {
    try {
      if ((await fetch(`${BASE}/api/config`)).status === 200) break
    } catch {
      // serveur pas encore prêt
    }
    await new Promise(resolve => setTimeout(resolve, 500))
  }

  // InternalApi appelle fetch avec des URL relatives : on préfixe l'origine du bouchon
  const realFetch = globalThis.fetch
  globalThis.fetch = async (url, init) => {
    const response = await realFetch(new URL(url, BASE).toString(), init)
    requests.push({ url: String(url), method: init?.method ?? 'GET', status: response.status })

    return response
  }
})

afterAll(() => {
  stubProcess?.kill()
})

describe('contrat API e2e (serveur bouchonné, routage réel)', () => {
  it('chaque méthode de InternalApi obtient une 200', async () => {
    const calls = [
      ['getConfig', () => api.getConfig('')],
      ['saveConfig', () => api.saveConfig({ ds_api_token: 'x', demarche_number: '1' })],
      ['deleteConfig', () => api.deleteConfig(1)],
      ['getSchedule', () => api.getSchedule(1)],
      ['enableSchedule', () => api.enableSchedule(1)],
      ['disableSchedule', () => api.disableSchedule(1)],
      ['testConnection', () => api.testConnection({ type: 'demarches', demarche_number: '1', api_token: 'x' })],
      ['getGroups', () => api.getGroups(1)],
      ['startSync', () => api.startSync(1)],
      ['startSyncAll', () => api.startSyncAll()],
      ['getLatestSyncsByDemarche', () => api.getLatestSyncsByDemarche()],
      ['getLatestSyncsByDocument', () => api.getLatestSyncsByDocument()]
    ]

    // On n'assert que le statut HTTP : le corps bouchonné est générique
    // (ex. getGroups fait .map dessus et lève après le 200)
    for (const [name, call] of calls) {
      requests.length = 0
      await call().catch(() => {})

      const requete = requests.at(-1)
      expect(requete?.status, `${name} → ${requete?.method} ${requete?.url}`).toBe(200)
    }
  })
})
