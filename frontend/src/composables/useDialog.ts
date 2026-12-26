import { nextTick, onBeforeUnmount, ref, watch } from 'vue'

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled])'

/**
 * Keyboard behaviour of a modal dialog: takes the focus, keeps Tab inside, closes with Escape
 * and gives the focus back. Bind the returned ref to the element with role="dialog".
 */
export const useDialog = (isOpen: () => boolean, close: () => void) => {
  const dialogRef = ref<HTMLElement | null>(null)
  let returnFocusTo: HTMLElement | null = null

  const onKeydown = (event: KeyboardEvent) => {
    const dialog = dialogRef.value
    if (!dialog) return
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      close()
      return
    }
    if (event.key !== 'Tab') return
    const items = [...dialog.querySelectorAll<HTMLElement>(FOCUSABLE)]
    const first = items[0]
    const last = items[items.length - 1]
    if (!first || !last) return
    const active = document.activeElement
    const outside = !dialog.contains(active) || active === dialog
    if (event.shiftKey && (outside || active === first)) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && (outside || active === last)) {
      event.preventDefault()
      first.focus()
    }
  }

  const release = () => {
    document.removeEventListener('keydown', onKeydown, true)
    returnFocusTo?.focus()
    returnFocusTo = null
  }

  watch(
    isOpen,
    async (open, wasOpen) => {
      if (!open) {
        if (wasOpen) release()
        return
      }
      returnFocusTo = document.activeElement instanceof HTMLElement ? document.activeElement : null
      document.addEventListener('keydown', onKeydown, true)
      await nextTick()
      // The dialog itself, not a button: Enter must not confirm by accident.
      dialogRef.value?.focus()
    },
    { immediate: true },
  )
  onBeforeUnmount(() => {
    if (isOpen()) release()
  })

  return { dialogRef }
}
