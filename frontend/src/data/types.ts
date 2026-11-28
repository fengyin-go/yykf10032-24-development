/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  intake_no?: string | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

export type IntakeRow = {
  id?: number
  '整修受理号': string
  '来源检查单'?: number
  '确认流水号'?: string
  '检查区域'?: string
  '检查项目'?: string
  '隐患描述'?: string
  '指派班组'?: string
  '领办班组'?: string
  '领办时间'?: string
  '整修状态'?: string
  '验收状态'?: string
  '验收时间'?: string
  '验收人'?: string
  '保养单id'?: number | null
  '保养状态'?: string
  '保养类型'?: string
  '保养内容'?: string
  '设备编号'?: string
  '可办理'?: boolean
  '当前班组'?: string
  '说明'?: string
  [field: string]: unknown
}

export type ActionResultWithIntake = ActionResult & {
  intake_no?: string | null
}
