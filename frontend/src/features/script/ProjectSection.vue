<script setup lang="ts">
import { computed } from 'vue'
import {
  FolderOpenOutlined,
  InboxOutlined,
  ReloadOutlined,
  WarningOutlined,
} from '@ant-design/icons-vue'
import { SectionCard } from '@auto-mas/ui'
import ConfigField from './ConfigField.vue'
import EnvPanel from './EnvPanel.vue'
import FieldLabel from './FieldLabel.vue'
import FollowSourceStatus from './FollowSourceStatus.vue'
import { SOURCE_HINT_KEY } from './flavor'
import { resolveMaaFWProjectName } from './maafwProjectName'
import type { ScriptPage } from './useScriptPage'

const { page } = defineProps<{ page: ScriptPage }>()
const {
  panel,
  t,
  run,
  disabled,
  save,
  changed,
  storedText,
  loading,
  embedded,
  preview,
  previewError,
  directoryLocked,
  project,
  update,
  rebuildEnv,
} = page
const { importing, percent, message: importMessage, error: importError, pick, downloadMaaSP } = project

/** 读项目、导入、更新期间不能换目录、改跟随方式或同步 */
const directoryBusy = computed(
  () => disabled.value || loading.value || importing.value || update.applying.value
)
const envDisabled = computed(
  () => disabled.value || importing.value || update.applying.value || !preview.value
)

// 副本建好后框里显示副本路径而不是来源目录：运行、更新都在那里
const shownPath = computed(() =>
  directoryLocked.value ? embedded.value?.copyPath : storedText('Info', 'Path')
)
// 还没导入时只留下面那张引导卡：选目录的按钮、进度和失败原因都在卡里，目录字段不再重复
const guideShown = computed(() => !preview.value && !loading.value && !directoryLocked.value)

const subtitle = computed(() =>
  [preview.value?.project.version, preview.value?.project.description]
    .map(value => value?.trim())
    .filter(Boolean)
    .join(' · ')
)
const stats = computed(() => {
  if (!preview.value) return ''
  const { tasks, presets, controllers, resources } = preview.value
  return [
    `${t('statTasks')} ${tasks.length}`,
    `${t('statPresets')} ${presets.length}`,
    `${t('statControllers')} ${controllers.length}`,
    `${t('statResources')} ${resources.length}`,
  ].join(' · ')
})

const sourceForm = computed(() => embedded.value?.sourceForm === true)
const followSource = computed(
  () => sourceForm.value || panel.values.value.Embedded?.FollowSource === true
)
</script>

<template>
  <SectionCard variant="plain" :title="t('project')">
    <a-form layout="vertical">
      <a-row :gutter="24">
        <a-col :xs="24" :md="guideShown ? 24 : 8">
          <ConfigField
            :panel="panel"
            group="Info"
            field="Name"
            :placeholder="t('enterScriptName')"
          />
        </a-col>
        <a-col v-if="!guideShown" :xs="24" :md="16">
          <a-form-item>
            <template #label>
              <FieldLabel
                :text="t('projectPath')"
                :hint="t(directoryLocked ? 'maafwDirectoryLockedHint' : SOURCE_HINT_KEY)"
              />
            </template>
            <a-input-group compact class="maafw-path-group">
              <a-input :value="shownPath" size="large" readonly />
              <a-tooltip :title="directoryLocked ? t('maafwDirectoryLockedHint') : ''">
                <a-button
                  size="large"
                  class="maafw-path-btn"
                  :disabled="directoryLocked || directoryBusy"
                  @click="pick"
                >
                  <template #icon><FolderOpenOutlined /></template>
                  {{ t('importProject') }}
                </a-button>
              </a-tooltip>
            </a-input-group>
            <div v-if="importing" class="maafw-import-progress">
              <a-progress :percent="percent" status="active" size="small" />
              <span>{{ importMessage }}</span>
            </div>
            <div v-else-if="importError" class="maafw-import-error">{{ importError }}</div>
          </a-form-item>
        </a-col>
      </a-row>
    </a-form>

    <!-- 源码形态的项目必然跟随来源目录，状态行紧跟在目录字段下面 -->
    <FollowSourceStatus
      v-if="directoryLocked && sourceForm"
      class="maafw-follow-top"
      :page="page"
      :disabled="directoryBusy"
    />

    <div v-if="preview" class="maafw-project-body">
      <div class="maafw-project-head">
        <div class="maafw-project-title-row">
          <span class="maafw-project-title">
            {{ resolveMaaFWProjectName(preview.project) || preview.project.name }}
          </span>
          <span v-if="subtitle" class="maafw-project-subtitle">{{ subtitle }}</span>
        </div>
        <span class="maafw-project-stats">{{ stats }}</span>
      </div>
      <EnvPanel :page="page" :disabled="envDisabled" />
    </div>
    <a-spin v-else-if="loading" :tip="t('readingInterfaceJson')">
      <a-alert
        type="info"
        show-icon
        :message="t('loadingMfwInterface')"
        :description="t('readingControllersResourcesTasks')"
      />
    </a-spin>
    <!-- 已导入却没读到：项目还在，只是这次没读出来。不给选目录，免得把副本换成别的项目 -->
    <div v-else-if="directoryLocked" class="maafw-guide-card">
      <WarningOutlined class="maafw-guide-icon maafw-guide-icon--warning" aria-hidden="true" />
      <h4>{{ t('maafwPreviewFailed') }}</h4>
      <p v-if="previewError" class="maafw-guide-error">{{ previewError }}</p>
      <a-button type="primary" :disabled="directoryBusy" @click="rebuildEnv">
        <template #icon><ReloadOutlined /></template>
        {{ t('envRetry') }}
      </a-button>
    </div>
    <div v-else class="maafw-guide-card">
      <InboxOutlined class="maafw-guide-icon" aria-hidden="true" />
      <h4>{{ t('pickMfwProject') }}</h4>
      <p>{{ t('pickProjectDirectoryContaining') }}</p>
      <div v-if="importing" class="maafw-import-progress maafw-import-progress--guide">
        <a-progress :percent="percent" status="active" size="small" />
        <span>{{ importMessage }}</span>
      </div>
      <template v-else>
        <a-button type="primary" :disabled="directoryBusy" @click="pick">
          <template #icon><FolderOpenOutlined /></template>
          {{ t('importProject') }}
        </a-button>
        <a-button :disabled="directoryBusy" @click="downloadMaaSP">
          {{ t('downloadMaaSP') }}
        </a-button>
        <p v-if="importError || previewError" class="maafw-guide-error">
          {{ importError || previewError }}
        </p>
      </template>
    </div>

    <div v-if="directoryLocked" class="maafw-follow">
      <div class="maafw-follow-head">
        <a-switch
          size="small"
          :checked="followSource"
          :aria-label="t('FollowSource')"
          :disabled="sourceForm || directoryBusy"
          @change="
            (checked: boolean) => run(() => save(changed('Embedded', 'FollowSource', checked)))
          "
        />
        <FieldLabel
          :text="t('FollowSource')"
          :hint="t(sourceForm ? 'maafwSourceFormHint' : 'maafwFollowSourceHint')"
        />
      </div>
      <FollowSourceStatus v-if="followSource && !sourceForm" :page="page" :disabled="directoryBusy" />
    </div>
  </SectionCard>
</template>

<style scoped>
.maafw-import-progress {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 8px;
  font-size: 13px;
  color: var(--ant-color-text-secondary);
  white-space: nowrap;
}

.maafw-import-progress :deep(.ant-progress) {
  flex: 1;
  margin: 0;
}

.maafw-import-progress--guide {
  width: 100%;
}

.maafw-import-error {
  margin-top: 8px;
  font-size: 13px;
  line-height: 1.5;
  color: var(--ant-color-error);
  overflow-wrap: anywhere;
}

/* 左边项目名与一行计数，右边运行环境；窄屏上下排 */
.maafw-project-body {
  display: grid;
  grid-template-columns: minmax(300px, 2fr) 3fr;
  gap: 12px;
  align-items: start;
  margin-top: 8px;
}

.maafw-guide-icon--warning {
  color: var(--ant-color-warning);
}

.maafw-guide-card .maafw-guide-error {
  color: var(--ant-color-error);
  overflow-wrap: anywhere;
}

/* 开发者开关在本节最后，与上面的概览 / 运行环境隔开一点 */
.maafw-follow {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 16px;
}

.maafw-follow-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

/* 收掉表单项的下距，与目录字段贴近 */
.maafw-follow-top {
  margin: -8px 0 16px;
}

@media (max-width: 768px) {
  .maafw-project-body {
    grid-template-columns: 1fr;
  }
}
</style>
