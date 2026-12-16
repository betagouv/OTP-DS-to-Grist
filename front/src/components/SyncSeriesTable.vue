<script setup>
import { DsfrBadge, DsfrButton } from '@gouvminint/vue-dsfr'

import { computed, ref, watch } from 'vue'

import { useSyncTask } from '../composables/useSyncTask'
import { useNotification } from '../composables/useNotification'

const props = defineProps({
  // Dernière synchro de chaque démarche, lue en base (useSyncHistory)
  history: { type: Array, default: () => [] },
  // Noms des démarches par numéro, connus après le test de connexion des volets
  titles: { type: Object, default: () => ({}) }
})

const { seriesTasks } = useSyncTask()
const { notify } = useNotification()
const tableEl = ref(null)

// Synchros lancées depuis la page ; à défaut, dernières synchros lues en base
const isLive = computed(() => seriesTasks.value.length > 0)
const rows = computed(() => (isLive.value
  ? seriesTasks.value.map(task => ({ ...task, key: task.taskId }))
  : props.history
))

// Nouveau lancement (une démarche ou une série) ou reprise à la réouverture de la
// page : la liste des synchros suivies est remplacée, son premier taskId change.
// Le passage à la démarche suivante d'une série ne la remplace pas.
// flush 'post' : le tableau est rendu avant le scroll, même s'il vient d'apparaître.
watch(() => seriesTasks.value[0]?.taskId, (taskId) => {
  if (taskId) tableEl.value?.scrollIntoView({ behavior: 'smooth' })
}, { flush: 'post' })

const formatDemarche = (task) => {
  const title = props.titles[task.demarcheNumber]

  return title ? `N°${task.demarcheNumber} — ${title}` : `N°${task.demarcheNumber}`
}

const pad = (value) => String(value).padStart(2, '0')

// Année, mois, jour, heure, minute : 2026-11-02 14:41
const formatDate = (date) =>
  `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`

const resultMessage = (task) => {
  if (task.status !== 'completed') return task.message
  if (task.syncReason === 'already_up_to_date') return 'Grist déjà à jour'

  const updatedCount = task.result?.success_count ?? 0
  const deletedCount = task.result?.deleted_dossiers_count ?? 0
  const deleted = `${deletedCount} à la corbeille ou supprimé(s)`
  if (deletedCount > 0 && updatedCount === 0) return `Dossiers : ${deleted}`
  const updated = `${updatedCount} dossiers mis à jour/ajoutés`

  return deletedCount > 0 ? `${updated}, ${deleted}` : updated
}

// Message suivi, une fois la synchro terminée, de sa date au format court
const formatMessage = (task) => (task.endTime
  ? `${resultMessage(task)} · ${formatDate(task.endTime)}`
  : resultMessage(task)
)

const statusBadge = (task) => {
  const errorCount = task.result?.error_count ?? 0
  if (errorCount > 0) return { label: `${errorCount} erreur(s)`, type: 'error' }
  if (task.status === 'error') return { label: 'Erreur', type: 'error' }
  if (task.status === 'completed') return { label: 'Terminée', type: 'success' }
  if (task.status === 'running') return { label: 'En cours', type: 'info' }

  // « standard » : badge gris de base (sans type, DsfrBadge retombe sur « info », bleu)
  return { label: 'En attente', type: 'standard' }
}

const copyLogs = (task) => {
  const text = task.logs.map(log => log.message).join('\n')
  navigator.clipboard
    .writeText(text)
    .then(() => notify('Logs copiés dans le presse-papiers', 'success'))
    .catch(() => notify('Erreur lors de la copie des logs', 'error'))
}
</script>

<template>
  <!-- Sans marge basse : la barre de progression s'y colle ; App.vue porte l'espacement -->
  <div
    v-if="rows.length"
    ref="tableEl"
    class="fr-table fr-mb-0"
  >
    <table data-test-id="sync-series-table">
      <!-- Largeurs fixes : le contenu, qui change à chaque événement, ne redimensionne plus les colonnes -->
      <colgroup>
        <col class="col-demarche">
        <col>
        <col class="col-status">
        <!-- Logs en mémoire seulement : pas de colonne pour les synchros lues en base -->
        <col
          v-if="isLive"
          class="col-logs"
        >
      </colgroup>
      <thead>
        <tr>
          <th :colspan="isLive ? 4 : 3">Détails des synchronisations</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="task in rows"
          :key="task.key"
        >
          <td
            class="ellipsis"
            :title="formatDemarche(task)"
          >
            {{ formatDemarche(task) }}
          </td>
          <td
            class="ellipsis"
            :title="formatMessage(task)"
          >
            {{ formatMessage(task) }}
          </td>
          <td class="nowrap">
            <span class="badges">
              <DsfrBadge
                :label="statusBadge(task).label"
                :type="statusBadge(task).type"
                small
              />
              <DsfrBadge
                :label="task.auto ? 'Auto' : 'Manuelle'"
                type="standard"
                small
                no-icon
                data-test-id="sync-type-badge"
              />
            </span>
          </td>
          <td
            v-if="isLive"
            class="nowrap"
          >
            <DsfrButton
              label="Copier les logs"
              tertiary
              no-outline
              size="sm"
              :disabled="!task.logs.length"
              @click="copyLogs(task)"
            />
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
/* Le DSFR passe le tableau en display: block, ce qui ignore table-layout */
table {
  display: table;
  table-layout: fixed;
  width: 100%;
}

.col-demarche {
  width: 30%;
}

.col-status {
  width: 15rem;
}

.col-logs {
  width: 11rem;
}

/* Texte aligné à gauche sur celui du bandeau de progression (marge des cartes DSFR) */
th:first-child,
td:first-child {
  padding-left: 2rem;
}

.nowrap {
  white-space: nowrap;
}

.badges {
  display: inline-flex;
  gap: 0.5rem;
}

.ellipsis {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
