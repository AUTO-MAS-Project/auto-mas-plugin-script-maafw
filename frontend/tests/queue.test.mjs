import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { readdirSync, readFileSync } from 'node:fs'
import test from 'node:test'

// 源码按打包器的写法引入，不带扩展名
const src = new URL('../src/', import.meta.url).href
registerHooks({
  resolve: (specifier, context, next) =>
    next(
      specifier.startsWith('.') && context.parentURL?.startsWith(src)
        ? `${specifier}.ts`
        : specifier,
      context
    ),
})

const { optionDraftKey, retainDraftsForUnchangedFields } = await import(
  '../src/features/queue/optionDrafts.ts'
)
const { splitOptions, keepSharedOptions, occupiedTaskIds, taskFallbacks, wouldLoseCandidates } = await import(
  '../src/features/queue/scopedOptions.ts'
)
const { normalizeTaskSnapshot, duplicateMaaFWQueuedTask } = await import('../src/features/queue/maafwTaskSnapshot.ts')
const { buildMaaFWTaskInstanceIds } = await import('../src/features/queue/maafwTaskInstance.ts')
const { findMaaFWCheckboxCountViolations, effectiveMaaFWInputFieldValue } = await import(
  '../src/features/queue/maafwOptionValues.ts'
)

test('资源子选项只存一份，空队列和替换队列保留本账号设置', () => {
  const preview = {
    resources: [{ option: ['login'] }], controllers: [{ option: ['speed'] }],
    options: [
      { name: 'login', cases: [{ option: ['key'] }] },
      { name: 'key', cases: [] }, { name: 'speed', cases: [] },
    ],
    tasks: [{ name: 'start' }, { name: 'daily' }, { name: 'own', option: ['speed'] }],
  }
  const old = {
    taskOrder: ['start', 'daily', 'own'], taskChecked: {},
    taskOptions: {
      start: { key: { token: 'a' }, speed: { ms: '0' } },
      daily: { key: { token: '' } }, own: { speed: { ms: '500' } },
    },
  }
  const saved = normalizeTaskSnapshot(old, preview)
  assert.deepEqual(saved.resourceOptions, { key: { token: 'a' } })
  assert.deepEqual(saved.controllerOptions, { speed: { ms: '0' } })
  assert.deepEqual(saved.taskOptions.own, old.taskOptions.own)
  assert.deepEqual(saved.taskOptions.start, {})
  const hidden = normalizeTaskSnapshot({ ...old, taskChecked: { start: false } }, preview)
  assert.deepEqual(hidden.taskOrder, ['daily', 'own'])
  assert.deepEqual(hidden.resourceOptions, saved.resourceOptions)
  assert.deepEqual(hidden.controllerOptions, saved.controllerOptions)
  assert.equal(hidden.taskOptions.start, undefined)
  const empty = normalizeTaskSnapshot({ ...saved, taskOrder: [] }, preview)
  assert.deepEqual(keepSharedOptions(old, empty).resourceOptions, saved.resourceOptions)
  old.taskOptions.daily.key.token = 'b'
  const conflict = splitOptions(old, preview)
  assert.deepEqual(conflict.conflicts.get('key').map(o => o.id), ['start', 'daily'])
  assert.deepEqual(conflict.snapshot.taskOptions.daily, old.taskOptions.daily)
  assert.deepEqual(splitOptions(old, preview, true).snapshot.taskOptions.daily, {})
  const pending = normalizeTaskSnapshot({ ...old, taskChecked: { start: false } }, preview)
  const again = normalizeTaskSnapshot({ ...pending, keepUnchecked: true }, preview)
  assert.deepEqual(again.taskOrder, ['daily', 'own'])
  const { conflicts } = splitOptions(again, preview)
  assert.equal(conflicts.get('key').length, 2)
  assert.equal(wouldLoseCandidates(conflicts), true)
  assert.equal(wouldLoseCandidates(conflicts, 'daily'), true)
  assert.equal(wouldLoseCandidates(conflicts, 'own'), false)
  const resolved = normalizeTaskSnapshot({ ...again, resourceOptions: saved.resourceOptions }, preview)
  assert.equal(wouldLoseCandidates(splitOptions(resolved, preview).conflicts), false)
  assert.equal(resolved.taskOptions.start, undefined)
  assert.deepEqual(resolved.resourceOptions, saved.resourceOptions)

  const id = 'daily__MAS_DUP__2'
  const duplicate = normalizeTaskSnapshot({
    taskOrder: ['daily', id], taskChecked: { daily: false },
    taskOptions: { daily: { speed: { ms: '10' } }, [id]: { speed: { ms: '20' } } },
  }, preview)
  assert.deepEqual(duplicate.pendingSharedTaskIds, ['daily'])
  const added = buildMaaFWTaskInstanceIds('daily', 2, occupiedTaskIds(duplicate))
  assert.equal(new Set(['daily', id, ...added]).size, 4)
  const copy = duplicateMaaFWQueuedTask(duplicate, id, 'daily')
  assert.notEqual(copy.taskId, 'daily')
  const after = normalizeTaskSnapshot(copy.snapshot, preview)
  assert.deepEqual(after.taskOptions.daily.speed, { ms: '10' })
  assert.equal(splitOptions(after, preview).conflicts.has('speed'), true)
})

test('任务编辑使用当前资源和控制器的有效值，不把继承值写成局部覆盖', () => {
  const options = new Map([['speed', { name: 'speed', cases: [] }]])
  const snapshot = {
    resourceOptions: { speed: { ms: '20' } },
    controllerOptions: { speed: { ms: '0' } },
    taskOptions: { daily: {} },
  }
  const shared = taskFallbacks(snapshot, options, ['speed'], ['speed'])
  const input = { name: 'ms', pipelineType: 'int', default: '10' }
  assert.equal(effectiveMaaFWInputFieldValue(input, shared.speed), '0')
  assert.deepEqual(snapshot.taskOptions.daily, {})
  assert.deepEqual(taskFallbacks(snapshot, options, ['speed'], []), snapshot.resourceOptions)
  assert.deepEqual(taskFallbacks(snapshot, options, [], []), {})
})
const { buildMaaFWQueueReplacement, countMaaFWQueueReplacementImports, describeMaaFWQueueSource } =
  await import('../src/features/queue/maafwQueueSource.ts')
const { markMaaFWTasksSeen, resolveMaaFWNewTaskNames } = await import(
  '../src/features/queue/maafwTaskChanges.ts'
)

test('别处保存后，只丢掉已存值变了的字段的草稿', () => {
  const kept = optionDraftKey('账号', '等级')
  const dropped = optionDraftKey('账号', '名字')
  const drafts = { [kept]: 'abc', [dropped]: '新名字' }
  assert.deepEqual(
    retainDraftsForUnchangedFields(
      drafts,
      { 账号: { 等级: '1', 名字: '旧' }, 模式: 'a' },
      { 账号: { 等级: '1', 名字: '新名字' }, 模式: 'b' }
    ),
    { [kept]: 'abc' }
  )
  assert.deepEqual(retainDraftsForUnchangedFields(drafts, {}, {}), drafts)
})

const option = (name, fields) => ({
  name,
  type: 'select',
  controller: [],
  resource: [],
  cases: [],
  inputs: [],
  ...fields,
})

test('子选项里的勾选数不合规也算，没展开的不算', () => {
  const options = [
    option('外层', {
      cases: [
        { name: '开', option: ['内层'] },
        { name: '关', option: [] },
      ],
    }),
    option('内层', { type: 'checkbox', minCount: 2, cases: [{ name: 'A', option: [] }, { name: 'B', option: [] }] }),
  ]
  const map = new Map(options.map(item => [item.name, item]))
  const find = values =>
    findMaaFWCheckboxCountViolations(['外层'], map, values, {
      controllerName: 'c',
      resourceName: 'r',
    }).map(item => item.name)
  assert.deepEqual(find({ 外层: '开', 内层: ['A'] }), ['内层'])
  assert.deepEqual(find({ 外层: '开', 内层: ['A', 'B'] }), [])
  assert.deepEqual(find({ 外层: '关', 内层: ['A'] }), [])
})

test('前置任务能从来源带过来；已有同一个时留自己的，不计入导入数', () => {
  const pre = { name: 'pre', entry: 'MXU_PRETASK' }
  const daily = { name: 'daily', entry: 'Daily' }
  const tasks = new Map([pre, daily].map(task => [task.name, task]))
  const source = describeMaaFWQueueSource(
    {
      taskOrder: ['pre', 'daily', 'gone'],
      taskChecked: { pre: true, daily: true, gone: true },
      taskOptions: { pre: { 开关: '来源' } },
    },
    {
      taskByName: tasks,
      availableTaskByName: tasks,
      isManagedTask: () => false,
      passwordFields: new Map(),
      displayName: task => task.name,
    }
  )
  assert.equal(source.invalidCount, 1)
  const isPretask = id => id === 'pre'
  const empty = { taskOrder: [], taskChecked: {}, taskOptions: {} }
  const own = { taskOrder: ['pre'], taskChecked: { pre: true }, taskOptions: { pre: { 开关: '自己' } } }
  assert.equal(countMaaFWQueueReplacementImports(source, empty, isPretask), 2)
  assert.equal(countMaaFWQueueReplacementImports(source, own, isPretask), 1)
  const next = buildMaaFWQueueReplacement(source, own, isPretask, new Map())
  assert.deepEqual(next.taskOrder, ['pre', 'daily'])
  assert.deepEqual(next.taskOptions.pre, { 开关: '自己' })
})

test('第一次打开不标新任务，之后只标没见过的，键名沿用正式版', () => {
  const store = new Map()
  globalThis.localStorage = {
    getItem: key => store.get(key) ?? null,
    setItem: (key, value) => store.set(key, value),
  }
  assert.equal(resolveMaaFWNewTaskNames('id', ['A']).size, 0)
  assert.deepEqual([...store.keys()], ['maafw-seen-tasks:id'])
  assert.deepEqual([...resolveMaaFWNewTaskNames('id', ['A', 'B'])], ['B'])
  markMaaFWTasksSeen('id', ['B'])
  assert.equal(resolveMaaFWNewTaskNames('id', ['A', 'B']).size, 0)
})

test('六种语言的词条键一致', () => {
  const root = new URL('../../src/maafw_adapter/i18n/', import.meta.url)
  const [first, ...rest] = readdirSync(root)
    .filter(file => file.endsWith('.json'))
    .map(file => Object.keys(JSON.parse(readFileSync(new URL(file, root), 'utf8'))).sort())
  assert.equal(rest.length, 5)
  for (const keys of rest) assert.deepEqual(keys, first)
})
