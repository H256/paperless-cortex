<template>
  <section>
    <DocumentDetailHeader
      :title="document?.title || ''"
      :doc-id="docId"
      :header-meta-line="headerMetaLine"
      :active-run-label="activeRunLabel"
      :paperless-url="paperlessUrl"
      :review-marking="reviewMarking"
      :can-mark-reviewed="canMarkReviewed"
      :writeback-running="writebackRunning"
      :can-writeback="canWriteback"
      :writeback-button-title="writebackButtonTitle"
      :writeback-button-label="writebackButtonLabel"
      :reloading-all="reloadingAll"
      :queue-position="hasQueue && position ? { ...position, more: hasNext && !position.nextId } : null"
      :has-prev="hasPrev"
      :has-next="hasNext"
      :auto-advance="autoAdvance"
      @prev="goPrev"
      @next="goNext"
      @update:auto-advance="autoAdvance = $event"
      @back="navigateBackToDocuments"
      @mark-reviewed="markReviewedAction"
      @open-writeback-confirm="openWritebackConfirm"
      @reload="reloadAll"
    />

    <div v-if="showLoading" class="mt-6 space-y-4" data-testid="detail-skeleton" aria-busy="true">
      <div class="text-sm text-slate-500 dark:text-slate-400">Loading…</div>
      <div class="h-10 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800"></div>
      <div class="grid gap-4 xl:grid-cols-2">
        <div class="h-64 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800"></div>
        <div class="h-64 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800"></div>
      </div>
    </div>
    <div v-else class="mt-6 space-y-4">
      <div
        :class="splitActive
            ? 'grid gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] xl:items-start'
            : 'space-y-6'"
        data-testid="detail-layout"
      >
      <div class="min-w-0 space-y-4">
      <div class="flex items-center gap-3 rounded-xl border border-slate-200 bg-white p-2 text-xs font-semibold text-slate-600 shadow-sm dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">
        <label
          v-if="activeTab === 'suggestions'"
          class="order-last hidden shrink-0 items-center gap-1.5 whitespace-nowrap xl:inline-flex"
          title="Show the PDF next to the suggestions on wide screens"
        >
          <input v-model="splitView" type="checkbox" data-testid="split-view-toggle" />
          Side by side
        </label>
        <div class="min-w-0 flex-1 overflow-x-auto">
          <div class="flex min-w-max items-center gap-2">
            <button
              v-for="tab in tabs"
              :key="tab.key"
              class="rounded-lg px-3 py-1.5"
              :class="
                activeTab === tab.key
                  ? 'bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700'
              "
              @click="activeTab = tab.key"
            >
              {{ tab.label }}
            </button>
          </div>
        </div>
      </div>

      <DocumentMetadataSection v-if="activeTab === 'meta'" :rows="rows" />

      <DocumentTextQualitySection
        v-if="activeTab === 'text'"
        :content="document?.content || ''"
        :content-quality="contentQuality"
        :content-quality-error="contentQualityError"
        :ocr-scores="ocrScores"
        :ocr-scores-loading="ocrScoresLoading"
        :ocr-scores-error="ocrScoresError"
        :ocr-comparison="ocrComparison"
      />

      <DocumentSuggestionsSection
        v-if="activeTab === 'suggestions'"
        :suggestions="suggestions"
        :suggestions-error="suggestionsError"
        :suggestions-loading="suggestionsLoading"
        :suggestion-variants="suggestionVariants"
        :suggestion-variant-loading="suggestionVariantLoading"
        :suggestion-variant-error="suggestionVariantError"
        :suggestion-variant-wait="suggestionVariantWait"
        :current-values="currentValues"
        :compact="splitActive"
        :recommended-text-source="ocrComparison.recommendedSource"
        :recommendation-reason="ocrComparison.reason"
        :current-tag-list="currentTagList"
        :text-candidates="textCandidates"
        :text-sources="guidanceTextSources"
        :applying="suggestionsApplying"
        :import-date="document?.added || ''"
        @refresh="refreshSuggestionsAction"
        @suggest-field="suggestFieldAction"
        @apply-variant="applyVariantAction"
        @apply-variant-to-document="applyVariantToDocumentAction"
        @apply-to-document="applyToDocumentAction"
        @apply-selected="applySelectedAction"
        @jump-to-page="onPdfPageChange"
      />

      <DocumentChatSection v-if="activeTab === 'chat'" :doc-id="docId" />
      <DocumentSimilarSection
        v-if="activeTab === 'similar'"
        :similar-matches="similarMatches"
        :duplicate-matches="duplicateMatches"
        :loading="similarLoading"
        :error="similarError"
        :similar-min-score="similarMinScore"
        :duplicate-threshold="duplicateThreshold"
        :hide-reviewed="hideReviewed"
        :hidden-reviewed="hiddenReviewed"
        :paperless-base-url="paperlessBaseUrl"
        @refresh="loadSimilarity({ similarMinScore, duplicateThreshold, excludeReviewed: hideReviewed })"
        @open-doc="openSimilarDoc"
        @update:similar-min-score="similarMinScore = $event"
        @update:duplicate-threshold="duplicateThreshold = $event"
        @update:hide-reviewed="hideReviewed = $event"
      />

      <DocumentPagesSection
        v-if="activeTab === 'pages'"
        :page-texts="pageTexts"
        :vision-progress="pageTextsVisionProgress"
        :page-texts-error="pageTextsError"
        :aggregated-text="aggregatedText"
        :pdf-page="pdfPage"
        @jump-to-page="onPdfPageChange"
      />

      <DocumentOperationsSection
        v-if="activeTab === 'operations'"
        :continue-pipeline-loading="continuePipelineLoading"
        :continue-queued-waiting="continueQueuedWaiting"
        :has-active-task-runs="hasActiveTaskRuns"
        :doc-ops-loading="docOpsLoading"
        :pipeline-status-loading="pipelineStatusLoading"
        :pipeline-status-error="pipelineStatusError"
        :processing-done-count="processingDoneCount"
        :processing-required-count="processingRequiredCount"
        :pipeline-preferred-source="pipelinePreferredSource"
        :is-large-document-mode="isLargeDocumentMode"
        :large-document-hint="largeDocumentHint"
        :processing-status-items="processingStatusItems"
        :pipeline-fanout-loading="pipelineFanoutLoading"
        :pipeline-fanout-error="pipelineFanoutError"
        :pipeline-fanout-items="pipelineFanoutItems"
        :timeline-status-filter="timelineStatusFilter"
        :timeline-query-filter="timelineQueryFilter"
        :task-runs-loading="taskRunsLoading"
        :task-runs-error="taskRunsError || ''"
        :task-runs="taskRuns as never"
        :doc-cleanup-clear-first="docCleanupClearFirst"
        :doc-ops-message="docOpsMessage"
        :doc-ops-status="docOpsStatus"
        :operation-actions="operationActions as never"
        :to-title="toTitle"
        :processing-badge-class="processingBadgeClass"
        :processing-state-label="processingStateLabel"
        :fanout-status-class="fanoutStatusClass"
        :to-relative-time="toRelativeTime"
        :to-date-time="toDateTime"
        :checkpoint-label="checkpointLabelFromUnknown"
        :embedding-telemetry-label="embeddingTelemetryLabelFromUnknown"
        :compact-error-message="compactErrorMessage"
        @continue-pipeline="runContinuePipeline"
        @open-queue="router.push('/queue')"
        @open-logs="router.push('/logs')"
        @reload-fanout="reloadPipelineFanout"
        @update:timeline-status-filter="timelineStatusFilter = $event"
        @update:timeline-query-filter="timelineQueryFilter = $event"
        @refresh-task-runs="refreshTaskRuns"
        @retry-task-run="retryTaskRun($event as TimelineTaskRun)"
        @copy-run-error="copyRunError"
        @update:doc-cleanup-clear-first="docCleanupClearFirst = $event"
        @run-doc-cleanup="runDocCleanup"
        @enqueue-doc-task="enqueueDocTask($event as OperationAction)"
        @open-reset-confirm="openResetConfirm"
      />

      </div>
      <PdfViewer
        :class="
          splitActive
            ? 'min-w-0 xl:sticky xl:top-4 xl:max-h-[calc(100vh-2rem)] xl:overflow-auto'
            : ''
        "
        data-testid="detail-pdf"
        :pdf-url="pdfUrl"
        v-model:page="pdfPage"
        :highlights="pdfHighlights"
        @update:page="onPdfPageChange"
      />
      </div>

      <ConfirmDialog
        :open="resetConfirmOpen"
        title="Reset document and reprocess?"
        message="This deletes embeddings, suggestions and OCR layers for this document, syncs metadata and content from Paperless, and queues processing again."
        confirm-label="Reset + Reprocess"
        @confirm="confirmResetAndReprocessDoc"
        @cancel="resetConfirmOpen = false"
      />
      <ConfirmDialog
        :open="writebackConfirmOpen"
        title="Write changes to Paperless?"
        message="This updates metadata and AI summary note in Paperless immediately for this document."
        confirm-label="Write now"
        cancel-label="Cancel"
        @confirm="confirmWritebackNow"
        @cancel="closeWritebackConfirm"
      />
      <WritebackConflictModal
        :open="writebackConflictOpen"
        :running="writebackRunning"
        :conflicts="writebackConflicts"
        :resolutions="writebackResolutions"
        @cancel="cancelWritebackConflict"
        @apply="applyWritebackConflictResolutions"
        @set-resolution="setConflictResolution"
      />
      <ConfirmDialog
        :open="writebackErrorOpen"
        title="Writeback failed"
        :message="writebackErrorMessage || 'Unknown error'"
        confirm-label="Close"
        cancel-label="Close"
        @confirm="closeWritebackError"
        @cancel="closeWritebackError"
      />

    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import DocumentDetailHeader from '../components/DocumentDetailHeader.vue'
import DocumentMetadataSection from '../components/DocumentMetadataSection.vue'
import DocumentTextQualitySection from '../components/DocumentTextQualitySection.vue'
import DocumentSuggestionsSection from '../components/DocumentSuggestionsSection.vue'
import type { SuggestionApplyItem } from '../utils/suggestionSelection'
import DocumentChatSection from '../components/DocumentChatSection.vue'
import DocumentSimilarSection from '../components/DocumentSimilarSection.vue'
import DocumentPagesSection from '../components/DocumentPagesSection.vue'
import DocumentOperationsSection from '../components/DocumentOperationsSection.vue'
import WritebackConflictModal from '../components/WritebackConflictModal.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import { useToastStore } from '../stores/toastStore'
import { useDocumentPipeline } from '../composables/useDocumentPipeline'
import { useDocumentOperations } from '../composables/useDocumentOperations'
import { useDocumentDetailData } from '../composables/useDocumentDetailData'
import { useDocumentSimilarity } from '../composables/useDocumentSimilarity'
import { useAutoRefresh } from '../composables/useAutoRefresh'
import { useDocumentWriteback } from '../composables/useDocumentWriteback'
import { useTextCandidates } from '../composables/useTextCandidates'
import { useReviewQueue } from '../composables/useReviewQueue'
import { useDocumentReview } from '../composables/useDocumentReview'
import { usePaperlessBaseUrl } from '../composables/usePaperlessBaseUrl'
import { useDocumentTaskRuns } from '../composables/useDocumentTaskRuns'
import { useDocumentSuggestionsApply } from '../composables/useDocumentSuggestionsApply'
import {
  detailTabs,
  useDocumentDetailRouteState,
} from '../composables/useDocumentDetailRouteState'
import {
  useDocumentDetailOperations,
  type OperationAction,
  type TimelineTaskRun,
} from '../composables/useDocumentDetailOperations'
import {
  fanoutStatusClass,
  processingBadgeClass,
  processingStateLabel,
  useDocumentProcessingState,
} from '../composables/useDocumentProcessingState'
import { formatDateTime, formatRelativeTime } from '../utils/dateTime'
import { formatCheckpointLabel } from '../utils/taskRunCheckpoint'
import {
  compactErrorMessage,
  embeddingTelemetryLabel,
  errorMessage,
  formatDocDate,
  toDateTime,
  toTitle,
} from '../utils/documentDetail'

// pdf.js is by far the largest part of this page; the metadata does not have to wait for it.
const PdfViewer = defineAsyncComponent(() =>
  import('../components/PdfViewer.vue').then((module) => module.default),
)

const route = useRoute()
const router = useRouter()
const docId = computed(() => Number(route.params.id))
const hasValidDocId = computed(() => Number.isFinite(docId.value) && docId.value > 0)
const {
  activeTab,
  pdfPage,
  pdfHighlights,
  returnToDocumentsPath,
  syncPdfFromQuery,
  syncTabFromQuery,
  syncTabToQuery,
  onPdfPageChange,
} = useDocumentDetailRouteState(route, router)

const toastStore = useToastStore()
const { paperlessBaseUrl } = usePaperlessBaseUrl()
const {
  document,
  loading,
  tags,
  correspondents,
  docTypes,
  pageTexts,
  pageTextsVisionProgress,
  pageTextsError,
  contentQuality,
  contentQualityError,
  ocrScores,
  ocrScoresLoading,
  ocrScoresError,
  ocrComparison,
  suggestions,
  suggestionsLoading,
  suggestionsError,
  suggestionVariants,
  suggestionVariantLoading,
  suggestionVariantError,
  suggestionVariantWait,
  loadDocument,
  loadMeta,
  loadPageTexts,
  loadContentQuality,
  loadOcrScores,
  loadSuggestions,
  refreshSuggestions: refreshSuggestionsForSource,
  suggestField,
  applyVariant,
  applyToDocument: applySuggestionToDocument,
} = useDocumentDetailData()
const {
  similarMatches,
  duplicateMatches,
  loading: similarLoading,
  error: similarError,
  reset: resetSimilarity,
  loadSimilarity,
  hiddenReviewed,
} = useDocumentSimilarity(() => docId.value)
const similarMinScore = ref(0.5)
const duplicateThreshold = ref(0.92)
const HIDE_REVIEWED_STORAGE_KEY = 'similar_hide_reviewed'
const readHideReviewed = () => {
  try {
    return window.localStorage.getItem(HIDE_REVIEWED_STORAGE_KEY) !== '0'
  } catch {
    return true
  }
}
const hideReviewed = ref(readHideReviewed())
watch(hideReviewed, (value) => {
  try {
    window.localStorage.setItem(HIDE_REVIEWED_STORAGE_KEY, value ? '1' : '0')
  } catch {
    // per-viewer convenience only
  }
})
const {
  pipelineStatus,
  pipelineStatusLoading,
  pipelineStatusError,
  pipelineFanout,
  pipelineFanoutLoading,
  pipelineFanoutError,
  refreshPipelineStatus,
  refreshPipelineFanout,
  continuePipeline: continuePipelineRequest,
  continuePipelineLoading,
} = useDocumentPipeline(docId)
const {
  loading: docOpsLoading,
  enqueueTask: enqueueDocumentTaskNow,
  cleanup: cleanupDocumentTexts,
  resetAndReprocess: resetAndReprocessNow,
} = useDocumentOperations(docId)
const timelineStatusFilter = ref('')
const timelineQueryFilter = ref('')
const {
  taskRuns,
  taskRunsLoading,
  taskRunsError,
  refreshTaskRuns,
} = useDocumentTaskRuns(() => docId.value, {
  status: timelineStatusFilter,
  query: timelineQueryFilter,
})

const apiBaseUrl = import.meta.env.VITE_API_BASE_URL || '/api'
const pdfUrl = computed(() => `${apiBaseUrl}/documents/${docId.value}/pdf`)
const tabs = detailTabs

// Wide screens can show the PDF next to the suggestions; the choice is remembered.
const SPLIT_VIEW_KEY = 'document_detail_split_view'
const readSplitView = () => {
  try {
    return window.localStorage.getItem(SPLIT_VIEW_KEY) !== '0'
  } catch {
    return true
  }
}
const splitView = ref(readSplitView())
watch(splitView, (value) => {
  try {
    window.localStorage.setItem(SPLIT_VIEW_KEY, value ? '1' : '0')
  } catch {
    // storage may be unavailable; the choice then only lasts for this page view
  }
})
const splitActive = computed(() => splitView.value && activeTab.value === 'suggestions')
const reloadingAll = ref(false)
const paperlessUrl = computed(() =>
  paperlessBaseUrl.value && document.value
    ? `${paperlessBaseUrl.value.replace(/\/$/, '')}/documents/${document.value.id}`
    : '',
)

const aggregatedText = computed(() => {
  if (!pageTexts.value.length) return document.value?.content || ''
  return pageTexts.value.map((page) => page.text).join('\n\n')
})

const suggestFieldAction = async (
  source: 'paperless_ocr' | 'vision_ocr' | 'similar_docs',
  field: string,
  guidance?: {
    focus_text?: string
    hint?: string
    text_source?: 'paperless_ocr' | 'vision_ocr'
    pages?: string
  },
) => {
  if (source === 'similar_docs') return
  await suggestField(docId.value, source, field, guidance)
}

// Texts the reviewer can mark a passage in (the same text the model works with).
const guidanceTextSources = computed(() => {
  const labels: Record<string, string> = { paperless_ocr: 'Paperless OCR', vision_ocr: 'Vision OCR' }
  const bySource = new Map<string, string[]>()
  for (const page of pageTexts.value) {
    const key = String(page.source || '')
    if (!key || !page.text) continue
    bySource.set(key, [...(bySource.get(key) ?? []), page.text])
  }
  const sources = [...bySource.entries()].map(([key, texts]) => ({
    key,
    label: labels[key] ?? key,
    text: texts.join('\n\n'),
  }))
  if (!sources.length && document.value?.content) {
    sources.push({ key: 'content', label: 'Document text', text: document.value.content })
  }
  return sources
})

const currentNotePreview = computed(() =>
  (document.value?.notes || [])
    .map((note) => note.note)
    .filter(Boolean)
    .join(' ')
    .trim(),
)

const currentTagNames = computed(() =>
  (document.value?.tags || [])
    .map((tagId) => tags.value.find((tag) => tag.id === tagId)?.name ?? tagId)
    .join(', '),
)

const currentTagList = computed(() => [
  ...(document.value?.tags || []).map((tagId) =>
    String(tags.value.find((tag) => tag.id === tagId)?.name ?? tagId),
  ),
  ...(document.value?.pending_tag_names || []),
])

const currentCorrespondentName = computed(() => {
  if (!document.value) return ''
  const value =
    document.value.correspondent_name ??
    correspondents.value.find((c) => c.id === document.value?.correspondent)?.name ??
    document.value.correspondent ??
    ''
  return String(value)
})

const currentValues = computed(() => ({
  title: document.value?.title || '',
  date: formatDocDate(document.value?.document_date || document.value?.created) || '',
  correspondent: currentCorrespondentName.value || '',
  tags: currentTagNames.value || '',
  note: currentNotePreview.value || '',
}))
const canMarkReviewed = computed(
  () =>
    Boolean(document.value) &&
    !document.value?.local_overrides &&
    String(document.value?.review_status || '').toLowerCase() !== 'reviewed',
)
const { reviewMarking, markReviewed } = useDocumentReview(docId)

const rows = computed(() => {
  if (!document.value) return []
  const notes = (document.value.notes || []).map((n) => n.note).join(' ')
  const tagNames = (document.value.tags || [])
    .map((tagId) => tags.value.find((t) => t.id === tagId)?.name ?? tagId)
    .join(', ')
  const pendingTagNames = (document.value.pending_tag_names || []).join(', ')
  const correspondentName =
    document.value.correspondent_name ??
    correspondents.value.find((c) => c.id === document.value?.correspondent)?.name ??
    document.value.correspondent
  const docTypeName =
    document.value.document_type_name ??
    docTypes.value.find((d) => d.id === document.value?.document_type)?.name ??
    document.value.document_type
  const createdLabel = formatDateTime(document.value.created) || '-'
  const modifiedLabel = formatDateTime(document.value.modified) || '-'
  return [
    { label: 'Title', value: document.value.title },
    { label: 'Issue date', value: formatDocDate(document.value.document_date || document.value.created) },
    { label: 'Correspondent', value: correspondentName },
    { label: 'Document type', value: docTypeName },
    { label: 'Tags', value: tagNames, pendingValue: pendingTagNames || null },
    {
      label: 'Original filename',
      value: document.value.original_file_name,
      className: 'md:col-span-2',
    },
    {
      label: 'Timestamps',
      value: `Created: ${createdLabel}\nModified: ${modifiedLabel}`,
    },
    { label: 'Notes', value: notes },
  ]
})

const headerMetaLine = computed(() => {
  const modifiedAt = formatDateTime(document.value?.modified)
  const reviewStatus = toTitle(document.value?.review_status || '')
  const reviewedAt = formatDateTime(document.value?.reviewed_at)
  const reviewPart = reviewedAt ? `${reviewStatus} (${reviewedAt})` : reviewStatus
  return `Document ID: ${docId.value}, Modified: ${modifiedAt || '-'}, ${reviewPart || 'Unknown'}`
})

const { position, hasQueue, hasNext, hasPrev, autoAdvance, goPrev, goNext, advanceAfterReview } =
  useReviewQueue(docId, route, router)

const advanceIfReviewed = async () => {
  if (String(document.value?.review_status || '').toLowerCase() !== 'reviewed') return
  await advanceAfterReview()
}

const navigateBackToDocuments = async () => {
  await router.push(returnToDocumentsPath.value)
}

const openSimilarDoc = async (docId: number) => {
  if (!Number.isFinite(docId) || docId <= 0) return
  const returnTo = encodeURIComponent(returnToDocumentsPath.value)
  await router.push(`/documents/${docId}?return_to=${returnTo}`)
}

const markReviewedAction = async () => {
  if (!canMarkReviewed.value || reviewMarking.value) return
  try {
    const result = await markReviewed()
    if (result.status === 'missing') {
      toastStore.push('Document not found locally.', 'warning', 'Review', 2200)
      return
    }
    await load()
    toastStore.push('Document marked as reviewed.', 'success', 'Review', 1800)
    await advanceIfReviewed()
  } catch (err: unknown) {
    toastStore.push(errorMessage(err, 'Failed to mark document reviewed'), 'danger', 'Review', 2800)
  }
}

const toRelativeTime = (value?: string | null) => {
  return formatRelativeTime(value)
}

function checkpointLabel(checkpoint?: Record<string, unknown> | null) {
  return formatCheckpointLabel(checkpoint, '-')
}

const checkpointLabelFromUnknown = (value?: unknown) =>
  checkpointLabel(value && typeof value === 'object' ? (value as Record<string, unknown>) : null)

const embeddingTelemetryLabelFromUnknown = (value?: unknown) =>
  embeddingTelemetryLabel(
    value && typeof value === 'object' ? (value as Record<string, unknown>) : null,
  )

const copyRunError = async (message?: string | null) => {
  const text = String(message || '').trim()
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    toastStore.push('Error copied to clipboard.', 'success', 'Processing timeline', 1800)
  } catch {
    toastStore.push('Failed to copy error message.', 'danger', 'Processing timeline', 2400)
  }
}

const load = async () => {
  if (!hasValidDocId.value) return
  await loadDocument(docId.value)
}

const loadMetaForDoc = async () => {
  await loadMeta()
}

const loadPageTextsForDoc = async (priority = false) => {
  if (!hasValidDocId.value) return
  await loadPageTexts(docId.value, priority)
}

const loadContentQualityForDoc = async (priority = false) => {
  if (!hasValidDocId.value) return
  const id = docId.value
  await Promise.all([loadContentQuality(id, priority), loadOcrScores(id, priority)])
}

const loadSuggestionsForDoc = async () => {
  if (!hasValidDocId.value) return
  await loadSuggestions(docId.value)
}

const {
  applyVariantOnly,
  applyVariantToDocument,
  applyToDocument,
  applySelected,
} = useDocumentSuggestionsApply({
  docId: () => docId.value,
  suggestions,
  pageTexts,
  contentQuality,
  suggestionsError,
  applyVariant,
  applySuggestionToDocument,
  loadDocument: load,
  loadSuggestionsForDoc,
  loadPageTextsForDoc,
  loadContentQualityForDoc,
  toErrorMessage: errorMessage,
})

const suggestionsApplying = ref(false)

// Reloading the document that is already shown (e.g. after a preset or a single apply) must not
// unmount the detail view: that would drop the ticked suggestions and the guidance inputs. Only the
// first load and switching to another document show the placeholder.
const showLoading = computed(() => loading.value && document.value?.id !== docId.value)

const { candidates: textCandidates, load: loadTextCandidates, reset: resetTextCandidates } =
  useTextCandidates()

watch(
  [() => docId.value, activeTab],
  ([id, tab], [previousId]) => {
    // One watcher: a reset in a second watcher would invalidate the load started here.
    if (id !== previousId) resetTextCandidates()
    if (tab !== 'suggestions' || !Number.isFinite(id) || id <= 0) return
    void loadTextCandidates(id)
  },
  { immediate: true },
)

const applySelectedAction = async (items: SuggestionApplyItem[]) => {
  if (suggestionsApplying.value || !items.length) return
  suggestionsApplying.value = true
  try {
    const { applied, failed } = await applySelected(items)
    if (failed.length) {
      toastStore.push(
        `Applied ${applied.length}, failed: ${failed.map((f) => f.field).join(', ')}`,
        'warning',
        'Suggestions',
        3200,
      )
    } else {
      toastStore.push(
        `Applied: ${applied.join(', ')}. Saved locally, use "Write back" to send it to Paperless.`,
        'success',
        'Suggestions',
        3200,
      )
    }
  } finally {
    suggestionsApplying.value = false
  }
}

const FIELD_LABELS: Record<string, string> = {
  title: 'title',
  date: 'issue date',
  correspondent: 'correspondent',
  tags: 'tags',
  note: 'summary',
}

// Single applies (presets, "Use" on a variant) used to give no confirmation at all.
const applyToDocumentAction = async (source: string, field: string, value: unknown) => {
  suggestionsError.value = ''
  await applyToDocument(source, field, value)
  if (suggestionsError.value) return // shown inline in the suggestions section
  toastStore.push(
    `Applied ${FIELD_LABELS[field] ?? field}. Saved locally, use "Write back" to send it to Paperless.`,
    'success',
    'Suggestions',
    3200,
  )
}

const applyVariantAction = async (
  source: 'paperless_ocr' | 'vision_ocr' | 'similar_docs',
  field: string,
  value: unknown,
) => {
  if (source === 'similar_docs') return
  await applyVariantOnly(source, field, value)
}

const applyVariantToDocumentAction = async (
  source: 'paperless_ocr' | 'vision_ocr' | 'similar_docs',
  field: string,
  value: unknown,
) => {
  if (source === 'similar_docs') return
  await applyVariantToDocument(source, field, value)
}

const loadPipelineStatus = async () => {
  if (!hasValidDocId.value) return
  await refreshPipelineStatus()
}

const loadPipelineFanout = async () => {
  if (!hasValidDocId.value) return
  await refreshPipelineFanout()
}

const reloadPipelineFanout = async () => {
  await loadPipelineFanout()
}

const {
  docOpsMessage,
  docOpsStatus,
  docCleanupClearFirst,
  resetConfirmOpen,
  continueQueuedWaiting,
  continueQueuedExpireAt,
  operationActions,
  enqueueDocTask,
  retryTaskRun,
  runDocCleanup,
  runContinuePipeline,
  openResetConfirm,
  confirmResetAndReprocessDoc,
} = useDocumentDetailOperations({
  docId: () => docId.value,
  enqueueDocumentTaskNow,
  cleanupDocumentTexts,
  continuePipelineRequest,
  resetAndReprocessNow,
  load,
  refreshTaskRuns,
  loadPipelineStatus,
  refreshPipelineFanout,
  toErrorMessage: errorMessage,
})
const {
  processingStatusItems,
  processingRequiredCount,
  processingDoneCount,
  pipelineFanoutItems,
  activeRun,
  hasActiveTaskRuns,
  activeRunLabel,
  shouldAutoRefreshTimeline,
  pipelinePreferredSource,
  isLargeDocumentMode,
  largeDocumentHint,
} = useDocumentProcessingState(
  {
    pipelineStatus,
    pipelineFanout,
    taskRuns,
    continueQueuedWaiting,
  },
  checkpointLabel,
)

const reloadAll = async () => {
  if (!hasValidDocId.value) {
    toastStore.push('Invalid document ID.', 'warning', 'Document')
    return
  }
  reloadingAll.value = true
  try {
    resetSimilarity()
    // The document comes first (it resets the parts below), the rest is independent.
    await load()
    await Promise.allSettled([
      loadMetaForDoc(),
      loadContentQualityForDoc(),
      loadPageTextsForDoc(),
      loadSuggestionsForDoc(),
      loadPipelineStatus(),
      loadPipelineFanout(),
    ])
  } finally {
    reloadingAll.value = false
  }
}

const {
  writebackRunning,
  writebackConfirmOpen,
  writebackConflictOpen,
  writebackConflicts,
  writebackResolutions,
  writebackErrorOpen,
  writebackErrorMessage,
  canWriteback,
  writebackButtonTitle,
  writebackButtonLabel,
  openWritebackConfirm,
  closeWritebackConfirm,
  confirmWritebackNow,
  cancelWritebackConflict,
  applyWritebackConflictResolutions,
  setConflictResolution,
  closeWritebackError,
} = useDocumentWriteback({
  docId: () => docId.value,
  document,
  reloadAll: async () => {
    await reloadAll()
    await advanceIfReviewed()
  },
  toErrorMessage: errorMessage,
  pushToast: (message, level, title, timeoutMs) =>
    toastStore.push(message, level, title, timeoutMs),
})

const refreshSuggestionsAction = async (source: 'paperless_ocr' | 'vision_ocr' | 'similar_docs') => {
  if (source === 'similar_docs') {
    await loadSuggestionsForDoc()
    return
  }
  await refreshSuggestionsForSource(docId.value, source)
}

useAutoRefresh({
  enabled: shouldAutoRefreshTimeline,
  intervalMs: 5000,
  onTick: async () => {
    if (continueQueuedWaiting.value && continueQueuedExpireAt.value > 0 && Date.now() >= continueQueuedExpireAt.value) {
      continueQueuedWaiting.value = false
      continueQueuedExpireAt.value = 0
    }
    await refreshTaskRuns()
    await loadPipelineStatus()
    await refreshPipelineFanout()
  },
})

watch(
  activeRun,
  (run) => {
    if (run && continueQueuedWaiting.value) {
      continueQueuedWaiting.value = false
      continueQueuedExpireAt.value = 0
    }
  },
)

onMounted(async () => {
  syncTabFromQuery()
  syncPdfFromQuery()
  await reloadAll()
})

watch(
  () => route.query,
  () => {
    syncTabFromQuery()
    syncPdfFromQuery()
  },
)

watch(
  () => route.params.id,
  async (next, prev) => {
    if (String(next) === String(prev)) return
    resetSimilarity()
    await reloadAll()
  },
)

watch(
  activeTab,
  async (tab) => {
    await syncTabToQuery()
    if (tab === 'similar') {
      await loadSimilarity({
        similarMinScore: similarMinScore.value,
        duplicateThreshold: duplicateThreshold.value,
        excludeReviewed: hideReviewed.value,
      })
    }
  },
)

let similarityReloadTimer: ReturnType<typeof setTimeout> | null = null
watch([similarMinScore, duplicateThreshold, hideReviewed, activeTab], ([minScore, dupThreshold, hide, tab]) => {
  if (tab !== 'similar') return
  if (similarityReloadTimer) {
    clearTimeout(similarityReloadTimer)
  }
  similarityReloadTimer = setTimeout(() => {
    loadSimilarity({
      similarMinScore: minScore,
      duplicateThreshold: dupThreshold,
      excludeReviewed: hide,
    })
  }, 250)
})
onBeforeUnmount(() => {
  if (similarityReloadTimer) {
    clearTimeout(similarityReloadTimer)
    similarityReloadTimer = null
  }
})

</script>
