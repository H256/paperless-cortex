/* @vitest-environment jsdom */
import { afterEach, describe, expect, it } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ChoiceDialog from './ChoiceDialog.vue'
import ConfirmDialog from './ConfirmDialog.vue'
import WritebackConflictModal from './WritebackConflictModal.vue'

let wrapper: VueWrapper | undefined
let opener: HTMLButtonElement | undefined

const dialogs = [
  ['ConfirmDialog', ConfirmDialog, { title: 'Delete?', message: 'Really?' }],
  ['ChoiceDialog', ChoiceDialog, { title: 'Which one?', message: 'Choose', primaryLabel: 'A', secondaryLabel: 'B' }],
  ['WritebackConflictModal', WritebackConflictModal, { running: false, conflicts: [], resolutions: {} }],
] as const

const press = (key: string, shiftKey = false) => {
  const event = new KeyboardEvent('keydown', { key, shiftKey, bubbles: true, cancelable: true })
  ;(document.activeElement ?? document.body).dispatchEvent(event)
  return event
}

describe.each(dialogs)('%s', (_name, component, props) => {
  const open = async () => {
    opener = document.createElement('button')
    document.body.append(opener)
    opener.focus()
    wrapper = mount(component as never, { props: { ...props, open: false } as never, attachTo: document.body })
    await wrapper.setProps({ open: true } as never)
    await flushPromises()
    return wrapper
  }
  afterEach(() => {
    wrapper?.unmount()
    opener?.remove()
  })

  it('is announced as a modal dialog with its title and takes the focus', async () => {
    const dialog = (await open()).get('[role="dialog"]')
    expect(dialog.attributes('aria-modal')).toBe('true')
    expect(document.getElementById(dialog.attributes('aria-labelledby')!)?.textContent?.trim()).toBeTruthy()
    expect(document.activeElement).toBe(dialog.element)
  })

  it('closes with Escape and gives the focus back', async () => {
    const view = await open()
    press('Escape')
    expect(view.emitted('cancel')).toHaveLength(1)
    await view.setProps({ open: false } as never)
    await flushPromises()
    expect(document.activeElement).toBe(opener)
    press('Escape')
    expect(view.emitted('cancel')).toHaveLength(1)
  })

  it('keeps Tab inside', async () => {
    const buttons = (await open()).findAll<HTMLButtonElement>('button')
    const first = buttons[0]!.element
    const last = buttons[buttons.length - 1]!.element
    press('Tab', true)
    expect(document.activeElement).toBe(last)
    expect(press('Tab').defaultPrevented).toBe(true)
    expect(document.activeElement).toBe(first)
  })
})
