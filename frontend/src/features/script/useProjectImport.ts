import type { PluginPanelContext } from '@auto-mas/host'
import type { PanelTranslator } from '../../shared/translatePanel'
import { computed, ref } from 'vue'
import { runJob } from './jobPolling'

interface ImportProgress {
  stage: 'scanning' | 'copying' | 'downloading' | 'extracting'
  percent: number | null
}

/** 选目录即导入；之后跟随来源目录的可以「立即同步」。项目文件换过之后由 `onChanged` 重新读项目。 */
export function useProjectImport(
  panel: PluginPanelContext,
  t: PanelTranslator,
  report: (cause: unknown) => void,
  onChanged: () => Promise<unknown>
) {
  const importing = ref(false)
  const progress = ref<ImportProgress | null>(null)
  // 最近一次失败的原因常驻在卡片或目录字段下面：选错目录时用户最需要它，一闪而过的提示错过就只能盲选
  const error = ref('')

  const percent = computed(() => progress.value?.percent ?? 0)
  const message = computed(() => {
    if (progress.value?.stage === 'scanning') return t('importScanning')
    if (progress.value?.stage === 'copying')
      return t('importCopying', { percent: Math.round(percent.value) })
    if (progress.value?.stage === 'downloading') return t('downloadProject')
    if (progress.value?.stage === 'extracting') return t('extractProject')
    return t('maafwImportingCopy')
  })

  async function run(suffix: string, body: object) {
    if (importing.value) return
    importing.value = true
    progress.value = null
    error.value = ''
    try {
      const result = await runJob<ImportProgress, unknown>(panel, suffix, body, next => {
        progress.value = next
      })
      panel.notify('success', result.message)
      await onChanged()
    } catch (cause) {
      error.value = cause instanceof Error ? cause.message : String(cause)
    } finally {
      importing.value = false
    }
  }

  async function pickProject(catalog_id?: string) {
    try {
      const { path } = await panel.pickPath({ mode: 'folder' })
      if (path) await run('/project', { path, catalog_id })
    } catch (cause) {
      report(cause)
    }
  }

  return { importing, percent, message, error, pick: () => pickProject(), downloadMaaSP: () => pickProject('maasp'), sync: () => run('/sync', {}) }
}

export type ProjectImport = ReturnType<typeof useProjectImport>
