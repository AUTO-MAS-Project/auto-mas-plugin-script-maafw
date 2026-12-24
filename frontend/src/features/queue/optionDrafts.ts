// 选项编辑器里还没提交的草稿（文本 / 数字 / 密码字段失焦或回车才提交）。
// 离开页面前要先把它们提交掉，提交不了（校验不过）的按未保存处理；编辑器在页面上可能有好几个
// （全局选项、任务选项、各层子选项），由页面提供一个登记处统一调度。

import { inject, onBeforeUnmount, provide, type InjectionKey } from 'vue'
import type { MaaFWTaskOptionValue } from '../../shared/types'
import { storedMaaFWInputFieldValue } from './maafwOptionValues'

/** 提交一个编辑器的全部草稿；还有没提交成的返回 false */
type FlushDrafts = () => Promise<boolean>

const optionDraftsKey: InjectionKey<Set<FlushDrafts>> = Symbol('MaaFW option drafts')

export function provideOptionDrafts() {
  const editors = new Set<FlushDrafts>()
  provide(optionDraftsKey, editors)
  return {
    // 每次提交都以当前的选项表为底拼整份值，必须等前一个存完再交下一个，否则后者会盖掉前者
    async flush() {
      let allCommitted = true
      for (const flushEditor of [...editors]) {
        if (!(await flushEditor())) allCommitted = false
      }
      return allCommitted
    },
  }
}

export function registerOptionDrafts(flush: FlushDrafts) {
  const editors = inject(optionDraftsKey)!
  editors.add(flush)
  onBeforeUnmount(() => editors.delete(flush))
}

/** 草稿键：`选项名\u0000字段名` */
export const optionDraftKey = (optionName: string, inputName: string) =>
  `${optionName}\u0000${inputName}`

export const parseOptionDraftKey = (key: string) => {
  const index = key.indexOf('\u0000')
  return { optionName: key.slice(0, index), inputName: key.slice(index + 1) }
}

/**
 * 选项值换了一份（保存后回读、配置恢复）时，只丢掉那些字段的已存值确实变了的草稿；
 * 字段没变的草稿留着，用户正在输入的内容不被别处的保存冲掉。
 */
export const retainDraftsForUnchangedFields = (
  drafts: Record<string, string>,
  previous: Record<string, MaaFWTaskOptionValue>,
  next: Record<string, MaaFWTaskOptionValue>
): Record<string, string> =>
  Object.fromEntries(
    Object.entries(drafts).filter(([key]) => {
      const { optionName, inputName } = parseOptionDraftKey(key)
      return (
        storedMaaFWInputFieldValue(previous[optionName], inputName) ===
        storedMaaFWInputFieldValue(next[optionName], inputName)
      )
    })
  )
