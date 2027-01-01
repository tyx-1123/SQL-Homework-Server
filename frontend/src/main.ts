import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import './styles.css'
import { useAuth } from './stores/auth'

const app = createApp(App)
app.use(router)

// 先校验本地 token，再挂载，避免未登录状态下短暂渲染内部页面
useAuth()
  .bootstrap()
  .finally(() => app.mount('#app'))
