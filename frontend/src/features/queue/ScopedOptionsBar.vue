<script setup lang="ts">
import { computed, nextTick, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { DesktopOutlined, CodeSandboxOutlined, SettingOutlined } from '@ant-design/icons-vue'
import { AppModal } from '@auto-mas/ui'
import { selectPopup } from '../../shared/popup'
import { useOperationFeedback } from '../../shared/operationFeedback'
import { panelTranslator } from '../../shared/translatePanel'
import type {
  MaaFWControllerInfo,
  MaaFWInterfacePreviewData,
  MaaFWResourceInfo,
  MaaFWTaskSnapshot,
} from '../../shared/types'
import { collectOptionClosure } from './maafwGlobalOptions'
import { describeValue } from './maafwTaskChanges'
import { isMaaFWOptionActiveFor, findMaaFWCheckboxCountViolations } from './maafwOptionValues'
import { provideOptionDrafts } from './optionDrafts'
import { useMaaFWAssets } from './queuePanel'
import type { Candidates, Scope, Values } from './scopedOptions'
import TaskOptions from './TaskOptions.vue'

const props = defineProps<{
  preview: MaaFWInterfacePreviewData
  resource?: MaaFWResourceInfo
  controller?: MaaFWControllerInfo
  snapshot: MaaFWTaskSnapshot
  conflicts: Candidates
  taskLabel: (id: string) => string
  save: (next: MaaFWTaskSnapshot) => Promise<void>
}>()
const { panel } = useMaaFWAssets()
const t = panelTranslator(panel)
const { disabled, working, run } = useOperationFeedback()
// 弹窗内的失焦提交只写草稿。独立登记，离页时不把取消的输入冲进账号快照。
const editors = provideOptionDrafts()
const scope = ref<Scope>()
const draft = shallowRef<Values>({})
const submitting = ref(false)
const changed = ref(false)
const unregister = panel.registerBeforeLeave?.(async ({ confirm }) => {
  if (!scope.value) return true
  if (submitting.value) return false
  if (!changed.value) return true
  return (await confirm({
    title: t('unsavedTitle'),
    message: t('unsavedMessage'),
    confirmText: t('leavePage'),
    cancelText: t('keepEditing'),
    danger: true,
  })).confirmed
})
onScopeDispose(() => unregister?.())
const options = computed(() => new Map(props.preview.options.map(item => [item.name, item])))
const context = computed(() => ({
  controllerName: props.controller?.name ?? '',
  resourceName: props.resource?.name ?? '',
}))
const groups = computed(() => {
  const { controllerName, resourceName } = context.value
  const group = (key: Scope, title: string, names: string[], subtitle: string) => {
    const roots = names.filter(name => {
      const option = options.value.get(name)
      return option && option.type !== 'hotkey' &&
        isMaaFWOptionActiveFor(option, controllerName, resourceName)
    })
    // 旧队列也可能在其他资源包或控制器下留下冲突。无需切换托管即可确认来源。
    const pending = []
    if (key !== 'globalOptions' && props.conflicts.size) {
      const owners = key === 'resourceOptions' ? props.preview.resources : props.preview.controllers
      const keys = collectOptionClosure(options.value, owners.flatMap(item => item.option ?? []))
      for (const entry of props.conflicts) {
        if (keys.has(entry[0]) && !Object.hasOwn(props.snapshot[key] ?? {}, entry[0])) pending.push(entry)
      }
    }
    const invalid = findMaaFWCheckboxCountViolations(
      roots, options.value, props.snapshot[key], context.value
    )
    return { key, title: t(title), roots, subtitle: pending.length ? '' : subtitle, pending, invalid }
  }
  return [
    group('globalOptions', 'globalSettings', props.preview.globalOption, t('maafwGlobalOptionsHint')),
    group('resourceOptions', 'resourceSettings', props.resource?.option ?? [],
      props.resource?.label || resourceName),
    group('controllerOptions', 'controllerSettings', props.controller?.option ?? [],
      props.controller?.label || controllerName),
  ].filter(item => item.roots.length || item.pending.length)
})
const active = computed(() => groups.value.find(group => group.key === scope.value))
const unresolved = computed(() =>
  active.value?.pending.some(([name]) => !Object.hasOwn(draft.value, name))
)
function close() {
  scope.value = undefined
  draft.value = {}
  changed.value = false
}
watch([() => panel.target.configUid, context, () => props.preview], close)

function open(key: Scope) {
  draft.value = { ...props.snapshot[key] }
  scope.value = key
}
async function edit(values: Values) {
  draft.value = values
  changed.value = true
  await nextTick()
}
async function submit() {
  const group = active.value
  if (!group || disabled.value || submitting.value || unresolved.value) return
  submitting.value = true
  try {
    await run(async () => {
      if (!(await editors.flush()) || group.key !== scope.value) return
      const [invalid] = findMaaFWCheckboxCountViolations(
        group.roots, options.value, draft.value, context.value
      )
      if (invalid) throw new Error(t('invalidSharedOption', { name: invalid.label || invalid.name }))
      await props.save({ ...props.snapshot, [group.key]: draft.value })
      close()
    })
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div v-if="groups.length" class="shared-options">
    <a-button
      v-for="group in groups"
      :key="group.key"
      :disabled="disabled || working"
      aria-haspopup="dialog"
      @click="open(group.key)"
    >
      <template #icon>
        <SettingOutlined v-if="group.key === 'globalOptions'" />
        <CodeSandboxOutlined v-else-if="group.key === 'resourceOptions'" />
        <DesktopOutlined v-else />
      </template>
      {{ group.title }}<span v-if="group.pending.length || group.invalid.length"> · {{ t('optionConflict') }}</span>
    </a-button>
    <AppModal
      v-if="active"
      :open="true"
      wrap-class-name="mas-plugin-maafw_adapter"
      :title="active.title"
      :subtitle="[panel.values.value.info?.name, active.subtitle].filter(Boolean).join(' · ')"
      :ok-text="t('queueTemplateSave')"
      :cancel-text="t('cancel')"
      :ok-disabled="disabled || Boolean(unresolved)"
      :submitting="submitting"
      :dirty="changed"
      :mask-closable="false"
      @update:open="!$event && close()"
      @ok="submit"
    >
      <div v-if="active.pending.length" class="option-conflicts">
        <a-alert type="warning" show-icon :message="t('chooseOptionSource')" />
        <label v-for="[name, choices] in active.pending" :key="name">
          {{ options.get(name)?.label || name }}
          <a-select
            v-bind="selectPopup"
            :placeholder="t('pleaseChoose')"
            :disabled="disabled || submitting"
            :options="choices.map(({ id, value }, index) => ({
              label: taskLabel(id) + ' · ' + describeValue(value, options.get(name), t),
              value: index,
            }))"
            @change="(index: number) => edit({ ...draft, [name]: choices[index].value })"
          />
        </label>
      </div>
      <div v-if="!unresolved && active.roots.length" @input="changed = true">
        <TaskOptions
          :names="active.roots"
          :options="preview.options"
          :controller="context.controllerName"
          :resource="context.resourceName"
          :values="draft"
          :save="edit"
        />
      </div>
    </AppModal>
  </div>
</template>

<style scoped>
.shared-options {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.option-conflicts,
.option-conflicts label {
  display: grid;
  gap: 8px;
}
.option-conflicts {
  margin-bottom: 16px;
}
</style>
