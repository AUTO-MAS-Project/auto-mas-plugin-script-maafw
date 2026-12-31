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
export type Candidates = Map<string, { id: string; value: MaaFWTaskOptionValue }[]>

// 未勾选的旧任务可能仍是共享设置的来源，新增和复制都不能复用它的编号。
export function occupiedTaskIds(snapshot: MaaFWTaskSnapshot) {
  return new Set([...snapshot.taskOrder, ...(snapshot.pendingSharedTaskIds ?? [])])
}

export function wouldLoseCandidates(conflicts: Candidates, removedId?: string) {
  if (removedId === undefined) return conflicts.size > 0
  return [...conflicts.values()].some(items => items.some(item => item.id === removedId))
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

// 和 scoped_options.split_options 一样，只迁移非任务自有的值。旧版本的空输入
// 不盖过唯一已填值。不同来源有冲突时保留原任务值，在弹窗里按来源选取。
export function splitOptions(
  snapshot: MaaFWTaskSnapshot,
  preview: MaaFWInterfacePreviewData,
  stripAll = false
) {
  const options = new Map((preview.options ?? []).map(o => [o.name, o]))
  const closure = (roots: string[]) => collectOptionClosure(options, roots)
  const resources = closure((preview.resources ?? []).flatMap(r => r.option ?? []))
  const controllers = closure((preview.controllers ?? []).flatMap(c => c.option ?? []))
  const conflicts: Candidates = new Map()
  if (!resources.size && !controllers.size) return { snapshot, conflicts }
  const own = new Map(preview.tasks.map(t => [t.name, t]))
  const copy = { ...snapshot, taskOptions: { ...snapshot.taskOptions } }
  const legacy: Candidates = new Map()
  for (const id of occupiedTaskIds(snapshot)) {
    const task = own.get(resolveMaaFWTaskName(id, own))
    if (!task || task.entry === 'MXU_PRETASK' || !snapshot.taskOptions[id]) continue
    const local = closure(task.option ?? [])
    const keep: Values = {}
    for (const [name, value] of Object.entries(snapshot.taskOptions[id])) {
      if (local.has(name) || (!resources.has(name) && !controllers.has(name))) {
        keep[name] = value
        continue
      }
      if (stripAll) continue
      if (!legacy.has(name)) legacy.set(name, [])
      legacy.get(name)!.push({ id, value })
    }
    copy.taskOptions[id] = keep
  }
  for (const [key, names] of [
    ['resourceOptions', resources],
    ['controllerOptions', controllers],
  ] as const) {
    const values = { ...snapshot[key] }
    for (const [name, items] of legacy) {
      if (!names.has(name) || Object.hasOwn(values, name)) continue
      const filled = items.filter(({ value }) => {
        if (value == null) return false
        return typeof value === 'string' || Array.isArray(value) ||
          Object.values(value).some(v => v !== '')
      })
      if (!filled.length) continue
      const signature = (v: MaaFWTaskOptionValue) =>
        JSON.stringify(typeof v === 'object' && !Array.isArray(v) ? Object.entries(v).sort() : v)
      const first = signature(filled[0].value)
      if (filled.every(item => signature(item.value) === first)) {
        values[name] = filled[0].value
      } else {
        conflicts.set(name, filled)
        for (const { id, value } of items) copy.taskOptions[id][name] = value
      }
    }
    if (Object.keys(values).length) copy[key] = values
  }
  return { snapshot: copy, conflicts }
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
