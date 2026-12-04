<script setup>
// Nom d'environnement affiché dans le bandeau, injecté par Flask dans index.html
const ENV_NAME = window.ENV_NAME ?? ''
</script>

<template>
  <div class="fr-notice fr-notice--info">
    <div class="fr-container">
      <div class="fr-notice__body">
        <p>
          <span class="fr-notice__title">
            Produit en expérimentation<template v-if="ENV_NAME"> - {{ ENV_NAME }}</template> -
          </span>
          Aidez-nous à l'améliorer,
          <a
            class="fr-link"
            href="https://tally.so/r/QKd0Wg"
            target="_blank"
            rel="noopener noreferrer"
            aria-label="Ouvrir le formulaire de contact One Trick Pony (nouvel onglet)"
          >donnez-nous votre avis !</a>
        </p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.fr-notice {
  text-align: center;
}

/* Icône DSFR du titre remplacée par celle du paragraphe ci-dessous */
.fr-notice--info .fr-notice__title:before {
  display: none;
}

/* DSFR 1.15 : corps en flex (space-between), text-align ne centre plus */
.fr-notice--info .fr-notice__body {
  justify-content: center;
}

.fr-notice--info .fr-notice__body p:before {
  content: '';
  display: inline-block;
  -webkit-mask-image: url(/static/img/fr--info-fill.svg);
  mask-image: url(/static/img/fr--info-fill.svg);

  width: var(--icon-size);
  height: var(--icon-size);
  background-color: currentColor;
  --icon-size: 1.5rem;
  flex: 0 0 auto;
  vertical-align: calc((0.75em - var(--icon-size)) * 0.5);

  width: 1.5rem;
  height: 1.5rem;
}
</style>
