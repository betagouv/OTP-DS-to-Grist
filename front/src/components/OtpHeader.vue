<script setup>
// Liens d'aide injectés par Flask dans index.html
const HELP_LINKS = window.HELP_LINKS ?? {}

// Item de nav actif selon l'URL courante (équivalent Jinja de request.path == '/')
const isHome = window.location.pathname === '/'
</script>

<template>
  <header class="fr-header">
    <div class="fr-header__body">
      <div class="fr-container">
        <div class="fr-header__body-row">
          <div class="fr-header__brand fr-enlarge-link">
            <div class="fr-header__brand-top">
              <div class="fr-header__logo">
                <p class="fr-logo">
                  République
                  <br>Française
                </p>
              </div>
            </div>
            <div class="fr-header__service">
              <a
                href="/"
                title="Accueil - One Trick Pony DS to Grist"
              >
                <span class="fr-header__service-title">
                  <span style="vertical-align: text-top; line-height: 22px">🦄</span>
                  One Trick Pony DN to Grist<span
                    class="fr-badge fr-badge--info fr-badge--sm fr-ml-1w"
                  >BETA</span>
                </span>
              </a>

              <p class="fr-header__service-tagline fr-mt-1w">
                Synchronisation Démarche Numérique vers Grist
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>

    <nav class="otp-nav">
      <div class="fr-container">
        <ul class="otp-list-horizontal">
          <li
            class="fr-nav-custom__item"
            :class="{ active: isHome }"
          >
            <a
              class="fr-link"
              href="/"
            >Accueil</a>
          </li>

          <li class="fr-nav-custom__item">
            <a
              class="fr-link"
              :href="HELP_LINKS.faq"
              target="_blank"
              rel="noopener noreferrer"
              aria-label="Aide (nouvelle fenêtre)"
            >
              Ressources
            </a>
          </li>
        </ul>
      </div>
    </nav>
  </header>
</template>

<style scoped>
/* Repris du <style> de templates/base.html */
.fr-header__brand .fr-badge--info:before {
  display: none;
}

.otp-nav {
  padding-top: 1em;
  border-style: solid;
  border-width: 1px;
  border-color: var(--border-default-grey) !important;
}

.otp-nav ul {
  display: flex;
  flex-direction: row;
  gap: 2rem;
  list-style: none;
}

.otp-nav .fr-link {
  font-size: 0.875rem !important;
}

.otp-nav .active {
  padding-bottom: 1em;
  border-bottom: 2px solid var(--background-action-high-blue-france);
  font-weight: bold;
}
</style>
