import type { GradingStage } from './types'

export const stageLabel: Record<GradingStage['stage'], string> = {
  sql_audit: 'SQL 静态审查',
  requirement: '题目要求核对',
  execution: '沙箱执行',
  quality: '代码规范',
  image_match: '预期结果比对',
}
