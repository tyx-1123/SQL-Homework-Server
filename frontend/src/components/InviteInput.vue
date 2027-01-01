<script setup lang="ts">
const code = defineModel<string>({ required: true })
</script>

<template>
  <label class="field">
    <span class="field-label">班级邀请码</span>
    <input v-model.trim="code" class="input" required pattern="[A-Za-z0-9]{8}"
           autocomplete="off" autocapitalize="characters" :spellcheck="false"
           placeholder="8 位字母或数字，不区分大小写" title="请输入 8 位字母或数字组成的班级邀请码" />
  </label>
</template>

<style scoped>
input { text-transform: uppercase; letter-spacing: .16em; font-weight: 600; }
input::placeholder { letter-spacing: normal; font-weight: 400; }
</style>
