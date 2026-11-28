<template>
  <div class="studio">
    <h1>口播工作台</h1>
    <div class="columns">
      <form class="panel editor" @submit.prevent="generate">
        <h2><label for="source-copy">原文案</label></h2>
        <el-input id="source-copy" v-model="source" type="textarea" :rows="14" resize="vertical"
          :readonly="busy" placeholder="粘贴你想修改的口播稿…" />
        <label class="preferences" for="rewrite-preferences">修改要求 <small>选填</small></label>
        <el-input id="rewrite-preferences" v-model="requirements" :readonly="busy"
          placeholder="例如：面向初学者，时长控制在 60 秒内" />
        <el-button native-type="submit" type="primary" size="large" :loading="busy" :disabled="!source.trim()">
          {{ busy ? '正在生成' : '生成推荐文案' }}
        </el-button>
      </form>
      <section class="results" aria-live="polite" :aria-busy="busy">
        <h2>推荐文案</h2>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <p v-if="busy" class="hint">正在根据原文撰写三个版本…</p>
        <p v-else-if="!drafts.length && !error" class="hint">输入原文并生成后，可在这里对比三份口播稿和推荐原因。</p>
        <article v-for="draft in drafts" :key="draft.title" class="panel draft">
          <header><h3>{{ draft.title }}</h3><el-button text @click="copy(draft.script)">复制文案</el-button></header>
          <p class="script">{{ draft.script }}</p>
          <div class="reason"><strong>推荐原因</strong><p>{{ draft.reason }}</p></div>
        </article>
      </section>
    </div>
  </div>
</template>

<script setup>
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { scriptGenerationApi } from '@/api/scriptGeneration'

const source = ref('')
const requirements = ref('')
const drafts = ref([])
const busy = ref(false)
const error = ref('')

watch([source, requirements], () => {
  drafts.value = []
  error.value = ''
})

async function generate() {
  if (busy.value || !source.value.trim()) return
  busy.value = true
  error.value = ''
  try {
    const response = await scriptGenerationApi.recommend(source.value, requirements.value)
    drafts.value = response.data
  } catch (cause) {
    error.value = cause.sessionRecoveryMessage || cause.response?.data?.msg || cause.response?.data?.message || '生成失败，请重试'
  } finally {
    busy.value = false
  }
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('文案已复制')
  } catch {
    ElMessage.warning('复制失败，请选中正文后手动复制')
  }
}
</script>

<style scoped>
.studio { max-width: 1440px; margin: 0 auto; color: var(--el-text-color-primary); }
h1 { margin: 0 0 24px; font-size: clamp(26px, 3vw, 36px); }
h2 { margin: 0 0 18px; font-size: 20px; }
h3 { margin: 0; font-size: 17px; }
.columns { display: grid; grid-template-columns: minmax(0, 4fr) minmax(0, 5fr); gap: 24px; align-items: start; }
.panel, .hint { padding: 24px; border: 1px solid var(--el-border-color-light); border-radius: 16px; background: var(--el-bg-color); }
.preferences { display: block; margin: 22px 0 8px; font-weight: 600; }
small, .hint { color: var(--el-text-color-secondary); }
.editor > .el-button { margin-top: 20px; }
.editor :deep(textarea) { line-height: 1.8; }
.results { min-width: 0; }
.hint, .error { margin: 0 0 16px; line-height: 1.7; }
.error { color: var(--el-color-danger); }
.draft + .draft { margin-top: 16px; }
.draft header { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.script, .reason p { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.8; }
.reason { padding: 14px 16px; border-radius: 8px; background: var(--el-fill-color-light); font-size: 14px; }
.reason p { margin: 4px 0 0; }
@media (max-width: 800px) { .columns { grid-template-columns: 1fr; } }
</style>
