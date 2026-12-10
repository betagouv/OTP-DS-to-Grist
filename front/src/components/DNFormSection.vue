<script setup>
import { ref, watch, computed } from 'vue'

import {
  DsfrAccordion,
  DsfrBadge,
  DsfrButton,
  DsfrButtonGroup,
  DsfrInputGroup,
  DsfrInput,
  DsfrToggleSwitch
} from '@gouvminint/vue-dsfr'

import DsfrInfoIcon from './ui/icons/DsfrInfoIcon.vue'
import FieldLabel from './FieldLabel.vue'
import DNFiltersSection from './DNFiltersSection.vue'
import { useAutoSync } from '../composables/useAutoSync'
import { useConnectionCheck, CONNECTION_STATUS } from '../composables/useConnectionCheck'
import OtpAlert from './ui/OtpAlert.vue'
import SplitButton from './ui/SplitButton.vue'
import { debounce } from '../utils/debounce'

const props = defineProps({
  existingConfig: { type: Object, default: null },
  gristError: { type: String, default: null },
  canDelete: { type: Boolean, default: false },
  canSync: { type: Boolean, default: false },
  inFlight: { type: Boolean, default: false },
  error: { type: String, default: null },
  index: { type: Number, required: true }
})

// Action secondaire du bouton de synchronisation : synchro complète, qui
// redemande tous les dossiers à DN au lieu des seuls modifiés
const FORCE_FULL_SYNC = 'force-full-sync'
const SYNC_ACTIONS = [
  { label: 'Synchronisation forcée', value: FORCE_FULL_SYNC, icon: 'fr-icon-restart-line' }
]

const {HELP_LINKS} = window
const DEFAULT_DN_TITLE = 'Configurer votre démarche'
const ERROR_DN_TITLE = 'Échec'
const DEFAULT_DN_PLACEHOLDER = 'Saisissez votre clé Démarche Numérique'
const DN_NETWORK_ERROR = 'Erreur lors du test de connexion'

const accordionTitleDN = ref(DEFAULT_DN_TITLE)
const inputDNToken = ref('')
const inputDNNumber = ref('')
const dnTokenPlaceholder = ref(DEFAULT_DN_PLACEHOLDER)
const isDirty = ref(false)
const dnFiltersError = ref('')
const dnFiltersSectionRef = ref(null)
const { scheduleEnabled, scheduleLoading, nextRun, fetchSchedule, setScheduleEnabled } = useAutoSync()
const scheduleToggle = ref(false)

const nextRunLabel = computed(() => {
  if (!nextRun.value) return null

  return new Date(nextRun.value).toLocaleString('fr-FR')
})

const formatTitle = (number, title) => (number ? `N°${number} — ${title}` : title)

const dnConnection = useConnectionCheck({ networkErrorMessage: DN_NETWORK_ERROR })
const dnErrorMessage = dnConnection.errorMessage

// Corps du test de connexion, ou null s'il manque le numéro ou un jeton
// (saisi, ou à défaut celui stocké pour une config enregistrée)
const buildDNTestBody = () => {
  if (!inputDNNumber.value) return null
  if (!inputDNToken.value && !props.existingConfig?.otp_config_id) return null

  return {
    type: 'demarches',
    demarche_number: inputDNNumber.value,
    ...(inputDNToken.value
      ? { api_token: inputDNToken.value }
      : { otp_config_id: props.existingConfig.otp_config_id })
  }
}

const validateDSConnection = async () => {
  const body = buildDNTestBody()
  if (!body) return

  accordionTitleDN.value = '...'

  try {
    const result = await dnConnection.check(body)
    accordionTitleDN.value = result.success
      ? formatTitle(inputDNNumber.value, result.title || DEFAULT_DN_TITLE)
      : ERROR_DN_TITLE
    if (result.success && result.title) emit('title-loaded', inputDNNumber.value, result.title)
  } catch {
    accordionTitleDN.value = ERROR_DN_TITLE
  }

  emit('error-update', dnErrorMessage.value)
  debouncedAutoSave()
}

const emit = defineEmits(['error-update', 'save', 'delete', 'sync', 'clear-error', 'title-loaded'])

const handleSyncAction = (value) => {
  if (value === FORCE_FULL_SYNC) emit('sync', props.index, { forceFullSync: true })
}

const sectionEmpty = computed(() => {
  const isUnsaved = props.existingConfig === null
    || props.existingConfig?.otp_config_id === null

  return isUnsaved && inputDNToken.value === '' && inputDNNumber.value === ''
})

// Le jeton est vérifié par le test de connexion (mené avec le numéro de démarche)
const dnVerified = computed(() => dnConnection.status.value === CONNECTION_STATUS.VERIFIED)

const configValid = computed(() =>
  props.gristError === '' && dnErrorMessage.value === '' && dnFiltersError.value === ''
)

const debouncedValidate = debounce(validateDSConnection)

const debouncedAutoSave = debounce(() => {
  if (isDirty.value && configValid.value && !sectionEmpty.value) emit('save', props.index)
}, 1500)

// Ré-arme l'auto-save quand l'erreur Grist se règle : une section DN éditée
// avant la validation de la clé Grist est alors sauvegardée (tâche 393)
watch(() => props.gristError, () => debouncedAutoSave())

const handleDNInputsChange = () => {
  isDirty.value = true
  dnConnection.reset()
  emit('error-update', null)
  debouncedValidate()
  debouncedAutoSave()
}

const handleDNFiltersChange = () => {
  isDirty.value = true
  debouncedAutoSave()
}

const handleAutoSyncToggle = (enabled) => {
  isDirty.value = true
  scheduleToggle.value = enabled
  setScheduleEnabled(enabled)
  debouncedAutoSave()
}

defineExpose({
  getData: () => ({
    token: inputDNToken.value,
    demarche_number: inputDNNumber.value,
    auto_sync_enabled: scheduleToggle.value,
    ...(dnFiltersSectionRef.value?.getData() ?? {})
  })
})

const applyExistingConfig = async (config) => {
  if (config.demarche_number)
    inputDNNumber.value = config.demarche_number

  if (config.has_ds_token)
    dnTokenPlaceholder.value = '****************************************'

  if (config.otp_config_id && config.demarche_number) {
    await validateDSConnection()
  } else {
    emit('error-update', null)
  }
}

const resetConfig = () => {
  inputDNNumber.value = ''
  inputDNToken.value = ''
  dnTokenPlaceholder.value = DEFAULT_DN_PLACEHOLDER
  accordionTitleDN.value = DEFAULT_DN_TITLE
  emit('error-update', null)
}

watch(() => props.existingConfig, async (config) => {
  dnConnection.reset()

  // La garde ci-dessous protège les champs des réécritures du reload (frappes
  // pendant une sauvegarde en vol), mais le rafraîchissement du schedule
  // (badge + prochaine synchronisation) a toujours lieu pour refléter l'état
  // côté serveur.
  const hasLocalEdits = isDirty.value

  if (config?.otp_config_id) {
    await fetchSchedule(config.otp_config_id)
  } else {
    setScheduleEnabled(false)
  }

  if (!hasLocalEdits) {
    config ? applyExistingConfig(config) : resetConfig()
    isDirty.value = false
    scheduleToggle.value = scheduleEnabled.value
  }
}, {immediate: true})
</script>

<template>
  <div>
    <OtpAlert
      v-if="error"
      type="error"
      :title="error"
      closeable
      class="fr-mb-3w"
      @close="$emit('clear-error')"
    />

    <DsfrAccordion>
      <template #title>
        <div class="otp-accordion-title-row fr-pr-2w">
          <span
            class="otp-accordion-title"
            :title="accordionTitleDN"
          >{{ accordionTitleDN }}</span>
          <DsfrBadge
            v-if="existingConfig?.otp_config_id"
            :label="scheduleEnabled ? 'Automatique' : 'Manuelle'"
            :title="scheduleEnabled ? 'Synchronisation automatique' : 'Synchronisation manuelle'"
            type="grey"
            no-icon
            class="otp-accordion-badge"
            data-test-id="schedule-badge"
          />
        </div>
      </template>

      <DsfrInputGroup
        :error-message="dnErrorMessage"
      >
        <h5 class="fr-mt-3w fr-mb-0">
          Renseignez les informations de votre démarche numérique
        </h5>
        <!--
          Jeton masqué en CSS, pas en type="password" :
          un champ password réclame un champ login pour l'accessibilité
          & déclencherait la proposition de sauvegarde de Chrome
        -->
        <DsfrInput
          v-model="inputDNToken"
          :error-message="dnErrorMessage"
          data-test-id="dn-token"
          class="otp-input-token"
          label-visible
          :placeholder="dnTokenPlaceholder"
          type="text"
          autocomplete="off"
          required
          @input="handleDNInputsChange"
        >
          <template #label>
            <FieldLabel
              label="Jeton d'API *"
              :verified="dnVerified"
            />
          </template>
        </DsfrInput>
        <p class="fr-mt-2w">
          <DsfrInfoIcon class="fr-mr-1v" />
          <a
            :href="HELP_LINKS.token_api"
            target="_blank"
            rel="noopener noreferrer"
            class="fr-link fr-text--xs"
          >Où trouver votre jeton API ?</a>
        </p>

        <DsfrInput
          v-model="inputDNNumber"
          class="otp-input-demarche-number"
          data-test-id="dn-number"
          label-visible
          placeholder="Ex. : 123456"
          inputmode="numeric"
          required
          @input="handleDNInputsChange"
        >
          <template #label>
            <FieldLabel label="Numéro de démarche *" />
          </template>
        </DsfrInput>
      </DsfrInputGroup>

      <hr class="fr-hr">

      <DNFiltersSection
        ref="dnFiltersSectionRef"
        :existing-config="existingConfig"
        @change="handleDNFiltersChange"
        @error-update="dnFiltersError = $event"
      />

      <hr class="fr-hr fr-mt-3w">

      <h5 class="fr-mb-2w">Synchronisation automatique</h5>

      <DsfrToggleSwitch
        :input-id="`auto_sync_enabled-${index}`"
        :name="`auto_sync_enabled-${index}`"
        :model-value="scheduleToggle"
        :disabled="scheduleLoading"
        label="Synchroniser automatiquement chaque nuit"
        no-text
        :hint="scheduleEnabled && nextRunLabel ? `Prochaine synchronisation : ${nextRunLabel}` : ''"
        class="fr-mb-3w"
        data-test-id="auto-sync-toggle"
        @update:model-value="handleAutoSyncToggle"
      />

      <!-- fr-btns-group--icon-left : sans elle, le DSFR réduit à leur icône les boutons qui en ont une -->
      <DsfrButtonGroup
        class="fr-btns-group--icon-left"
        inline-layout-when="always"
        size="medium"
      >
        <SplitButton
          label="Lancer la synchronisation"
          toggle-label="Autres options de synchronisation"
          data-test-id="sync-button"
          :actions="SYNC_ACTIONS"
          :disabled="!canSync || sectionEmpty || inFlight"
          @click="$emit('sync', index)"
          @action="handleSyncAction"
        />

        <DsfrButton
          label="Supprimer cette démarche"
          icon="fr-icon-delete-line"
          data-test-id="delete-config-button"
          secondary
          :disabled="!canDelete || sectionEmpty || inFlight"
          @click="$emit('delete', index)"
        />
      </DsfrButtonGroup>
    </DsfrAccordion>
  </div>
</template>

<style scoped>
/* Panneau de l'accordéon aligné sur son titre : sans les marges négatives
   que le DSFR lui donne à partir de md */
.fr-accordion > :deep(.fr-collapse) {
  margin: 0 !important;
}

.otp-accordion-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
}
.otp-accordion-title {
  flex: 1;
  min-width: 0;
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
}
.otp-accordion-badge {
  flex-shrink: 0;
}
/* Largeur ajustée à un numéro de démarche (quelques chiffres) plus le padding
   horizontal du champ DSFR. DsfrInput rend un fragment : :deep() est requis
   pour atteindre l'input depuis ce composant. */
:deep(.otp-input-demarche-number) {
  max-width: calc(20ch + 2rem);
}
</style>
