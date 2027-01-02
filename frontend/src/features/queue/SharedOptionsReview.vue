<script setup lang="ts">
import { computed, nextTick, onScopeDispose, ref } from 'vue'
import { AppModal } from '@auto-mas/ui'
import { selectPopup } from '../../shared/popup'
import { useOperationFeedback } from '../../shared/operationFeedback'
import { panelTranslator } from '../../shared/translatePanel'
import type { MaaFWInterfacePreviewData, MaaFWTaskSnapshot } from '../../shared/types'
import { describeValue } from './maafwTaskChanges'
import { collectOptionClosure } from './maafwGlobalOptions'
import { findMaaFWCheckboxCountViolations, isMaaFWOptionActiveFor } from './maafwOptionValues'
import { provideOptionDrafts } from './optionDrafts'
import { useMaaFWAssets } from './queuePanel'
import { applyReview, reviewRows, taskFallbacks, type LegacyOption } from './scopedOptions'
import TaskOptions from './TaskOptions.vue'

const props = defineProps<{
  preview: MaaFWInterfacePreviewData
  items: LegacyOption[]
  snapshot: MaaFWTaskSnapshot
  controller: string
  resource: string
  taskLabel: (id: string) => string
  commit: (next: MaaFWTaskSnapshot) => Promise<void>
}>()
const emit = defineEmits<{ cancel: [] }>()
const { panel } = useMaaFWAssets()
const t = panelTranslator(panel)
const { disabled, run } = useOperationFeedback()
const editors = provideOptionDrafts()
const submitting = ref(false)
const options = computed(() => new Map(props.preview.options.map(o => [o.name, o])))
// 旧值要在所有资源包中查找，但控制器只能继承当前资源包实际提供的选项。
const roots = props.preview.resources.find(item => item.name === props.resource)?.option ?? []
const rows = ref(reviewRows(props.items, props.snapshot, collectOptionClosure(options.value, roots)))
const resourceValues = computed(() => {
  const proposed = applyReview(props.snapshot, rows.value.filter(row => row.scope === 'resourceOptions'))
  return taskFallbacks(proposed ?? props.snapshot, options.value, roots, [])
})
const unregister = panel.registerBeforeLeave?.(async () => false)
onScopeDispose(() => unregister?.())

function sources(row: typeof rows.value[number]) {
  const option = options.value.get(row.name)
  const editable = option && option.type !== 'hotkey' &&
    isMaaFWOptionActiveFor(option, props.controller, props.resource)
  return [
    ...row.choices.map(({ id, value }, index) => ({
      label: props.taskLabel(id) + ' · ' + (describeValue(value, option, t) || t('emptyValue')),
      value: index,
    })),
    { label: t(row.inherit ? 'inheritResource' : 'projectDefault'), value: 'default' },
    ...(editable ? [{ label: t('enterValue'), value: 'custom' }] : []),
  ]
}

async function submit() {
  if (submitting.value || disabled.value) return
  submitting.value = true
  try {
    await run(async () => {
      if (!(await editors.flush())) return
      const next = applyReview(props.snapshot, rows.value)
      if (!next) throw new Error(t('chooseOptionSource'))
      for (const row of rows.value) {
        if (row.selection === 'default') continue
        const [invalid] = findMaaFWCheckboxCountViolations(
          [row.name], options.value, row.scope === 'controllerOptions'
            ? { ...resourceValues.value, ...next.controllerOptions } : next.resourceOptions,
          { controllerName: props.controller, resourceName: props.resource }
        )
        if (invalid) throw new Error(t('invalidSharedOption', { name: invalid.label || invalid.name }))
      }
      await props.commit(next)
    })
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <AppModal
    :open="true"
    wrap-class-name="mas-plugin-maafw_adapter"
    :title="t('reviewShared')"
    :subtitle="String(panel.values.value.info?.name ?? '')"
    :ok-text="t('queueTemplateSave')"
    :cancel-text="t('cancel')"
    :ok-disabled="disabled || rows.some(row => row.selection === undefined)"
    :submitting="submitting"
    :mask-closable="false"
    @update:open="!$event && !submitting && emit('cancel')"
    @ok="submit"
  >
    <div class="shared-review">
      <a-alert type="info" show-icon :message="t('chooseOptionSource')" />
      <div v-for="row in rows" :key="row.scope + ':' + row.name" class="shared-field">
        <label>{{ options.get(row.name)?.label || row.name }} · {{
          t(row.scope === 'resourceOptions' ? 'resourceSettings' : 'controllerSettings')
        }}</label>
        <a-select
          v-bind="selectPopup"
          v-model:value="row.selection"
          :aria-label="(options.get(row.name)?.label || row.name) + ' · ' +
            t(row.scope === 'resourceOptions' ? 'resourceSettings' : 'controllerSettings')"
          :placeholder="t('pleaseChoose')"
          :disabled="disabled || submitting"
          :options="sources(row)"
        />
        <TaskOptions
          v-if="row.selection === 'custom'"
          single-option
          hide-toolbar
          :names="[row.name]"
          :options="preview.options"
          :controller="controller"
          :resource="resource"
          :values="row.custom"
          :fallbacks="row.scope === 'controllerOptions' ? resourceValues : undefined"
          :save="async values => { row.custom = values; await nextTick() }"
        />
      </div>
    </div>
  </AppModal>
</template>

<style scoped>
.shared-review, .shared-field {
  display: grid;
  gap: 16px;
  grid-template-columns: minmax(0, 1fr);
}
.shared-field {
  gap: 6px;
}
</style>
