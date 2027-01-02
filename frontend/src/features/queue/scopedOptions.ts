import type {
  MaaFWInterfacePreviewData,
  MaaFWOptionInfo,
  MaaFWTaskOptionValue,
  MaaFWTaskSnapshot,
} from '../../shared/types'
import { collectOptionClosure } from './maafwGlobalOptions'
import { resolveMaaFWTaskName } from './maafwTaskInstance'

export type Scope = 'globalOptions' | 'resourceOptions' | 'controllerOptions'
export type Values = Record<string, MaaFWTaskOptionValue>
export type MaskedScopes = Partial<Record<Scope, Record<string, string[]>>>
export type SharedScope = Exclude<Scope, 'globalOptions'>
export type LegacyOption = {
  name: string
  scopes: SharedScope[]
  choices: { id: string; value: MaaFWTaskOptionValue }[]
}

type ReviewRow = Pick<LegacyOption, 'name' | 'choices'> & {
  scope: SharedScope
  inherit: boolean
  selection: number | 'default' | 'custom' | undefined
  custom: Values
}

export function reviewRows(
  items: LegacyOption[],
  snapshot: MaaFWTaskSnapshot,
  activeResource: ReadonlySet<string>
): ReviewRow[] {
  return items.flatMap(({ name, scopes, choices }) => scopes.map(scope => {
    const inherit = scope === 'controllerOptions' && activeResource.has(name) && (
      scopes.includes('resourceOptions') || Object.hasOwn(snapshot.resourceOptions ?? {}, name)
    )
    // 两层一起确认时，控制器随本次资源包选择。只有控制器待确认时，不能替它选掉旧值。
    const follow = inherit && scopes.includes('resourceOptions')
    const selection: ReviewRow['selection'] = follow ? 'default' : choices.length === 1 ? 0 : undefined
    return { name, scope, choices, inherit, selection, custom: {} }
  }))
}

export function applyReview(snapshot: MaaFWTaskSnapshot, rows: ReviewRow[]) {
  const next = { ...snapshot }
  for (const { scope, name, selection, choices, custom } of rows) {
    if (selection === undefined) return
    const values = { ...next[scope] }
    if (selection === 'default') delete values[name]
    else if (selection === 'custom') {
      if (!Object.hasOwn(custom, name)) return
      values[name] = custom[name]
    } else values[name] = choices[selection].value
    next[scope] = values
  }
  return next
}

/** 与 expand_options 对齐。全局值由运行器独立处理，不能当作同名任务选项的缺省值。 */
export function taskFallbacks(
  snapshot: MaaFWTaskSnapshot,
  options: ReadonlyMap<string, MaaFWOptionInfo>,
  resource: string[],
  controller: string[]
): Values {
  const values: Values = {}
  for (const [roots, saved] of [
    [resource, snapshot.resourceOptions],
    [controller, snapshot.controllerOptions],
  ] as const) {
    if (!saved) continue
    for (const name of collectOptionClosure(options, roots)) {
      if (Object.hasOwn(saved, name)) values[name] = saved[name]
    }
  }
  return values
}

const signature = (v: MaaFWTaskOptionValue) =>
  JSON.stringify(v && typeof v === 'object' && !Array.isArray(v) ? Object.entries(v).sort() : v)

// 读取完整旧快照，生成一次性的确认单和去除旧副本的队列。两者都不写回原始数据。
export function splitOptions(
  snapshot: Partial<MaaFWTaskSnapshot>,
  preview: MaaFWInterfacePreviewData
) {
  const options = new Map((preview.options ?? []).map(o => [o.name, o]))
  const closure = (roots: string[]) => collectOptionClosure(options, roots)
  const resources = closure((preview.resources ?? []).flatMap(r => r.option ?? []))
  const controllers = closure((preview.controllers ?? []).flatMap(c => c.option ?? []))
  const tasks = new Map(preview.tasks.map(t => [t.name, t]))
  const legacy = new Map<string, LegacyOption>()
  const taskOptions = { ...snapshot.taskOptions }
  if (!resources.size && !controllers.size) return { taskOptions, legacy }
  // 只读取以前版本留下的隐藏来源。即使原任务已改名，也可按仍有效的选项确认。
  const hidden = Array.isArray(snapshot.pendingSharedTaskIds) ? snapshot.pendingSharedTaskIds : []
  const order = new Set(Array.isArray(snapshot.taskOrder) ? snapshot.taskOrder : [])
  for (const id of new Set([...order, ...hidden])) {
    if (typeof id !== 'string' || !taskOptions[id]) continue
    const task = tasks.get(resolveMaaFWTaskName(id, tasks))
    if (task?.entry === 'MXU_PRETASK' || id.startsWith('__MXU_PRETASK__')) continue
    const own = closure(task?.option ?? [])
    const keep: Values = {}
    for (const [name, value] of Object.entries(taskOptions[id])) {
      if (own.has(name) || (!resources.has(name) && !controllers.has(name))) {
        keep[name] = value
        continue
      }
      const scopes: SharedScope[] = []
      if (resources.has(name) && !Object.hasOwn(snapshot.resourceOptions ?? {}, name))
        scopes.push('resourceOptions')
      if (controllers.has(name) && !Object.hasOwn(snapshot.controllerOptions ?? {}, name))
        scopes.push('controllerOptions')
      if (!scopes.length) continue
      if (!legacy.has(name)) legacy.set(name, { name, scopes, choices: [] })
      const choices = legacy.get(name)!.choices
      const key = signature(value)
      if (!choices.some(choice => signature(choice.value) === key)) {
        choices.push({ id, value })
      }
    }
    if (!order.has(id)) delete taskOptions[id]
    else taskOptions[id] = keep
  }
  return { taskOptions, legacy }
}

/** 预设只补充本账号尚未设置的值。 */
export function keepSharedOptions(
  next: MaaFWTaskSnapshot,
  current: MaaFWTaskSnapshot
): MaaFWTaskSnapshot {
  const result = { ...next }
  for (const key of ['resourceOptions', 'controllerOptions'] as const) {
    const values = { ...next[key], ...current[key] }
    if (Object.keys(values).length) result[key] = values
  }
  return result
}
