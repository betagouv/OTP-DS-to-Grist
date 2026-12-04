import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { mount } from '@vue/test-utils'

import OtpHeader from '../OtpHeader.vue'

const mountHeader = () => mount(OtpHeader)

describe('OtpHeader', () => {
  beforeEach(() => {
    window.HELP_LINKS = { faq: 'https://aide.example.com/faq' }
    window.history.pushState({}, '', '/')
  })

  afterEach(() => {
    delete window.HELP_LINKS
    window.history.pushState({}, '', '/')
  })

  it('affiche le logo, le titre, le badge et le tagline', () => {
    const wrapper = mountHeader()

    const header = wrapper.find('header.fr-header')
    expect(header.exists()).toBe(true)
    expect(header.find('.fr-logo').text()).toContain('République')
    expect(header.find('.fr-header__service-title').text()).toContain(
      'One Trick Pony DN to Grist'
    )
    expect(header.find('.fr-badge').text()).toBe('BETA')
    expect(header.find('.fr-header__service-tagline').text()).toBe(
      'Synchronisation Démarche Numérique vers Grist'
    )
  })

  it('active Accueil sur / et pointe Ressources vers le lien d\'aide injecté', () => {
    const wrapper = mountHeader()

    const items = wrapper.findAll('.otp-nav li')
    expect(items[0].classes()).toContain('active')
    expect(items[0].find('a').attributes('href')).toBe('/')

    const ressources = items[1].find('a')
    expect(ressources.text()).toBe('Ressources')
    expect(ressources.attributes('href')).toBe('https://aide.example.com/faq')
    expect(ressources.attributes('target')).toBe('_blank')
    expect(ressources.attributes('rel')).toContain('noopener')
  })

  it('n\'active pas Accueil sur une autre page', () => {
    window.history.pushState({}, '', '/wip')
    const wrapper = mountHeader()

    expect(wrapper.find('.otp-nav li').classes()).not.toContain('active')
  })
})
