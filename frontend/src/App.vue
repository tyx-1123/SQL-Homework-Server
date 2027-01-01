<script setup lang="ts">
import { onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { AUTH_EXPIRED_EVENT } from './api/http'

const router = useRouter()

function handleExpired() {
  router.replace({ name: 'login' })
}

onMounted(() => window.addEventListener(AUTH_EXPIRED_EVENT, handleExpired))
onBeforeUnmount(() => window.removeEventListener(AUTH_EXPIRED_EVENT, handleExpired))
</script>

<template>
  <router-view />
</template>
