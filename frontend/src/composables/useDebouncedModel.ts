import { computed, onBeforeUnmount, ref, watch } from 'vue'

/**
 * v-model for a text filter: the field shows every character at once, the value is only
 * passed on after a pause in typing. Clearing the field and `flush` (Enter, leaving the
 * field) pass it on immediately.
 */
export const useDebouncedModel = (
  source: () => string,
  update: (value: string) => void,
  delay = 300,
) => {
  const draft = ref(source())
  let timer: ReturnType<typeof setTimeout> | undefined

  const cancel = () => {
    clearTimeout(timer)
    timer = undefined
  }
  const flush = () => {
    cancel()
    if (draft.value !== source()) update(draft.value)
  }

  watch(source, (value) => {
    cancel()
    draft.value = value
  })
  onBeforeUnmount(cancel)

  const model = computed({
    get: () => draft.value,
    set: (value: string) => {
      draft.value = value
      cancel()
      if (value) timer = setTimeout(flush, delay)
      else flush()
    },
  })
  return { model, flush }
}
