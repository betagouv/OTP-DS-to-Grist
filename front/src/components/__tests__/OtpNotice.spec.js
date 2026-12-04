import { describe, it, expect, afterEach } from 'vitest'
import { mount } from '@vue/test-utils'

import OtpNotice from '../OtpNotice.vue'

const mountNotice = () => mount(OtpNotice)

describe('OtpNotice', () => {
  afterEach(() => {
    delete window.ENV_NAME
  })

  it('affiche le bandeau et son lien de contact', () => {
    const wrapper = mountNotice()

    const notice = wrapper.find('.fr-notice.fr-notice--info')
    expect(notice.exists()).toBe(true)
    expect(notice.find('.fr-notice__title').text()).toContain(
      'Produit en expérimentation'
    )

    const link = notice.find('a.fr-link')
    expect(link.attributes('href')).toBe('https://tally.so/r/QKd0Wg')
    expect(link.attributes('target')).toBe('_blank')
    expect(link.attributes('rel')).toContain('noopener')
    expect(link.text()).toBe('donnez-nous votre avis !')
  })

  it('affiche le nom d\'environnement quand window.ENV_NAME est défini', () => {
    window.ENV_NAME = 'recette'
    const wrapper = mountNotice()

    expect(wrapper.find('.fr-notice__title').text()).toContain(
      'Produit en expérimentation - recette -'
    )
  })

  it('n\'affiche pas de nom d\'environnement quand window.ENV_NAME est absent', () => {
    const wrapper = mountNotice()

    expect(wrapper.find('.fr-notice__title').text()).toBe(
      'Produit en expérimentation -'
    )
  })
})
