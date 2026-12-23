export interface ShiftState {
  format: number
  startedAt: string
  source: string
  repositoryId: string
  model: string | null
  worker: { executable: string; profile: string; model: string } | null
  intervalMs: number
  durationMs: number
  pendingSlot: number | null
  completedSlots: number[]
  history: unknown[]
  issues: Record<string, unknown>
  recoveries: unknown[]
  errors: unknown[]
  status: string
}
export function initialShift(options: {
  source: string
  model?: string
  worker?: { executable: string; profile: string; model: string }
  intervalMs: number
  durationMs: number
  startedAt?: string
}): ShiftState
export function atomicJson(path: string, value: unknown): void
export function repositoryIdentity(source: string): string
