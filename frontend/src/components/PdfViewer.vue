<template>
  <section
    class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900"
  >
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h3 class="text-lg font-semibold text-slate-900 dark:text-slate-100">PDF Viewer</h3>
        <p class="text-xs text-slate-500 dark:text-slate-400">
          Page {{ displayPage }} of {{ pageCount || '...' }}
        </p>
      </div>
      <div class="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
        <button
          class="rounded-md border border-slate-200 bg-white px-2 py-1 font-semibold text-slate-600 hover:border-slate-300 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:border-slate-500"
          :disabled="!pageCount || displayPage <= 1"
          @click="changePage(displayPage - 1)"
        >
          Prev
        </button>
        <input
          class="h-8 w-16 rounded-md border border-slate-200 bg-white px-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
          type="number"
          aria-label="Page"
          min="1"
          :max="pageCount || undefined"
          v-model.number="pageInput"
          @change="applyPageInput"
        />
        <button
          class="rounded-md border border-slate-200 bg-white px-2 py-1 font-semibold text-slate-600 hover:border-slate-300 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:border-slate-500"
          :disabled="!pageCount || displayPage >= pageCount"
          @click="changePage(displayPage + 1)"
        >
          Next
        </button>
        <button
          class="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 font-semibold text-slate-600 hover:border-slate-300 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:border-slate-500"
          @click="fitToWidth"
        >
          Fit
        </button>
      </div>
    </div>

    <div
      ref="containerRef"
      class="relative mt-4 w-full overflow-auto rounded-lg border border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-950"
    >
      <div
        v-if="error"
        class="flex items-center justify-center p-6 text-sm text-rose-600 dark:text-rose-300"
      >
        {{ error }}
      </div>
      <div v-else class="relative">
        <canvas ref="canvasRef" class="block"></canvas>
        <div
          v-if="highlightRects.length"
          class="pointer-events-none absolute inset-0"
          :style="{ width: `${viewportWidth}px`, height: `${viewportHeight}px` }"
        >
          <div
            v-for="(rect, idx) in highlightRects"
            :key="`hl-${idx}`"
            class="absolute rounded-sm border border-amber-400 bg-amber-200/50 shadow-sm"
            :style="{
              left: `${rect.left}px`,
              top: `${rect.top}px`,
              width: `${rect.width}px`,
              height: `${rect.height}px`,
            }"
          ></div>
        </div>
      </div>
      <div
        v-if="loading"
        class="absolute inset-0 flex items-center justify-center text-xs text-slate-500 dark:text-slate-400"
      >
        Loading PDF...
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import * as pdfjsLib from 'pdfjs-dist'
import type { PDFDocumentLoadingTask, PDFDocumentProxy, PDFPageProxy } from 'pdfjs-dist'

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).href

// More than 2x is not visible in a document but costs memory with every step.
const MAX_PIXEL_RATIO = 2

type BBox = [number, number, number, number]

const errorMessage = (err: unknown, fallback: string) => {
  if (err instanceof Error) return err.message || fallback
  if (typeof err === 'string') return err || fallback
  return fallback
}

const props = defineProps<{
  pdfUrl: string
  page?: number
  highlights?: BBox[] | null
}>()

const emit = defineEmits<{
  (e: 'update:page', value: number): void
  (e: 'loaded', pageCount: number): void
}>()

const containerRef = ref<HTMLDivElement | null>(null)
const canvasRef = ref<HTMLCanvasElement | null>(null)
const pdfDoc = shallowRef<PDFDocumentProxy | null>(null)
const pageCount = ref(0)
const loading = ref(false)
const error = ref('')
const viewportWidth = ref(0)
const viewportHeight = ref(0)
const pageInput = ref(1)
let resizeObserver: ResizeObserver | null = null
let loadingTask: PDFDocumentLoadingTask | null = null
let observedWidth = 0
const renderTask = shallowRef<pdfjsLib.RenderTask | null>(null)
const renderChain = ref<Promise<void>>(Promise.resolve())
const pendingPage = ref<number | null>(null)
const renderScheduled = ref(false)

const displayPage = computed(() => {
  if (props.page && props.page > 0) return props.page
  return 1
})

const normalizedHighlights = computed(() => {
  if (!props.highlights || props.highlights.length === 0) return []
  return props.highlights.filter((b) => Array.isArray(b) && b.length === 4)
})

const highlightRects = computed(() => {
  if (!viewportWidth.value || !viewportHeight.value) return []
  return normalizedHighlights.value.map((bbox) => {
    const [x0, y0, x1, y1] = bbox
    return {
      left: Math.max(0, x0 * viewportWidth.value),
      top: Math.max(0, y0 * viewportHeight.value),
      width: Math.max(4, (x1 - x0) * viewportWidth.value),
      height: Math.max(4, (y1 - y0) * viewportHeight.value),
    }
  })
})

const applyPageInput = () => {
  const next = Math.max(1, Math.min(pageCount.value || 1, pageInput.value || 1))
  changePage(next)
}

const changePage = (value: number) => {
  emit('update:page', value)
  pageInput.value = value
}

const fitToWidth = () => {
  if (!pdfDoc.value) return
  scheduleRender(displayPage.value)
}

const cancelRender = () => {
  try {
    renderTask.value?.cancel()
  } catch {
    // ignore cancellation errors
  }
  renderTask.value = null
}

// Frees the pages and the worker memory of the current document (also while it still loads).
const releasePdf = () => {
  cancelRender()
  pdfDoc.value = null
  const task = loadingTask
  loadingTask = null
  void task?.destroy().catch(() => undefined)
}

const loadPdf = async () => {
  if (!props.pdfUrl) return
  releasePdf()
  loading.value = true
  error.value = ''
  const task = pdfjsLib.getDocument(props.pdfUrl)
  loadingTask = task
  try {
    const doc = await task.promise
    if (loadingTask !== task) return // another document was opened in the meantime
    pdfDoc.value = doc
    pageCount.value = doc.numPages
    emit('loaded', pageCount.value)
    pageInput.value = displayPage.value
    scheduleRender(displayPage.value)
  } catch (err: unknown) {
    if (loadingTask === task) error.value = errorMessage(err, 'Failed to load PDF.')
  } finally {
    if (loadingTask === task) loading.value = false
  }
}

const scheduleRender = (pageNumber: number) => {
  pendingPage.value = pageNumber
  if (renderScheduled.value) return
  renderScheduled.value = true
  queueMicrotask(() => {
    renderScheduled.value = false
    const nextPage = pendingPage.value
    if (nextPage == null) return
    pendingPage.value = null
    renderChain.value = renderChain.value.then(() => renderPage(nextPage))
  })
}

const renderPage = async (pageNumber: number) => {
  const doc = pdfDoc.value
  if (!doc) return
  const canvas = canvasRef.value
  const container = containerRef.value
  if (!canvas || !container) return
  let page: PDFPageProxy
  try {
    page = await doc.getPage(pageNumber)
  } catch (err: unknown) {
    if (pdfDoc.value === doc) error.value = errorMessage(err, 'Failed to render page.')
    return
  }
  if (pdfDoc.value !== doc) return
  const baseViewport = page.getViewport({ scale: 1 })
  const maxWidth = Math.max(320, container.clientWidth - 16)
  const scale = Math.min(2.5, maxWidth / baseViewport.width)
  const viewport = page.getViewport({ scale })
  viewportWidth.value = viewport.width
  viewportHeight.value = viewport.height
  // Draw in device pixels, show in CSS pixels; otherwise text is blurry on HiDPI screens.
  const pixelRatio = Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO)
  canvas.width = Math.floor(viewport.width * pixelRatio)
  canvas.height = Math.floor(viewport.height * pixelRatio)
  canvas.style.width = `${viewport.width}px`
  canvas.style.height = `${viewport.height}px`
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  cancelRender()
  const task = page.render({
    canvas,
    canvasContext: ctx,
    viewport,
    transform: pixelRatio === 1 ? undefined : [pixelRatio, 0, 0, pixelRatio, 0, 0],
  })
  renderTask.value = task
  try {
    await task.promise
  } catch (err: unknown) {
    const cancelled = err instanceof Error && err.name === 'RenderingCancelledException'
    if (!cancelled && pdfDoc.value === doc) {
      error.value = errorMessage(err, 'Failed to render page.')
    }
  } finally {
    if (renderTask.value === task) {
      renderTask.value = null
    }
  }
}

onMounted(() => {
  loadPdf()
  if (containerRef.value) {
    resizeObserver = new ResizeObserver(([entry]) => {
      // Rendering changes the height; only a new width needs another pass.
      const width = Math.round(entry?.contentRect.width ?? 0)
      if (width === observedWidth) return
      observedWidth = width
      scheduleRender(displayPage.value)
    })
    resizeObserver.observe(containerRef.value)
  }
})

onUnmounted(() => {
  resizeObserver?.disconnect()
  releasePdf()
})

watch(
  () => props.pdfUrl,
  async (next, prev) => {
    if (next && next !== prev) {
      await loadPdf()
    }
  },
)

watch(
  () => displayPage.value,
  async (next) => {
    pageInput.value = next
    scheduleRender(next)
  },
)
</script>
