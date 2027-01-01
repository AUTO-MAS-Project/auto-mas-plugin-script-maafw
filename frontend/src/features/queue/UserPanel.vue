<script setup lang="ts">
import type { PluginPanelContext } from '@auto-mas/host'
import { DEFAULT_DROPDOWN_OVERLAY_STYLE, resolvePluginPopupContainer } from '@auto-mas/controls'
import { dropdownPopup } from '../../shared/popup'
import { provideOperationFeedback } from '../../shared/operationFeedback'
import { panelTranslator } from '../../shared/translatePanel'
import { requestEditor } from '../../shared/requestEditor'
import { useRequireSaved } from '../../shared/requireSaved'
import { computed, h, onMounted, onUnmounted, provide, ref, shallowRef, watch } from 'vue'
import draggable from 'vuedraggable'
import { HistoryOutlined, PlusOutlined } from '@ant-design/icons-vue'
import { NoData, SectionCard } from '@auto-mas/ui'
import {
  isSupportedMaaFWControllerType,
  type MaaFWInterfacePreviewData,
  type MaaFWTaskInfo,
  type MaaFWTaskSnapshot,
} from '../../shared/types'
import SharedOptionsReview from './SharedOptionsReview.vue'
import ScopedOptionsBar from './ScopedOptionsBar.vue'
import {
  keepSharedOptions, splitOptions, taskFallbacks, type LegacyOption,
  type MaskedScopes,
} from './scopedOptions'
import MaaFWNewBadge from './MaaFWNewBadge.vue'
import MaaFWQueueContextBar from './MaaFWQueueContextBar.vue'
import MaaFWQueueEmptyTemplates from './MaaFWQueueEmptyTemplates.vue'
import MaaFWQueueTaskRow from './MaaFWQueueTaskRow.vue'
import MaaFWQueueTemplateModal from './MaaFWQueueTemplateModal.vue'
import MaaFWTaskConfigPanel from './MaaFWTaskConfigPanel.vue'
import ShellQueueImportSection from './ShellQueueImportSection.vue'
import {
  buildMaaFWAddTaskMenuGroups,
  MAAFW_ADD_TASK_UNGROUPED_KEY,
  maafwAddTaskSearchText,
  matchesMaaFWAddTaskKeyword,
} from './maafwAddTaskMenu'
import { isMaaFWTaskActiveFor } from './maafwHiddenTasks'
import { restoreMaaFWShellGlobalInputs } from './maafwGlobalOptions'
import { findMaaFWCheckboxCountViolations } from './maafwOptionValues'
import {
  buildProjectPresetAppliedSnapshot,
  isPresetAvailableForController,
  selectPresetTemplateQueue,
} from './maafwPresetQueue'
import {
  buildMaaFWQueueReplacement,
  countMaaFWQueueReplacementImports,
  describeMaaFWQueueSource,
  maafwPasswordFields,
  type MaaFWQueueSource,
  type PresetTemplate,
} from './maafwQueueSource'
import {
  addMaaFWQueueTemplate,
  buildMaaFWQueueTemplateSnapshot,
  parseMaaFWQueueTemplates,
  removeMaaFWQueueTemplate,
  renameMaaFWQueueTemplate,
  type MaaFWQueueTemplate,
} from './maafwQueueTemplates'
import {
  maafwMissingTaskName,
  markMaaFWTasksSeen,
  resolveMaaFWNewTaskNames,
} from './maafwTaskChanges'
import {
  buildMaaFWTaskInstanceIds,
  MAAFW_MAX_TASK_REPEAT_COUNT,
  resolveMaaFWTaskName,
} from './maafwTaskInstance'
import {
  applyMaaFWTaskWeekdaysSelection,
  backfillMaaFWVisibleSlots,
  duplicateMaaFWQueuedTask,
  MAAFW_TASK_LABEL_MAX_LENGTH,
  maafwQueueEntryBaseName,
  maafwQueueEntryTitle,
  normalizeTaskSnapshot,
  parseTaskSnapshot,
  withMaaFWTaskLabel,
  type MaaFWQueueEntry,
} from './maafwTaskSnapshot'
import { provideOptionDrafts } from './optionDrafts'
import { provideMaaFWAssets, queuePanelKey } from './queuePanel'

type Context = {
  controller: string
  resource: string
  preferAdb: boolean
  templates: string
  preview: MaaFWInterfacePreviewData | null
}

const props = defineProps<{ panel: PluginPanelContext }>()
const { panel } = props
provide(queuePanelKey, panel)
const { assetUrl, clearAssets } = provideMaaFWAssets(panel)
const t = panelTranslator(panel)
const requireSaved = useRequireSaved(t)
const { disabled, report, run } = provideOperationFeedback(
  () => panel.locked.value || panel.busy.value,
  message => panel.notify('error', message),
  { lockWhileWorking: false }
)

// 选项里的文本 / 数字 / 密码失焦才提交：离页前统一提交，校验不过的留在框里并询问。
// 锁定或忙时存不了也弹不了确认框，直接放行，免得用户离不开本页
const optionDrafts = provideOptionDrafts()
panel.registerBeforeLeave?.(async ({ confirm }) => {
  if (panel.locked.value || panel.busy.value) return true
  if (await optionDrafts.flush()) return true
  const { confirmed } = await confirm({
    title: t('unsavedTitle'),
    message: t('unsavedMessage'),
    confirmText: t('leavePage'),
    cancelText: t('keepEditing'),
    danger: true,
  })
  return confirmed
})

const context = shallowRef<Context>()
let contextRequest = 0
const loadingContext = ref(true)
const preview = computed(() => context.value?.preview ?? null)
const tasks = computed(() => new Map(preview.value?.tasks.map(task => [task.name, task])))
const optionMap = computed(() => new Map(preview.value?.options.map(opt => [opt.name, opt])))
const sourceSnapshot = computed(() => {
  void panel.configRevision.value
  return panel.values.value.Task?.TaskSnapshot
})
const importedSnapshot = shallowRef<MaaFWTaskSnapshot>()
watch(sourceSnapshot, () => {
  importedSnapshot.value = undefined
})

const original = computed<Partial<MaaFWTaskSnapshot>>(() => {
  if (importedSnapshot.value) return importedSnapshot.value
  return parseTaskSnapshot(typeof sourceSnapshot.value === 'string' ? sourceSnapshot.value : null) ?? {}
})
const snapshot = computed(() => normalizeTaskSnapshot(original.value, preview.value, { keepMissing: true }))
// 待确认项必须取自原始快照。界面队列不包含旧版未勾选的任务。
const legacy = computed(() =>
  preview.value ? splitOptions(original.value, preview.value).legacy : new Map<string, LegacyOption>()
)

const selectedTaskId = ref('')
const templateOpen = ref(false)

const supportedControllers = computed(
  () => preview.value?.controllers.filter(item => isSupportedMaaFWControllerType(item.type)) ?? []
)
const controller = computed(() => {
  const controllers = supportedControllers.value
  return (
    controllers.find(item => item.name === context.value?.controller) ??
    (context.value?.preferAdb ? controllers.find(item => item.type === 'Adb') : undefined) ??
    controllers.find(item => item.type === 'Adb' || item.type === 'Win32') ??
    controllers[0]
  )
})
const controllerName = computed(() => controller.value?.name ?? '')
const resource = computed(() => {
  const resources =
    preview.value?.resources.filter(
      item => !item.controller.length || item.controller.includes(controllerName.value)
    ) ?? []
  return resources.find(item => item.name === context.value?.resource) ?? resources[0]
})
const resourceName = computed(() => resource.value?.name ?? '')

const available = computed(() =>
  [...tasks.value.values()].filter(
    task =>
      !task.unselectableReason &&
      isMaaFWTaskActiveFor(task, controllerName.value, resourceName.value)
  )
)
const activeByName = computed(() => new Map(available.value.map(task => [task.name, task])))

const nameOf = (id: string) => resolveMaaFWTaskName(id, tasks.value)
const taskFor = (id: string) => tasks.value.get(nameOf(id))
const pretask = (id: string) => taskFor(id)?.entry === 'MXU_PRETASK'

const visibleOrder = computed(() =>
  snapshot.value.taskOrder.filter(id => {
    const task = taskFor(id)
    return !task || isMaaFWTaskActiveFor(task, controllerName.value, resourceName.value)
  })
)
const hiddenTaskNames = computed(() => {
  const visible = new Set(visibleOrder.value)
  return snapshot.value.taskOrder
    .filter(id => !visible.has(id))
    .map(id => snapshot.value.taskLabels?.[id] || taskFor(id)!.label || nameOf(id))
})
const orderedTasks = computed(() => {
  const counts = new Map<string, number>()
  const items = visibleOrder.value.map(id => {
    const task = taskFor(id)
    const customLabel = snapshot.value.taskLabels?.[id]
    const item = task
      ? { id, task, customLabel, missing: false as const }
      : { id, name: maafwMissingTaskName(id), customLabel, missing: true as const }
    const name = maafwQueueEntryBaseName(item)
    const copyIndex = (counts.get(name) ?? 0) + 1
    counts.set(name, copyIndex)
    return { ...item, name, copyIndex }
  })
  return items.map(item => ({ ...item, copyTotal: counts.get(item.name)! }))
})
const selectedEntry = computed(() =>
  orderedTasks.value.find(item => item.id === selectedTaskId.value)
)
const selectedTask = computed(() =>
  selectedEntry.value?.missing === false ? selectedEntry.value.task : undefined
)
function selectTask(id: string) {
  selectedTaskId.value = id
}

watch(visibleOrder, order => {
  if (!order.includes(selectedTaskId.value)) {
    selectedTaskId.value = order[0] ?? ''
  }
})

const draggableItems = computed({
  get: () => orderedTasks.value,
  set: items => {
    const taskOrder = backfillMaaFWVisibleSlots(
      snapshot.value.taskOrder,
      visibleOrder.value,
      items.map(item => item.id),
      pretask
    )
    if (taskOrder) void run(() => save({ ...snapshot.value, taskOrder }))
  },
})

function canDragTask({
  draggedContext,
}: {
  draggedContext: { element: MaaFWQueueEntry; futureIndex: number }
}) {
  return (
    pretask(draggedContext.element.id) === pretask(visibleOrder.value[draggedContext.futureIndex])
  )
}

function canMove(index: number, offset: -1 | 1) {
  const id = visibleOrder.value[index]
  const target = visibleOrder.value[index + offset]
  return Boolean(target && pretask(id) === pretask(target))
}

const selectedOptions = computed(() => selectedTask.value?.option ?? [])
const fallbacks = computed(() =>
  taskFallbacks(
    snapshot.value, optionMap.value, resource.value?.option ?? [], controller.value?.option ?? []
  )
)
function taskLabel(id: string) {
  const entry = orderedTasks.value.find(item => item.id === id)
  if (!entry) return nameOf(id)
  const { name, index } = maafwQueueEntryTitle(entry)
  return index === null ? name : name + ' #' + index
}
const issueIds = computed(() => {
  const issues = new Set<string>()
  for (const id of visibleOrder.value) {
    const task = taskFor(id)
    if (!task || snapshot.value.taskChecked[id] === false) continue
    const violations = findMaaFWCheckboxCountViolations(
      task.option,
      optionMap.value,
      pretask(id)
        ? snapshot.value.taskOptions[id]
        : { ...fallbacks.value, ...snapshot.value.taskOptions[id] },
      { controllerName: controllerName.value, resourceName: resourceName.value }
    )
    if (violations.length > 0) issues.add(id)
  }
  return issues
})

function rowWeekdays(item: MaaFWQueueEntry) {
  if (item.missing || pretask(item.id) || snapshot.value.taskChecked[item.id] === false) return null
  const days = snapshot.value.taskSchedules?.[item.id]?.weekdays
  return days && days.length > 0 && days.length < 7 ? days : null
}

const taskCounts = computed(() => {
  const counts = new Map<string, number>()
  for (const id of snapshot.value.taskOrder) {
    const name = nameOf(id)
    counts.set(name, (counts.get(name) ?? 0) + 1)
  }
  return counts
})
const countFor = (name: string) => taskCounts.value.get(name) ?? 0
const groups = computed(() =>
  buildMaaFWAddTaskMenuGroups(available.value, preview.value?.groups ?? [])
)

// 用户没见过的任务（项目更新新增或改了 name）：在「添加任务」里标 NEW，只标这一次
const scriptId = panel.target.scriptId ?? ''
const newTaskNames = ref<ReadonlySet<string>>(new Set())
watch(preview, data => {
  if (!data) return
  // 每次保存都会重读一份 preview，已经标上的要留着，否则存一次 NEW 就没了
  const names = resolveMaaFWNewTaskNames(
    scriptId,
    data.tasks.map(task => task.name)
  )
  newTaskNames.value = new Set([...newTaskNames.value, ...names])
})
const isNewTask = (task: MaaFWTaskInfo) => newTaskNames.value.has(task.name)
const newAvailableTaskNames = computed(() =>
  available.value.filter(isNewTask).map(task => task.name)
)
// 菜单里露了面的才算见过：当前资源 / 控制方式下不在菜单里的任务，下次照样标
watch(newAvailableTaskNames, names => markMaaFWTasksSeen(scriptId, names))

/** 选项文字后面挂 NEW 标签（任务）或一个点（含新任务的分组） */
const markedLabel = (text: string, mark: 'badge' | 'dot' | null) =>
  mark
    ? h('span', { style: { display: 'inline-flex', alignItems: 'center', gap: '6px' } }, [
        text,
        h(MaaFWNewBadge, { dot: mark === 'dot' }),
      ])
    : text

const addTaskOptions = computed(() => {
  const taskOption = (task: MaaFWTaskInfo) => ({
    value: task.name,
    label: markedLabel(task.label || task.name, isNewTask(task) ? 'badge' : null),
    searchText: maafwAddTaskSearchText(task, task.label || task.name),
    disabled: countFor(task.name) >= MAAFW_MAX_TASK_REPEAT_COUNT,
  })
  if (groups.value.every(group => group.key === MAAFW_ADD_TASK_UNGROUPED_KEY)) {
    return available.value.map(taskOption)
  }
  return groups.value.map(group => {
    const label = group.key === MAAFW_ADD_TASK_UNGROUPED_KEY ? t('taskUngrouped') : group.label
    return {
      value: group.key,
      label: markedLabel(
        `${label} (${group.tasks.length})`,
        group.tasks.some(isNewTask) ? 'dot' : null
      ),
      searchText: label,
      children: group.tasks.map(taskOption),
    }
  })
})

const contextTaskId = ref('')
const contextMenuOpen = ref(false)
const contextTask = computed(() => orderedTasks.value.find(item => item.id === contextTaskId.value))
const canDuplicateContextTask = computed(() => {
  const item = contextTask.value
  return Boolean(
    item &&
    !item.missing &&
    activeByName.value.has(item.task.name) &&
    countFor(item.task.name) < MAAFW_MAX_TASK_REPEAT_COUNT
  )
})
watch(contextTask, item => {
  if (!item) contextMenuOpen.value = false
})
function openRowMenu(id: string) {
  contextTaskId.value = id
  selectTask(id)
}

const renameOpen = ref(false)
const renameDraft = ref('')
const renameTaskId = ref('')
async function handleContextMenuClick({ key }: { key: string | number }) {
  const item = contextTask.value
  contextMenuOpen.value = false
  if (!item) return
  if (key === 'duplicate') {
    await duplicate(item.id)
  } else if (key === 'rename' && !item.missing) {
    renameTaskId.value = item.id
    renameDraft.value = maafwQueueEntryBaseName(item)
    renameOpen.value = true
  } else if (key === 'delete') {
    await run(async () => {
      if ((await panel.confirm({ message: t('deleteThisTask2'), danger: true })).confirmed) await remove(item.id)
    })
  }
}

function confirmRename() {
  if (!renameOpen.value) return
  const id = renameTaskId.value
  const task = taskFor(id)
  if (!task) return
  const taskLabels = withMaaFWTaskLabel(
    snapshot.value.taskLabels,
    id,
    renameDraft.value,
    task.label || task.name
  )
  renameOpen.value = false
  return run(() => save({ ...snapshot.value, taskLabels }))
}

// 图标按来源目录和项目版本缓存：只有换了项目才重取，免得每次保存图标都闪一下
const assetVersion = (data?: Context) =>
  data?.preview ? `${data.preview.path}|${data.preview.project.version ?? ''}` : ''

async function reload() {
  const request = ++contextRequest
  const revision = panel.configRevision.value
  const isCurrent = () => request === contextRequest && revision === panel.configRevision.value
  try {
    const next = await requestEditor<Context>(panel, 'GET')
    if (!isCurrent()) return
    if (assetVersion(next) !== assetVersion(context.value)) clearAssets()
    context.value = next
  } catch (cause) {
    if (isCurrent()) throw cause
  }
}
const stopReload = panel.onConfigReloaded(() => {
  importedSnapshot.value = undefined
  void reload().catch(report)
})
onUnmounted(() => {
  contextRequest++
  stopReload()
})
onMounted(async () => {
  await run(reload)
  loadingContext.value = false
})

// 仅在首次写入时暂停这次操作。确认后，队列改动与共享设置走同一次宿主提交。
const review = shallowRef<{
  items: LegacyOption[]
  next: MaaFWTaskSnapshot
  commit: (value: MaaFWTaskSnapshot) => Promise<void>
  cancel: () => void
}>()
function cancelReview() {
  review.value?.cancel()
  review.value = undefined
}
let submittingReview = false
watch([sourceSnapshot, preview], () => {
  if (!submittingReview) cancelReview()
})
watch(() => panel.target.configUid, cancelReview)
onUnmounted(cancelReview)

async function save(next: MaaFWTaskSnapshot, preset = '') {
  if (!preview.value || review.value) throw new DOMException('', 'AbortError')
  const cleaned = splitOptions(next, preview.value)
  const items = new Map([...cleaned.legacy, ...legacy.value])
  const value = { ...next, taskOptions: cleaned.taskOptions }
  if (!items.size) return commit(value, preset)
  return new Promise<void>((resolve, reject) => {
    review.value = {
      items: [...items.values()],
      next: value,
      async commit(confirmed) {
        submittingReview = true
        try {
          await commit(confirmed, preset)
          review.value = undefined
          resolve()
        } finally {
          submittingReview = false
        }
      },
      cancel: () => reject(new DOMException('', 'AbortError')),
    }
  })
}

async function commit(next: MaaFWTaskSnapshot, preset: string) {
  const changes = [
    {
      group: 'Task',
      field: 'TaskSnapshot',
      value: JSON.stringify({ ...next, keepUnchecked: true }),
    },
    { group: 'Task', field: 'SelectedPreset', value: preset },
  ]
  requireSaved(await panel.saveConfig(changes, 'commit'))
  importedSnapshot.value = undefined
}

function addTask(path: unknown) {
  if (!Array.isArray(path)) return
  const task = activeByName.value.get(path.at(-1))
  if (!task) return
  return run(async () => {
    const next = snapshot.value
    const remaining = MAAFW_MAX_TASK_REPEAT_COUNT - countFor(task.name)
    if (remaining <= 0) return
    const ids = buildMaaFWTaskInstanceIds(
      task.name,
      Math.min(task.repeatCount ?? 1, remaining),
      next.taskOrder
    )
    const taskOrder = [...next.taskOrder]
    const index = task.entry === 'MXU_PRETASK' ? taskOrder.findIndex(id => !pretask(id)) : -1
    taskOrder.splice(index === -1 ? taskOrder.length : index, 0, ...ids)
    await save({
      ...next,
      taskOrder,
      taskChecked: { ...next.taskChecked, ...Object.fromEntries(ids.map(id => [id, true])) },
    })
    newTaskNames.value = new Set([...newTaskNames.value].filter(name => name !== task.name))
    selectTask(ids[0])
  })
}

function toggleChecked(id: string) {
  return run(() =>
    save({
      ...snapshot.value,
      taskChecked: {
        ...snapshot.value.taskChecked,
        [id]: snapshot.value.taskChecked[id] === false,
      },
    })
  )
}

function duplicate(id: string) {
  return run(async () => {
    const result = duplicateMaaFWQueuedTask(snapshot.value, id, nameOf(id))
    if (!result) return
    await save(result.snapshot)
    selectTask(result.taskId)
  })
}

function move(id: string, offset: -1 | 1) {
  const order = [...visibleOrder.value]
  const index = order.indexOf(id)
  if (!canMove(index, offset)) return
  order[index] = order[index + offset]
  order[index + offset] = id
  const taskOrder = backfillMaaFWVisibleSlots(
    snapshot.value.taskOrder,
    visibleOrder.value,
    order,
    pretask
  )
  if (taskOrder) return run(() => save({ ...snapshot.value, taskOrder }))
}

async function remove(id: string) {
  const current = snapshot.value
  const next = normalizeTaskSnapshot(
    { ...current, taskOrder: current.taskOrder.filter(item => item !== id) },
    preview.value,
    { keepMissing: true }
  )
  await save(next)
}

function updateWeekdays(id: string, days: number[]) {
  return run(() =>
    save({ ...snapshot.value, ...applyMaaFWTaskWeekdaysSelection(snapshot.value, id, days) })
  )
}

const passwords = computed(() => maafwPasswordFields(preview.value?.options ?? []))
function describeSource(raw: MaaFWTaskSnapshot) {
  return describeMaaFWQueueSource(
    normalizeTaskSnapshot(raw, preview.value, { keepMissing: true }),
    {
      taskByName: tasks.value,
      availableTaskByName: activeByName.value,
      // 通用 MFW 没有受管任务：前置任务照常进模板、能导入，不可选任务显示成不可用
      isManagedTask: () => false,
      passwordFields: passwords.value,
      displayName: task => task.label || task.name,
    }
  )
}
const templates = computed(() => parseMaaFWQueueTemplates(context.value?.templates))
const queueTemplates = computed(() =>
  templates.value.map(template => ({
    name: template.name,
    ...describeSource(template.snapshot),
  }))
)
const draft = computed(() => describeSource(snapshot.value))
const presetTemplates = computed(() => {
  const result: PresetTemplate[] = []
  for (const preset of preview.value?.presets ?? []) {
    const unavailable =
      !isPresetAvailableForController(preset, controllerName.value) ||
      Boolean(preset.resource?.length && !preset.resource.includes(resourceName.value))
    const source = normalizeTaskSnapshot(preset.snapshot, preview.value)
    const queue = selectPresetTemplateQueue(
      source.taskOrder,
      preset.snapshot,
      unavailable ? tasks.value : activeByName.value,
      tasks.value,
      pretask
    )
    if (!queue && !unavailable) continue
    const entries = queue ? [...queue.pretaskEntries, ...queue.entries] : []
    result.push({
      preset,
      source,
      queue,
      unavailable,
      chips: entries.map(({ id, task }) => ({
        id,
        label: task.label || task.name,
        invalid: false,
      })),
    })
  }
  return result
})

const hasGlobalOptions = () => Object.keys(snapshot.value.globalOptions ?? {}).length > 0
// 队列为空且没填过全局选项时没有可丢的东西，不必拦一道确认
const confirmQueueReplacement = async () =>
  !snapshot.value.taskOrder.length ||
  (await panel.confirm({ message: t('confirmReplace') })).confirmed
// 预设会带上自己的全局选项，空队列也可能覆盖用户已填的值，所以还要看 globalOptions
const confirmPresetReplacement = async () =>
  (!snapshot.value.taskOrder.length && !hasGlobalOptions()) ||
  (await panel.confirm({ message: t('confirmReplace') })).confirmed

function applyPreset(name: string) {
  return run(async () => {
    const template = presetTemplates.value.find(item => item.preset.name === name)
    if (!template?.queue || template.unavailable) return
    if (!(await confirmPresetReplacement())) return
    const { source, queue } = template
    const next = buildProjectPresetAppliedSnapshot(
      queue.entries,
      source.taskOptions,
      queue.pretasks,
      queue.pretaskEntries,
      snapshot.value,
      pretask,
      nameOf
    )
    await save(
      {
        ...keepSharedOptions(
          { ...next, resourceOptions: source.resourceOptions, controllerOptions: source.controllerOptions },
          snapshot.value
        ),
        globalOptions: { ...snapshot.value.globalOptions, ...source.globalOptions },
      },
      name
    )
    templateOpen.value = false
    selectTask(visibleOrder.value[0] ?? '')
  })
}

async function replaceQueue(source: MaaFWQueueSource) {
  const importedCount = countMaaFWQueueReplacementImports(source, snapshot.value, pretask)
  const next = buildMaaFWQueueReplacement(source, snapshot.value, pretask, passwords.value)
  const clean = preview.value ? { ...next, taskOptions: splitOptions(next, preview.value).taskOptions } : next
  await save({
    ...keepSharedOptions(clean, snapshot.value),
    globalOptions: snapshot.value.globalOptions,
  })
  selectTask(visibleOrder.value[0] ?? '')
  return importedCount
}

function applyTemplate(name: string) {
  return run(async () => {
    const source = queueTemplates.value.find(template => template.name === name)
    if (!source?.entries.length || !(await confirmQueueReplacement())) return
    await replaceQueue(source)
    templateOpen.value = false
  })
}

function setTemplates(raw: string) {
  if (context.value) context.value = { ...context.value, templates: raw }
}

async function readTemplates() {
  const { templates: latest } = await requestEditor<Context>(panel, 'GET')
  setTemplates(latest)
  return latest
}

// 模板由同一托管的账号共用：先读最新的列表，在它上面改再写，不拿页面上那份旧列表覆盖。
// mutate 返回 null 是重名，原样返回则不用写
async function updateTemplates(
  mutate: (latest: MaaFWQueueTemplate[]) => MaaFWQueueTemplate[] | null
) {
  const before = await readTemplates()
  const latest = parseMaaFWQueueTemplates(before)
  const next = mutate(latest)
  if (!next) throw new Error(t('queueTemplateNameExists'))
  if (next === latest) return
  const result = await requestEditor<{ templates: string }>(panel, 'PUT', '/templates', {
    before,
    templates: next,
  })
  setTemplates(result.templates)
}

watch(templateOpen, open => {
  if (!open) return
  void run(async () => {
    await readTemplates()
  })
})

function saveTemplate(name: string) {
  return run(() => {
    const { taskLabels, taskChecked, taskSchedules } = snapshot.value
    const taskOptions = preview.value ? splitOptions(snapshot.value, preview.value).taskOptions : snapshot.value.taskOptions
    const next = buildMaaFWQueueTemplateSnapshot(
      draft.value.entries,
      taskOptions,
      passwords.value,
      taskLabels,
      taskChecked,
      taskSchedules
    )
    return updateTemplates(latest => addMaaFWQueueTemplate(latest, { name, snapshot: next }))
  })
}

function renameTemplate(name: string, nextName: string) {
  return run(() =>
    updateTemplates(latest =>
      // 原模板已经被别处删掉：换上最新的列表就行，不当成重名
      latest.some(item => item.name === name)
        ? renameMaaFWQueueTemplate(latest, name, nextName)
        : latest
    )
  )
}

function deleteTemplate(name: string) {
  return run(() => updateTemplates(latest => removeMaaFWQueueTemplate(latest, name)))
}

function applyImportedSnapshot(
  value: MaaFWTaskSnapshot,
  maskedGlobalInputs: Record<string, string[]>,
  maskedScopes?: MaskedScopes
) {
  importedSnapshot.value = {
    ...value,
    resourceOptions: restoreMaaFWShellGlobalInputs(
      value.resourceOptions, snapshot.value.resourceOptions, maskedScopes?.resourceOptions
    ),
    controllerOptions: restoreMaaFWShellGlobalInputs(
      value.controllerOptions, snapshot.value.controllerOptions, maskedScopes?.controllerOptions
    ),
    globalOptions: restoreMaaFWShellGlobalInputs(
      value.globalOptions,
      snapshot.value.globalOptions,
      maskedGlobalInputs
    ),
  }
  selectTask(visibleOrder.value[0] ?? '')
}
</script>

<template>
  <div class="maafw-panel">
    <SharedOptionsReview
      v-if="review && preview"
      :preview="preview"
      :items="review.items"
      :snapshot="review.next"
      :task-label="taskLabel"
      :controller="controllerName"
      :resource="resourceName"
      :commit="review.commit"
      @cancel="cancelReview"
    />
    <ScopedOptionsBar
      v-if="preview"
      :preview="preview"
      :controller="controller"
      :resource="resource"
      :snapshot="snapshot"
      :legacy="legacy"
      :save="save"
    />
    <SectionCard variant="plain" :title="t('taskQueueConfiguration')">
      <template #actions>
        <a-space>
          <ShellQueueImportSection
            :ready="Boolean(preview)"
            :needs-review="legacy.size > 0"
            :describe-source="describeSource"
            :replace-queue="replaceQueue"
            @imported="applyImportedSnapshot"
          />
          <a-button
            v-if="props.panel.hasBackupTargets?.value"
            size="small"
            @click="props.panel.openRestoreModal?.()"
          >
            <template #icon><HistoryOutlined /></template>
            {{ t('configRestoreTitle') }}
          </a-button>
        </a-space>
      </template>

      <div v-if="loadingContext" class="task-loading">
        <a-spin :tip="t('readingInterfaceJson')">
          <a-alert
            type="info"
            show-icon
            :message="t('loadingMaafwProjectInterface')"
            :description="t('readingTaskOptionPreset')"
          />
        </a-spin>
      </div>
      <NoData v-else-if="!preview" class="task-empty" :description="t('projectRequired')">
        <a-button v-if="panel.openScriptSettings" @click="panel.openScriptSettings()">
          {{ t('openScriptSettings') }}
        </a-button>
      </NoData>

      <a-row v-else :gutter="24" class="task-editor-layout">
        <a-col :xs="24" :lg="9" class="task-list-column">
          <div class="column-header">
            <span class="column-title">{{ t('queue') }}</span>
            <div class="column-actions">
              <a-button
                v-if="orderedTasks.length || queueTemplates.length"
                type="link"
                size="small"
                :disabled="disabled"
                @click="templateOpen = true"
              >
                {{ t('queueTemplate') }}
              </a-button>
              <a-cascader
                :value="[]"
                :options="addTaskOptions"
                :show-search="{ filter: matchesMaaFWAddTaskKeyword, matchInputWidth: false }"
                :get-popup-container="resolvePluginPopupContainer"
                :dropdown-menu-column-style="{ ...DEFAULT_DROPDOWN_OVERLAY_STYLE, minWidth: '180px' }"
                :placeholder="t('addTask')"
                expand-trigger="hover"
                class="add-task-cascader"
                :disabled="disabled || available.length === 0"
                @change="addTask"
              >
                <template #suffixIcon>
                  <MaaFWNewBadge v-if="newAvailableTaskNames.length" />
                  <PlusOutlined v-else />
                </template>
              </a-cascader>
            </div>
          </div>

          <div class="task-list">
            <MaaFWQueueContextBar
              :show="supportedControllers.length > 1 || preview.resources.length > 1"
              :controller="controller?.label || controllerName"
              :resource="resource?.label || resourceName"
              :hidden-tasks="hiddenTaskNames"
            />
            <MaaFWQueueEmptyTemplates
              v-if="!orderedTasks.length && (queueTemplates.length || presetTemplates.length)"
              :queue-templates="queueTemplates"
              :preset-templates="presetTemplates"
              @apply-queue-template="applyTemplate"
              @apply-preset-template="applyPreset"
            />
            <NoData
              v-else-if="!orderedTasks.length"
              :description="t('addTaskAbove')"
              class="task-queue-empty"
            />
            <a-dropdown
              v-else
              v-bind="dropdownPopup"
              :open="contextMenuOpen"
              :trigger="['contextmenu']"
              @open-change="contextMenuOpen = $event && Boolean(contextTask)"
            >
              <div class="task-queue-menu-area" @contextmenu.capture="contextTaskId = ''">
                <draggable
                  v-model="draggableItems"
                  item-key="id"
                  :animation="200"
                  handle=".task-drag-handle"
                  ghost-class="task-row-ghost"
                  chosen-class="task-row-chosen"
                  drag-class="task-row-drag"
                  class="task-queue-list"
                  :disabled="disabled"
                  :move="canDragTask"
                >
                  <template #item="{ element, index }">
                    <MaaFWQueueTaskRow
                      :entry="element"
                      :selected="selectedTaskId === element.id"
                      :skipped="snapshot.taskChecked[element.id] === false"
                      :disabled="disabled"
                      :can-move-up="canMove(index, -1)"
                      :can-move-down="canMove(index, 1)"
                      :option-issue="issueIds.has(element.id)"
                      :weekdays="rowWeekdays(element)"
                      :icon-url="element.missing ? '' : assetUrl(element.task.icon)"
                      @select="selectTask(element.id)"
                      @open-menu="openRowMenu(element.id)"
                      @toggle-checked="toggleChecked(element.id)"
                      @move="move(element.id, $event)"
                      @delete="run(() => remove(element.id))"
                    />
                  </template>
                </draggable>
              </div>
              <template #overlay>
                <a-menu @click="handleContextMenuClick">
                  <template v-if="contextTask && !contextTask.missing">
                    <a-menu-item key="duplicate" :disabled="disabled || !canDuplicateContextTask">
                      {{ t('queueTaskDuplicate') }}
                    </a-menu-item>
                    <a-menu-item key="rename" :disabled="disabled">
                      {{ t('queueTaskRename') }}
                    </a-menu-item>
                  </template>
                  <a-menu-item key="delete" danger :disabled="disabled">
                    {{ t('queueTaskDelete') }}
                  </a-menu-item>
                </a-menu>
              </template>
            </a-dropdown>
          </div>
        </a-col>

        <a-col :xs="24" :lg="15" class="task-option-column">
          <div class="column-header">{{ t('taskConfiguration') }}</div>
          <MaaFWTaskConfigPanel
            :preview="preview"
            :entry="selectedEntry"
            :snapshot="snapshot"
            :option-names="selectedOptions"
            :fallbacks="selectedTask?.entry === 'MXU_PRETASK' ? {} : fallbacks"
            :controller="controllerName"
            :resource="resourceName"
            :save="save"
            @weekdays-update="updateWeekdays"
            @delete="id => run(() => remove(id))"
          />
        </a-col>
      </a-row>

      <MaaFWQueueTemplateModal
        v-if="preview"
        v-model:open="templateOpen"
        :queue-templates="queueTemplates"
        :preset-templates="presetTemplates"
        :draft="draft.chips.filter(chip => !chip.invalid)"
        @apply-preset-template="applyPreset"
        @save-queue-template="saveTemplate"
        @apply-queue-template="applyTemplate"
        @rename-queue-template="renameTemplate"
        @delete-queue-template="deleteTemplate"
      />
      <a-modal
        v-model:open="renameOpen"
        wrap-class-name="mas-plugin-maafw_adapter"
        :title="t('queueTaskRenameTitle')"
        width="480px"
        :ok-text="t('ok')"
        :cancel-text="t('cancel')"
        destroy-on-close
        @ok="confirmRename"
      >
        <a-input
          v-model:value="renameDraft"
          :placeholder="t('queueTaskDisplayName')"
          :maxlength="MAAFW_TASK_LABEL_MAX_LENGTH"
          autofocus
          @press-enter="confirmRename"
        />
      </a-modal>
    </SectionCard>
  </div>
</template>

<style scoped>
.task-loading {
  padding: 24px;
}

.task-loading :deep(.ant-spin-container) {
  opacity: 1;
}

.task-empty {
  padding: 24px;
  border: 1px dashed var(--ant-color-border);
  border-radius: 8px;
}

/* 左右两栏等高、高度固定：队列再长也不把页面撑长，各自在框里滚 */
.task-editor-layout {
  height: 640px;
}

.task-list-column,
.task-option-column {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

/* 两栏标题行同高：左边有 32px 的级联选择器，右边只有文字，不定高的话两个框的顶边差 7px */
.column-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 32px;
  margin-bottom: 16px;
  color: var(--ant-color-text);
  font-size: 16px;
  font-weight: 600;
}

.column-title {
  white-space: nowrap;
}

.column-actions {
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  min-width: 0;
}

.add-task-cascader {
  flex: 0 1 220px;
  min-width: 140px;
}

.task-list {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  overflow-x: hidden;
  overflow-y: auto;
  background: var(--ant-color-bg-container);
}

/* 右键菜单的触发区：撑满队列框余下的高度（基准 0 才是定高），拖拽列表的 min-height: 100% 才有定高可依 */
.task-queue-menu-area {
  flex: 1 0 0;
}

.task-queue-list {
  min-height: 100%;
}

/* 搜索时悬停出现的清除图标和后缀在同一个位置：加号和它一样大看不出来，NEW 标签更宽会露半截 */
:deep(.add-task-cascader:has(.ant-select-clear):hover .ant-select-arrow) {
  opacity: 0;
}

/* 与 :lg 断点对齐：栅格在 992px 以下就折成上下两块，定高要在同一宽度放开，否则两栏叠在 640px 里溢出 */
@media (max-width: 991px) {
  .column-header {
    flex-direction: column;
    align-items: stretch;
  }

  /* 折成上下两块后整行不再定高，改成每一栏各自定高 */
  .task-editor-layout {
    height: auto;
    row-gap: 16px;
  }

  .task-list-column,
  .task-option-column {
    height: 420px;
  }

  .add-task-cascader {
    flex: 1 1 auto;
  }

  .task-editor-layout :deep(.ant-col) {
    max-width: 100%;
    flex: 0 0 100%;
  }
}
.task-queue-empty {
  margin: auto;
}
</style>
