<script setup lang="ts">
import type { MaaFWShellInstanceItem } from '../../shared/types'
import type { PanelTranslator } from '../../shared/translatePanel'
import { computed } from 'vue'
import { SectionCard } from '@auto-mas/ui'
import { hasShellInstanceHotkeys } from './hotkeyImport'
import { describeShellSources } from './shellInstanceImport'

/** 引导最后一步：外壳里配好的实例，勾选的每一份导入成一个账号 */
const props = defineProps<{
  t: PanelTranslator
  instances: MaaFWShellInstanceItem[]
  disabled: boolean
  working: boolean
}>()
const emit = defineEmits<{ submit: [] }>()
const selected = defineModel<string[]>('selected', { required: true })
const importHotkeys = defineModel<boolean>('importHotkeys', { required: true })

const locked = computed(() => props.disabled || props.working)
const picked = computed(() => new Set(selected.value))
const allPicked = computed(() => props.instances.every(item => picked.value.has(item.id)))
const pickedHasHotkeys = computed(() =>
  props.instances.some(item => picked.value.has(item.id) && hasShellInstanceHotkeys(item))
)

// 按列表顺序给出，账号也按这个顺序建
const pick = (wanted: (item: MaaFWShellInstanceItem) => boolean) => {
  if (!locked.value) selected.value = props.instances.filter(wanted).map(item => item.id)
}
function toggleAll() {
  const all = allPicked.value
  pick(() => !all)
}
const toggle = (id: string) =>
  pick(item => (item.id === id ? !picked.value.has(id) : picked.value.has(item.id)))

// 「N 个任务 · 控制方式 · 资源」，取不到的项不写
const describe = (item: MaaFWShellInstanceItem) =>
  [
    props.t('shellImportTaskCount', { count: item.taskCount ?? 0 }),
    item.controller,
    item.resource,
  ]
    .filter(Boolean)
    .join(' · ')
</script>

<template>
  <SectionCard variant="plain" :title="t('shellImportTitle')">
    <p class="maafw-shell-hint">
      {{
        t('shellImportHint', {
          count: instances.length,
          source: describeShellSources(instances.map(item => item.source)),
        })
      }}
    </p>
    <div class="maafw-shell-list">
      <div class="maafw-shell-head">
        <a-checkbox
          :checked="allPicked"
          :indeterminate="picked.size > 0 && !allPicked"
          :disabled="locked"
          @change="toggleAll"
        >
          {{ t('shellImportSelectAll') }}
        </a-checkbox>
        <span class="maafw-shell-meta">
          {{ t('shellImportSelectedCount', { selected: picked.size, total: instances.length }) }}
        </span>
      </div>
      <div
        v-for="item in instances"
        :key="item.id"
        class="maafw-shell-row"
        :class="{ 'is-unpicked': !picked.has(item.id), 'is-disabled': locked }"
        @click="toggle(item.id)"
      >
        <a-checkbox
          :checked="picked.has(item.id)"
          :disabled="locked"
          @click.stop
          @change="toggle(item.id)"
        />
        <div class="maafw-shell-main">
          <div class="maafw-shell-title">
            <span class="maafw-shell-name">{{ item.name }}</span>
            <a-tag style="margin-inline-end: 0">{{ item.source }}</a-tag>
            <a-tag v-if="item.active" color="green" style="margin-inline-end: 0">
              {{ t('shellImportActive') }}
            </a-tag>
          </div>
          <div class="maafw-shell-meta">{{ describe(item) }}</div>
        </div>
        <div class="maafw-shell-user">
          {{ t('shellImportUserName', { name: item.userName }) }}
        </div>
      </div>
    </div>
    <div class="maafw-shell-actions">
      <a-button :disabled="disabled || !picked.size" :loading="working" @click="emit('submit')">
        {{ t('shellImportButton', { count: picked.size }) }}
      </a-button>
      <a-checkbox v-if="pickedHasHotkeys" v-model:checked="importHotkeys" :disabled="locked">
        {{ t('mfwHotkeyImportToScript') }}
      </a-checkbox>
    </div>
  </SectionCard>
</template>

<style scoped>
.maafw-shell-hint {
  margin: 0 0 12px;
  color: var(--ant-color-text-secondary);
}

.maafw-shell-list {
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  overflow: hidden;
}

.maafw-shell-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 16px;
  background: var(--ant-color-fill-quaternary);
}

.maafw-shell-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  border-top: 1px solid var(--ant-color-border-secondary);
  cursor: pointer;
}

.maafw-shell-row.is-disabled {
  cursor: not-allowed;
}

.is-unpicked .maafw-shell-main,
.is-unpicked .maafw-shell-user {
  opacity: 0.45;
}

.maafw-shell-main {
  flex: 1;
  min-width: 0;
}

.maafw-shell-title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.maafw-shell-name {
  overflow: hidden;
  color: var(--ant-color-text);
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.maafw-shell-meta {
  color: var(--ant-color-text-tertiary);
  font-size: 12px;
}

.maafw-shell-user {
  flex-shrink: 0;
  max-width: 40%;
  overflow: hidden;
  color: var(--ant-color-text-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.maafw-shell-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-top: 12px;
}
</style>
