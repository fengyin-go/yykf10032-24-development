/** 当前操作班组：按标签页保存，刷新后保留；不同会话可各自使用甲班/乙班身份。 */
const DEFAULT_TEAM = '保养甲班'
const STORAGE_KEY = 'ops.currentTeam'

function readTeam(): string {
  try {
    return window.sessionStorage.getItem(STORAGE_KEY)?.trim() || DEFAULT_TEAM
  } catch {
    return DEFAULT_TEAM
  }
}

export function currentTeam(): string {
  return readTeam()
}

export function setCurrentTeam(team: string): string {
  const normalized = team.trim() || DEFAULT_TEAM
  try {
    window.sessionStorage.setItem(STORAGE_KEY, normalized)
  } catch {
    /* 隐私模式下 sessionStorage 不可用时退回默认班组 */
  }
  return normalized
}
