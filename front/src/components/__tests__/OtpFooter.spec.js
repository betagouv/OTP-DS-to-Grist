import { describe, it, expect, afterEach } from 'vitest'
import { mount } from '@vue/test-utils'

import OtpFooter from '../OtpFooter.vue'

const mountFooter = () => mount(OtpFooter)

describe('OtpFooter', () => {
  afterEach(() => {
    delete window.APP_INFO
  })

  it('affiche la marque, la description et le lien d\'accueil', () => {
    const wrapper = mountFooter()

    const footer = wrapper.find('footer.fr-footer')
    expect(footer.exists()).toBe(true)
    expect(footer.attributes('role')).toBe('contentinfo')
    expect(wrapper.find('a.fr-footer__brand').attributes('href')).toBe('/')
    expect(wrapper.find('.otp-footer__desc').text()).toContain(
      'Application de synchronisation pour Démarche Numérique et Grist'
    )
  })

  it('affiche la synchro à gauche et le lien de version à sa droite', () => {
    window.APP_INFO = {
      version_display: 'v 1.2.3',
      release_url: 'https://github.com/betagouv/OTP-DS-to-Grist/blob/main/CHANGELOG.md#123-2026-01-01',
      sync_schedule_time: '03h00'
    }
    const wrapper = mountFooter()

    const items = wrapper.findAll('.fr-footer__bottom-item')
    expect(items).toHaveLength(2)
    expect(items[0].text()).toContain('Synchro auto quotidienne à 03h00')
    expect(items[0].find('a').exists()).toBe(false)

    const versionLink = items[1].find('a.fr-footer__bottom-link')
    expect(versionLink.text()).toBe('v 1.2.3')
    expect(versionLink.attributes('href')).toBe(window.APP_INFO.release_url)
    expect(versionLink.attributes('target')).toBe('_blank')
    expect(versionLink.attributes('rel')).toContain('noopener')
  })

  it('se rend sans erreur quand window.APP_INFO est absent', () => {
    const wrapper = mountFooter()

    expect(wrapper.find('footer.fr-footer').exists()).toBe(true)
    expect(wrapper.find('.fr-footer__bottom-list').text()).not.toContain('undefined')
  })
})
