import { vi, describe, beforeEach, afterEach, it, expect } from 'vitest'
import { api } from '../InternalApi'
import { apiFetch } from '../apiClient'

vi.mock('../apiClient', () => ({
  apiFetch: vi.fn((...args) => globalThis.fetch(...args))
}))

describe('InternalApi', () => {
  beforeEach(() => {
    globalThis.fetch = vi.fn()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  describe('widget token', () => {
    it('sends requests through apiFetch, which carries the widget token', async () => {
      globalThis.fetch.mockResolvedValue({ ok: true, json: () => Promise.resolve([]) })

      await api.getLatestSyncsByDemarche()

      expect(apiFetch).toHaveBeenCalledWith('/api/sync-log/latest-by-demarche')
    })
  })

  describe('error responses', () => {
    it('attaches the message sent by the server', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: false,
        status: 409,
        json: () => Promise.resolve({ success: false, message: 'Déjà en cours' })
      })

      await expect(api.startSyncAll()).rejects.toMatchObject({
        message: 'Erreur HTTP 409',
        serverMessage: 'Déjà en cours'
      })
    })

    it('has no server message when the body is not readable JSON', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: false,
        status: 502,
        json: () => Promise.reject(new SyntaxError('Unexpected token <'))
      })

      await expect(api.startSyncAll()).rejects.toMatchObject({
        message: 'Erreur HTTP 502',
        serverMessage: null
      })
    })
  })

  describe('getConfig', () => {
    it('calls GET /api/config with params and returns json', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ success: true, configs: [] })
      })

      const result = await api.getConfig('?grist_user_id=5&grist_doc_id=doc-123')

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/config?grist_user_id=5&grist_doc_id=doc-123')
      expect(result).toEqual({ success: true, configs: [] })
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 500 })

      await expect(api.getConfig('?')).rejects.toThrow('Erreur HTTP 500')
    })
  })

  describe('saveConfig', () => {
    it('calls POST /api/config with config body', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ success: true })
      })

      const config = { ds_api_token: 'token', demarche_number: '12345' }
      const result = await api.saveConfig(config)

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(config)
      })
      expect(result).toEqual({ success: true })
    })

    it('sends otp_config_id in query on edition, not in the body', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ success: true, otp_config_id: 7 })
      })

      await api.saveConfig({ otp_config_id: 7, ds_api_token: 'token', demarche_number: '12345' })

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/config?otp_config_id=7', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ds_api_token: 'token', demarche_number: '12345' })
      })
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 400 })

      await expect(api.saveConfig({})).rejects.toThrow('Erreur HTTP 400')
    })
  })

  describe('deleteConfig', () => {
    it('calls DELETE /api/config with otp_config_id in query', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ success: true })
      })

      const result = await api.deleteConfig(42)

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/config?otp_config_id=42', {
        method: 'DELETE'
      })
      expect(result).toEqual({ success: true })
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 404 })

      await expect(api.deleteConfig(1)).rejects.toThrow('Erreur HTTP 404')
    })
  })

  describe('startSync', () => {
    it('calls POST /api/start-sync with otp_config_id in query and returns json', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ success: true, task_id: 'abc' })
      })

      const result = await api.startSync(7)

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/start-sync?otp_config_id=7', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
      })
      expect(result).toEqual({ success: true, task_id: 'abc' })
    })

    it('sends force_full_sync when a forced sync is requested', async () => {
      globalThis.fetch.mockResolvedValue({ ok: true, json: () => Promise.resolve({}) })

      await api.startSync(7, { forceFullSync: true })

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/start-sync?otp_config_id=7', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force_full_sync: true })
      })
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 500 })

      await expect(api.startSync(1)).rejects.toThrow('Erreur HTTP 500')
    })
  })

  describe('startSyncAll', () => {
    it('calls POST /api/start-sync-all and returns json', async () => {
      const response = { success: true, syncs: [{ otp_config_id: 1, demarche_number: '111', task_id: 'task_1' }] }
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve(response)
      })

      const result = await api.startSyncAll()

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/start-sync-all', { method: 'POST' })
      expect(result).toEqual(response)
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 409 })

      await expect(api.startSyncAll()).rejects.toThrow('Erreur HTTP 409')
    })
  })

  describe('getLatestSyncsByDemarche', () => {
    it('calls GET /api/sync-log/latest-by-demarche and returns json', async () => {
      const response = { success: true, syncs: [] }
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve(response)
      })

      const result = await api.getLatestSyncsByDemarche()

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/sync-log/latest-by-demarche')
      expect(result).toEqual(response)
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 500 })

      await expect(api.getLatestSyncsByDemarche()).rejects.toThrow('Erreur HTTP 500')
    })
  })

  describe('getLatestSyncsByDocument', () => {
    it('calls GET /api/sync/latest/by-document and returns json', async () => {
      const response = { success: true, syncs: [] }
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve(response)
      })

      const result = await api.getLatestSyncsByDocument()

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/sync/latest/by-document')
      expect(result).toEqual(response)
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 500 })

      await expect(api.getLatestSyncsByDocument()).rejects.toThrow('Erreur HTTP 500')
    })
  })

  describe('testConnection', () => {
    it('calls POST /api/config/test with body', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ success: true, message: 'OK' })
      })

      const body = { type: 'grist', base_url: 'https://grist.example.com', api_key: 'key', doc_id: 'doc' }
      const result = await api.testConnection(body)

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/config/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      })
      expect(result).toEqual({ success: true, message: 'OK' })
    })

    it('sends otp_config_id in query, not in the body', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ success: true, message: 'OK' })
      })

      await api.testConnection({ type: 'demarches', demarche_number: '123', otp_config_id: 9 })

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/config/test?otp_config_id=9', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ type: 'demarches', demarche_number: '123' })
      })
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 502 })

      await expect(api.testConnection({})).rejects.toThrow('Erreur HTTP 502')
    })
  })

  describe('getSchedule', () => {
    it('calls GET /api/config/schedule with otp_config_id', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ success: true, enabled: true })
      })

      const result = await api.getSchedule(5)

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/config/schedule?otp_config_id=5')
      expect(result).toEqual({ success: true, enabled: true })
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 404 })

      await expect(api.getSchedule(1)).rejects.toThrow('Erreur HTTP 404')
    })
  })

  describe('enableSchedule', () => {
    it('calls POST /api/config/schedule with otp_config_id', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ success: true })
      })

      const result = await api.enableSchedule(10)

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/config/schedule?otp_config_id=10', {
        method: 'POST'
      })
      expect(result).toEqual({ success: true })
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 403 })

      await expect(api.enableSchedule(1)).rejects.toThrow('Erreur HTTP 403')
    })
  })

  describe('disableSchedule', () => {
    it('calls DELETE /api/config/schedule with otp_config_id', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve({ success: true })
      })

      const result = await api.disableSchedule(10)

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/config/schedule?otp_config_id=10', {
        method: 'DELETE'
      })
      expect(result).toEqual({ success: true })
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 404 })

      await expect(api.disableSchedule(1)).rejects.toThrow('Erreur HTTP 404')
    })
  })

  describe('getGroups', () => {
    it('calls GET /api/config/groups with otp_config_id and maps groups', async () => {
      globalThis.fetch.mockResolvedValue({
        ok: true,
        json: () => Promise.resolve([[1, 'Groupe A'], [3, 'Groupe C']])
      })

      const result = await api.getGroups(7)

      expect(globalThis.fetch).toHaveBeenCalledWith('/api/config/groups?otp_config_id=7')
      expect(result).toEqual([
        { number: 1, label: 'Groupe A' },
        { number: 3, label: 'Groupe C' }
      ])
    })

    it('throws on non-ok response', async () => {
      globalThis.fetch.mockResolvedValue({ ok: false, status: 500 })

      await expect(api.getGroups(1)).rejects.toThrow('Erreur HTTP 500')
    })
  })
})
