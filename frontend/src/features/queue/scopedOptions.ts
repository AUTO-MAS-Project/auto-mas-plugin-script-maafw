import type {
  MaaFWInterfacePreviewData,
  MaaFWTaskOptionValue,
  MaaFWTaskSnapshot,
} from '../../shared/types'
import { collectOptionClosure } from './maafwGlobalOptions'
import { resolveMaaFWTaskName } from './maafwTaskInstance'

export type Scope = 'globalOptions' | 'resourceOptions' | 'controllerOptions'
export type Values = Record<string, MaaFWTaskOptionValue>
export type MaskedScopes = Partial<Record<Scope, Record<string, string[]>>>
export type Candidates = Map<string, { id: string; value: MaaFWTaskOptionValue }[]>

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
  for (const id of snapshot.taskOrder) {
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

export function keepSharedOptions(next: MaaFWTaskSnapshot, current: MaaFWTaskSnapshot) {
  return {
    ...next,
    resourceOptions: current.resourceOptions,
    controllerOptions: current.controllerOptions,
  }
}
