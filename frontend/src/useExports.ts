import { onBeforeUnmount } from 'vue'
import { exportApi } from './api'
import type { ExportJob } from './types'

export function useExports(onError: (message: string) => void) {
  const timers = new Set<number>()
  let stopped = false
  onBeforeUnmount(() => {
    stopped = true
    timers.forEach(id => window.clearTimeout(id))
    timers.clear()
  })

  return function follow(job: ExportJob, update: (value: ExportJob) => void) {
    const end = Date.now() + 180_000
    function next() {
      if (stopped) return
      if (Date.now() >= end) return onError('导出仍在处理中，请稍后刷新')
      const timer = window.setTimeout(async () => {
        timers.delete(timer)
        try {
          const current = await exportApi.detail(job.jobId)
          if (stopped) return
          update(current)
          if (current.status === 'done') return
          if (current.status === 'error') return onError('导出失败，请重试')
        } catch {
          // Temporary network errors are retried until the deadline.
        }
        next()
      }, 1800)
      timers.add(timer)
    }
    if (job.status === 'running' || job.status === 'queued') next()
  }
}
