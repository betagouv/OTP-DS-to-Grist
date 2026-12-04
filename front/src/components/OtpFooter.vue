<script setup>
// Infos affichées en pied de page, injectées par Flask dans index.html
const APP_INFO = window.APP_INFO ?? {}
</script>

<template>
  <footer
    class="fr-footer"
    role="contentinfo"
  >
    <div class="fr-container otp-footer__top">
      <a
        class="fr-footer__brand"
        href="/"
        title="Retour à l'accueil"
      >
        <p class="fr-logo">
          République
          <br>Française
        </p>
      </a>
      <p class="otp-footer__desc">
        Application de synchronisation pour Démarche Numérique et Grist
      </p>
    </div>
    <div class="fr-footer__bottom">
      <div class="fr-container">
        <ul class="fr-footer__bottom-list">
          <li class="fr-footer__bottom-item">
            <span class="fr-footer__bottom-link">Synchro auto quotidienne à {{ APP_INFO.sync_schedule_time }}</span>
          </li>
          <li class="fr-footer__bottom-item">
            <a
              class="fr-footer__bottom-link"
              :href="APP_INFO.release_url"
              target="_blank"
              rel="noopener noreferrer"
            >
              {{ APP_INFO.version_display }}
            </a>
          </li>
        </ul>
      </div>
    </div>
  </footer>
</template>

<style scoped>
/* Logo ferré à gauche, description ferrée à droite */
.otp-footer__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 1rem;
}

.otp-footer__desc {
  margin: 0;
  font-size: 0.875rem;
  line-height: 1.5rem;
}

/* Le lien de version a le même rendu que le texte à côté :
   sans icône de lien externe ni soulignement */
.fr-footer__bottom-link {
  text-decoration: none;
}

.fr-footer__bottom-link:after {
  content: none;
}

/* Le logo n'est pas souligné : on annule le background des liens [href]
   (dans le Jinja, c'était fait par .fr-enlarge-link a) */
a.fr-footer__brand {
  background-image: none;
}
</style>
