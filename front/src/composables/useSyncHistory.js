import { api } from '../utils/InternalApi'

export const useSyncHistory = () => {
  // Dernière synchro de chaque démarche, lue en base, en lignes du tableau.
  // Avec au moins une config sauvegardée : les démarches de l'utilisateur ;
  // sans aucune : l'historique de tout le document.
  const fetchHistory = async (configs = []) => {
    const hasSavedConfig = configs.some(config => config?.otp_config_id)
    const data = hasSavedConfig
      ? await api.getLatestSyncsByDemarche()
      : await api.getLatestSyncsByDocument()

    return data.syncs.map(toRow)
  }

  return { fetchHistory }
}

// Même forme qu'une ligne de synchro suivie en direct (useSyncTask), sans logs
const toRow = (sync) => {
  const isSuccess = sync.status === 'success'
  const isUpToDate = isSuccess && !sync.success_count && !sync.error_count

  return {
    // La route by-document ne renvoie pas d'otp_config_id : la démarche tient lieu de clé
    key: `history_${sync.otp_config_id ?? sync.demarche_number}`,
    demarcheNumber: sync.demarche_number,
    status: isSuccess ? 'completed' : 'error',
    message: sync.message ?? '',
    result: { success_count: sync.success_count, error_count: sync.error_count },
    // Non enregistré en base : déduit comme le faisaient les bandeaux
    syncReason: isUpToDate ? 'already_up_to_date' : null,
    endTime: sync.timestamp ? new Date(sync.timestamp) : null,
    auto: sync.auto
  }
}
