<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'

interface Schedule {
  now: number; source: string; status: string; eventId: string | null; boss: string | null
  end: number | null; close: number | null; resultClose: number | null
  remaining: number; override: boolean; tableVersion: string | null
}
type Action = 'start' | 'switch' | 'end' | 'clear'
interface Command { action: Action; operationId: string; expectedEventId: string | null; boss?: string; durationSeconds?: number }
const props = defineProps<{ api: <T>(url: string, options?: RequestInit) => Promise<T> }>()
const data = ref<Schedule | null>(null), boss = ref('giganticRaidBoss_00016_01')
const busy = ref(false), error = ref(''), message = ref(''), pending = ref<Command | null>(null)
const tick = ref(Date.now()), synced = ref(Date.now())
let timer: ReturnType<typeof setInterval> | undefined
let polls = 0
const labels: Record<string, string> = { open: '开放中', pause: '结算中', close: '结果期', idle: '暂无场次' }
const remaining = computed(() => Math.max(0, (data.value?.remaining ?? 0) - Math.floor((tick.value - synced.value) / 1000)))
const duration = computed(() => `${Math.floor(remaining.value / 60)} 分 ${remaining.value % 60} 秒`)
function apply(value: Schedule) { data.value = value; synced.value = Date.now() }
async function refresh() {
  if (busy.value) return
  try { apply(await props.api<Schedule>('/admin/gigantic')); error.value = '' }
  catch (err) { error.value = (err as Error).message }
}
async function run(action?: Action) {
  if (busy.value || !data.value) return
  if (!pending.value) {
    if (!action) return
    pending.value = { action, operationId: crypto.randomUUID().replaceAll('-', ''), expectedEventId: data.value.eventId,
      ...(['start', 'switch'].includes(action) ? { boss: boss.value, durationSeconds: 1800 } : {}) }
  }
  busy.value = true; error.value = ''; message.value = ''
  try {
    apply(await props.api<Schedule>('/admin/gigantic', { method: 'POST', body: JSON.stringify(pending.value) }))
    pending.value = null; message.value = '操作已保存，游戏内活动图标会在下次轮询时更新。'
  } catch (err) { error.value = (err as Error).message }
  finally { busy.value = false }
}
async function reread() { pending.value = null; await refresh() }
onMounted(() => {
  refresh()
  timer = setInterval(() => { tick.value = Date.now(); if (++polls % 5 === 0 && !pending.value) refresh() }, 1000)
})
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <section class="panel gigantic-panel" aria-labelledby="gigantic-title">
    <div class="panel-heading"><div><h2 id="gigantic-title">本地巨恶热控</h2><p>正常报名与出击；每次开场生成独立活动，不改积分或 F11 模拟。</p></div><span class="environment-badge">本地测试服</span></div>
    <p v-if="!data">正在读取场次…</p>
    <template v-else>
      <dl class="detail-list">
        <div><dt>场次来源</dt><dd>{{ data.override ? '管理员热控' : '自动排期' }} · {{ labels[data.status] }}</dd></div>
        <div><dt>本阶段剩余</dt><dd aria-live="off">{{ duration }}</dd></div>
        <div><dt>活动 ID</dt><dd class="mono">{{ data.eventId || '—' }}</dd></div>
        <div><dt>当前首领</dt><dd>{{ data.boss || '—' }}</dd></div>
        <div v-if="data.tableVersion"><dt>首领表版本</dt><dd class="mono">{{ data.tableVersion.slice(0, 12) }}</dd></div>
      </dl>
      <div class="gigantic-actions">
        <label for="gigantic-boss">下场首领</label>
        <select id="gigantic-boss" v-model="boss" :disabled="busy || !!pending">
          <option value="giganticRaidBoss_00016_01">大玄武教经</option>
          <option value="giganticRaidBoss_00016_02">大菩仁</option>
        </select>
        <button class="primary-button" :disabled="busy || !!pending || ['open', 'pause'].includes(data.status)" @click="run('start')">开 30 分钟场</button>
        <button class="secondary-button" :disabled="busy || !!pending || !data.eventId" @click="run('switch')">切换首领并开新场</button>
        <button class="secondary-button" :disabled="busy || !!pending || data.status !== 'open'" @click="run('end')">立即结束，进入结果期</button>
        <button class="secondary-button" :disabled="busy || !!pending || !data.override" @click="run('clear')">恢复自动排期</button>
      </div>
      <p class="muted-text">新号须完成主城基础引导（建设、收获、编队、物语权限）。切换会封存旧场；已获得的目标奖励权益保留。完整期末发奖另行接入。</p>
    </template>
    <p v-if="message" role="status">{{ message }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="gigantic-actions"><button v-if="pending" class="secondary-button" :disabled="busy" @click="run()">重试同一操作</button><button class="text-button" :disabled="busy" @click="reread()">重新读场次</button></div>
  </section>
</template>

<style scoped>
.gigantic-panel { padding: 24px; }
.gigantic-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; margin: 20px 0; }
select { padding: 10px; border: 1px solid #c9d2c9; border-radius: 6px; background: white; }
dd { overflow-wrap: anywhere; }
</style>
