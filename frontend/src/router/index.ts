import { createRouter, createWebHashHistory } from 'vue-router'
import { useAuth } from '../stores/auth'
import type { Role } from '../types'

const home: Record<Role, string> = {
  student: '/student/assignments',
  teacher: '/admin/dashboard',
  admin: '/admin/operations',
}

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/login', name: 'login', component: () => import('../views/LoginView.vue') },
    {
      path: '/',
      component: () => import('../layouts/AppLayout.vue'),
      children: [
        // ===== 学生端 =====
        { path: 'student/classes', name: 'student-classes', component: () => import('../views/student/MyClassView.vue'), meta: { role: 'student', title: '我的班级' } },
        { path: 'student/attendance', component: () => import('../views/AttendanceView.vue'), meta: { role: 'student', title: '课堂签到', classShell: true } },
        { path: 'student/resources', component: () => import('../views/ResourcesView.vue'), meta: { role: 'student', title: '教学资源', classShell: true } },
        { path: 'student/assignments', name: 'student-assignments', component: () => import('../views/student/AssignmentListView.vue'), meta: { role: 'student', title: '平时作业' } },
        { path: 'student/projects', component: () => import('../views/ProjectsView.vue'), meta: { role: 'student', title: '大作业' } },
        { path: 'student/assignments/:id', name: 'student-workspace', component: () => import('../views/student/WorkspaceView.vue'), meta: { role: 'student', title: '作业详情' } },
        { path: 'student/submissions', name: 'student-submissions', component: () => import('../views/student/SubmissionsView.vue'), meta: { role: 'student', title: '提交记录' } },
        { path: 'student/grades', name: 'student-grades', component: () => import('../views/student/GradesView.vue'), meta: { role: 'student', title: '成绩与导出' } },

        // ===== 教师端 =====
        { path: 'admin/dashboard', name: 'admin-dashboard', component: () => import('../views/admin/DashboardView.vue'), meta: { role: 'teacher', title: '工作台' } },
        { path: 'admin/attendance', component: () => import('../views/AttendanceView.vue'), meta: { role: 'teacher', title: '课堂签到', classShell: true } },
        { path: 'admin/resources', component: () => import('../views/ResourcesView.vue'), meta: { role: 'teacher', title: '教学资源', classShell: true } },
        { path: 'admin/assignments', name: 'admin-assignments', component: () => import('../views/admin/AssignmentsView.vue'), meta: { role: 'teacher', title: '作业管理' } },
        { path: 'admin/reviews', name: 'admin-reviews', component: () => import('../views/admin/ReviewListView.vue'), meta: { role: 'teacher', title: '提交批阅' } },
        { path: 'admin/reviews/:id', name: 'admin-review-detail', component: () => import('../views/admin/ReviewDetailView.vue'), meta: { role: 'teacher', title: '批阅详情' } },
        { path: 'admin/projects', component: () => import('../views/ProjectsView.vue'), meta: { role: 'teacher', title: '大作业管理' } },
        { path: 'admin/exports', name: 'admin-exports', component: () => import('../views/admin/ExportView.vue'), meta: { role: 'teacher', title: '导出中心' } },
        { path: 'admin/students', name: 'admin-students', component: () => import('../views/admin/StudentsView.vue'), meta: { role: 'teacher', title: '学生与班级' } },
        { path: 'admin/stats', name: 'admin-stats', component: () => import('../views/admin/StatsView.vue'), meta: { role: 'teacher', title: '统计报表' } },

        // ===== 平台管理 =====
        { path: 'admin/operations', name: 'admin-operations', component: () => import('../views/admin/OperationsView.vue'), meta: { role: 'admin', title: '运行状态' } },
        { path: 'admin/users', name: 'admin-users', component: () => import('../views/admin/UsersView.vue'), meta: { role: 'admin', title: '用户管理' } },
        { path: 'admin/classes', name: 'admin-classes', component: () => import('../views/admin/ClassOwnersView.vue'), meta: { role: 'admin', title: '班级分配' } },
        { path: 'admin/settings', name: 'admin-settings', component: () => import('../views/admin/SettingsView.vue'), meta: { role: 'admin', title: '系统设置' } },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach(async (to) => {
  const { state, isPlatformAdmin, bootstrap } = useAuth()
  if (!state.ready) await bootstrap()
  if (to.name === 'login') return true
  if (!state.user) return { name: 'login', query: { redirect: to.fullPath } }
  const role = state.user.role
  if (role === 'admin' && !isPlatformAdmin.value) return { name: 'login' }
  if (to.meta.role !== role) return home[role]
  return true
})

export default router
