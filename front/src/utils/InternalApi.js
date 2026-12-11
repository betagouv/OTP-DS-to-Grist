import { apiFetch } from './apiClient'

const ROUTES = {
  CONFIG: '/api/config',
  GROUPS: '/api/groups',
  SCHEDULE: '/api/schedule',
  CONFIG_SCHEDULE: '/api/config/schedule',
  START_SYNC: '/api/start-sync',
  START_SYNC_ALL: '/api/start-sync-all',
  SYNC_LOG_LATEST_BY_DEMARCHE: '/api/sync-log/latest-by-demarche',
  SYNC_LATEST_BY_DOCUMENT: '/api/sync/latest/by-document',
  TEST_CONNECTION: '/api/test-connection'
}

const JSON_HEADERS = { 'Content-Type': 'application/json' }

// L'identifiant de configuration ne se transmet qu'en query string
const withConfigId = (route, otpConfigId) =>
  otpConfigId === undefined || otpConfigId === null
    ? route
    : `${route}?otp_config_id=${otpConfigId}`

// Message d'erreur renvoyé par le serveur ({ message }), s'il y en a un lisible
const readServerMessage = async (response) => {
  try {
    const body = await response.json()

    return typeof body?.message === 'string' ? body.message : null
  } catch {
    return null
  }
}

const request = async (url, options) => {
  const response = options === undefined ? await apiFetch(url) : await apiFetch(url, options)
  if (!response.ok) {
    throw Object.assign(new Error(`Erreur HTTP ${response.status}`), {
      serverMessage: await readServerMessage(response)
    })
  }

  return response.json()
}

class InternalApi {
  getConfig(params) {
    return request(`${ROUTES.CONFIG}${params}`)
  }

  saveConfig(config) {
    // En édition, l'identifiant part en query, jamais dans le corps
    const { otp_config_id, ...body } = config

    return request(withConfigId(ROUTES.CONFIG, otp_config_id), {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(body)
    })
  }

  deleteConfig(otpConfigId) {
    return request(withConfigId(ROUTES.CONFIG, otpConfigId), {
      method: 'DELETE'
    })
  }

  // forceFullSync : synchro complète (tous les dossiers redemandés à DN) ;
  // n'est envoyé que s'il est demandé, l'API le considérant faux par défaut
  startSync(otpConfigId, { forceFullSync = false } = {}) {
    return request(withConfigId(ROUTES.START_SYNC, otpConfigId), {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify({
        ...(forceFullSync && { force_full_sync: true })
      })
    })
  }

  startSyncAll() {
    return request(ROUTES.START_SYNC_ALL, { method: 'POST' })
  }

  testConnection(body) {
    const { otp_config_id, ...rest } = body

    return request(withConfigId(ROUTES.TEST_CONNECTION, otp_config_id), {
      method: 'POST',
      headers: JSON_HEADERS,
      body: JSON.stringify(rest)
    })
  }

  getLatestSyncsByDemarche() {
    return request(ROUTES.SYNC_LOG_LATEST_BY_DEMARCHE)
  }

  getLatestSyncsByDocument() {
    return request(ROUTES.SYNC_LATEST_BY_DOCUMENT)
  }

  async getGroups(otpConfigId) {
    const groups = await request(`${ROUTES.GROUPS}?otp_config_id=${otpConfigId}`)

    return groups.map(([number, label]) => ({ number, label }))
  }

  getSchedule(otpConfigId) {
    return request(`${ROUTES.CONFIG_SCHEDULE}?otp_config_id=${otpConfigId}`)
  }

  enableSchedule(otpConfigId) {
    return request(withConfigId(ROUTES.SCHEDULE, otpConfigId), {
      method: 'POST'
    })
  }

  disableSchedule(otpConfigId) {
    return request(withConfigId(ROUTES.CONFIG_SCHEDULE, otpConfigId), {
      method: 'DELETE'
    })
  }
}

export const api = new InternalApi()
