import { request } from './client'
import { moduleMeta } from '@/data/modules'
import { currentTeam } from './session'
import type {
  ActionResult,
  EntryRow,
  IntakeRow,
  OverviewResult,
  PageResult,
} from '@/data/types'

export { moduleMeta }

type ActionContext = {
  team?: string
  intakeNo?: string
  confirmationId?: string
  [key: string]: string | undefined
}

function identityHeaders(context: ActionContext = {}): Record<string, string> {
  const team = (context.team ?? currentTeam()).trim()
  const headers: Record<string, string> = {}
  if (team) headers['X-Team'] = team
  if (context.intakeNo) headers['X-Intake-No'] = context.intakeNo
  if (context.confirmationId) headers['X-Confirmation-Id'] = context.confirmationId
  return headers
}

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  context: ActionContext = {},
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    headers: identityHeaders(context),
    body: JSON.stringify({
      action,
      ...(context.team ? { team: context.team } : {}),
      ...(context.intakeNo ? { intake_no: context.intakeNo } : {}),
      ...(context.confirmationId ? { confirmation_id: context.confirmationId } : {}),
    }),
  })
  return await response.json()
}

export async function listIntakes(params: Record<string, string> = {}): Promise<IntakeRow[]> {
  const query = new URLSearchParams(params).toString()
  const response = await request(`/api/repair-intakes?${query}`)
  if (!response.ok) throw new Error('整修受理台账读取失败')
  return await response.json()
}

export async function getIntake(
  intakeNo: string,
  team = currentTeam(),
): Promise<IntakeRow> {
  const query = new URLSearchParams({ team }).toString()
  const response = await request(`/api/repair-intakes/${encodeURIComponent(intakeNo)}?${query}`)
  if (!response.ok) throw new Error(`整修受理号 ${intakeNo} 读取失败`)
  return await response.json()
}

export async function runIntakeAction(
  intakeNo: string,
  action: string,
  context: ActionContext = {},
): Promise<ActionResult> {
  const response = await request(`/api/repair-intakes/${encodeURIComponent(intakeNo)}/actions`, {
    method: 'POST',
    headers: identityHeaders(context),
    body: JSON.stringify({
      action,
      ...(context.team ? { team: context.team } : {}),
    }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
