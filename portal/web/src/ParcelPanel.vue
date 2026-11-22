<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import Icon from './Icon.vue'

interface Recipient { id: string; name: string }
interface Reward { itemId: string; name: string; alias: string; label: string; iconUrl?: string }
interface DraftItem extends Reward { quantity: number | '' }
interface Preview { id: string; recipient: Recipient; items: (Reward & { quantity: number })[] }
interface Receipt { parcelId: string; recipient: Recipient; status: string }
const props = defineProps<{ api: <T>(url: string, options?: RequestInit) => Promise<T>; environment: string }>()

const roleQuery = ref(''), rewardQuery = ref(''), category = ref('全部')
const roleInput = ref<HTMLInputElement>(), recipient = ref<Recipient | null>(null)
const players = ref<Recipient[]>([]), catalog = ref<Reward[]>([]), draft = ref<DraftItem[]>([])
const unreadableIcons = ref(new Set<string>())
const preview = ref<Preview | null>(null), receipt = ref<Receipt | null>(null)
const loading = ref(true), finding = ref(false), searched = ref(false), busy = ref(false)
const roleError = ref(''), catalogError = ref(''), error = ref('')
let searchTimer: ReturnType<typeof setTimeout> | undefined
let searchRevision = 0

const editing = computed(() => !preview.value && !receipt.value && !busy.value)
const selected = computed(() => new Set(draft.value.map(item => item.itemId)))
const results = computed(() => {
  const query = rewardQuery.value.trim().toLowerCase()
  return catalog.value.filter(item => {
    const matchesCategory = category.value === '全部'
      || (category.value === '消耗品' ? item.label === '消耗品' : item.label !== '消耗品')
    const words = [item.name, item.label, item.alias, item.itemId]
    return matchesCategory && words.some(word => word.toLowerCase().includes(query))
  })
})
const hasIcon = (item: Reward) => !!item.iconUrl && !unreadableIcons.value.has(item.itemId)
const missingIcons = computed(() => results.value.filter(item => !hasIcon(item)).length)
const canPreview = computed(() => !!recipient.value && draft.value.length > 0 && draft.value.every(item =>
  typeof item.quantity === 'number' && Number.isInteger(item.quantity) && item.quantity >= 1 && item.quantity <= 2147483647))
const format = (value: number) => value.toLocaleString('zh-CN')

async function loadCatalog() {
  loading.value = true
  catalogError.value = ''
    unreadableIcons.value.clear()
  try { catalog.value = await props.api<Reward[]>('/admin/parcels/catalog') }
  catch (err) { catalogError.value = (err as Error).message }
  finally { loading.value = false }
}

watch(roleQuery, value => {
  clearTimeout(searchTimer)
  const revision = ++searchRevision
  const query = value.trim()
  roleError.value = ''
  players.value = []
  searched.value = false
  finding.value = !!query
  if (!query) return
  searchTimer = setTimeout(async () => {
    try {
      const found = await props.api<Recipient[]>('/admin/parcels/players?search=' + encodeURIComponent(query))
      if (revision === searchRevision) { players.value = found; searched.value = true }
    } catch (err) {
      if (revision === searchRevision) roleError.value = (err as Error).message
    } finally {
      if (revision === searchRevision) finding.value = false
    }
  }, 220)
})

function chooseRole(role: Recipient) {
  recipient.value = role
  roleQuery.value = ''
  error.value = ''
}

async function changeRole() {
  recipient.value = null
  await nextTick()
  roleInput.value?.focus()
}

function addReward(reward: Reward) {
  draft.value.push({ ...reward, quantity: 1 })
  error.value = ''
}

async function showPreview() {
  if (!canPreview.value || !recipient.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    preview.value = await props.api<Preview>('/admin/parcels/preview', {
      method: 'POST',
      body: JSON.stringify({
        playerId: recipient.value.id,
        items: draft.value.map(({ itemId, quantity }) => ({ itemId, quantity })),
      }),
    })
  } catch (err) { error.value = (err as Error).message }
  finally { busy.value = false }
}

async function send() {
  if (!preview.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    receipt.value = await props.api<Receipt>('/admin/parcels/send', {
      method: 'POST', body: JSON.stringify({ previewId: preview.value.id }),
    })
    preview.value = null
    draft.value = []
  } catch (err) { error.value = (err as Error).message }
  finally { busy.value = false }
}

onMounted(loadCatalog)
onUnmounted(() => { clearTimeout(searchTimer); searchRevision++ })
</script>

<template>
  <div class="parcel-layout">
    <div class="parcel-inputs">
      <section class="panel parcel-section" aria-labelledby="parcel-role-title">
        <div class="parcel-heading"><Icon name="users" :size="19" /><h2 id="parcel-role-title">收件角色</h2></div>
        <div v-if="recipient" class="parcel-recipient">
          <div class="recipient-avatar"><Icon name="users" :size="20" /></div>
          <span><strong>{{ recipient.name }}</strong><small>{{ recipient.id }}</small></span>
          <button class="text-button" type="button" :disabled="!editing" @click="changeRole">更换</button>
        </div>
        <template v-else>
          <label class="parcel-search" for="parcel-role-query">
            <Icon name="search" :size="17" />
            <input id="parcel-role-query" ref="roleInput" v-model="roleQuery" autocomplete="off"
                   maxlength="64" placeholder="按角色名或 ID 搜索" aria-label="按角色名或 ID 搜索"
                   :disabled="!editing" />
          </label>
          <p v-if="roleError" class="parcel-error" role="alert">{{ roleError }}</p>
          <p v-else-if="finding" class="parcel-state" role="status">正在搜索角色…</p>
          <p v-else-if="searched && !players.length" class="parcel-state" role="status">未找到符合条件的角色</p>
          <ul v-if="players.length" class="parcel-roles">
            <li v-for="role in players" :key="role.id">
              <button type="button" @click="chooseRole(role)">
                <span><strong>{{ role.name }}</strong><small>{{ role.id }}</small></span>
                <span class="role-choose">选择 <Icon name="arrow" :size="14" /></span>
              </button>
            </li>
          </ul>
        </template>
      </section>

      <section class="panel parcel-section" aria-labelledby="parcel-catalog-title">
        <div class="parcel-heading"><Icon name="grid" :size="19" /><h2 id="parcel-catalog-title">奖励目录</h2><span v-if="!loading && !catalogError" class="catalog-count">{{ results.length }} 种</span></div>
        <label class="parcel-search" for="parcel-reward-query">
          <Icon name="search" :size="17" />
          <input id="parcel-reward-query" v-model="rewardQuery" placeholder="搜索道具名称或编号"
                 autocomplete="off" aria-label="搜索道具名称或编号" />
        </label>
        <div class="parcel-filters" aria-label="奖励分类">
          <button v-for="kind in ['全部', '基础奖励', '消耗品']" :key="kind" type="button"
                  :aria-pressed="category === kind" @click="category = kind">{{ kind }}</button>
        </div>
        <p v-if="!loading && !catalogError && missingIcons" class="parcel-icon-note">
          当前结果有 {{ missingIcons }} 项缺少网页图标，游戏收件箱也使用这些图片。
        </p>
        <p v-if="loading" class="parcel-state" role="status">正在加载道具…</p>
        <p v-else-if="catalogError" class="parcel-error" role="alert">{{ catalogError }} <button class="text-button" @click="loadCatalog">重试</button></p>
        <p v-else-if="!results.length" class="parcel-state" role="status">未找到匹配的奖励</p>
        <ul v-else class="parcel-catalog">
          <li v-for="reward in results" :key="reward.itemId">
            <button type="button" class="catalog-item" :disabled="!editing || selected.has(reward.itemId)"
                    :aria-label="'添加' + reward.name" @click="addReward(reward)">
              <span class="parcel-icon" :title="hasIcon(reward) ? undefined : '缺少网页图标'">
                <img v-if="hasIcon(reward)" :src="reward.iconUrl" alt="" loading="lazy"
                     @error="unreadableIcons.add(reward.itemId)" />
                <Icon v-else name="news" :size="18" />
              </span>
              <span class="item-title"><strong>{{ reward.name }}</strong><small>{{ reward.itemId }}</small></span>
              <span class="catalog-add" :class="{ added: selected.has(reward.itemId) }">
                <Icon :name="selected.has(reward.itemId) ? 'check' : 'plus'" :size="16" />
              </span>
            </button>
          </li>
        </ul>
      </section>
    </div>

    <section class="panel parcel-draft" aria-labelledby="parcel-draft-title">
      <div class="draft-header">
        <h2 id="parcel-draft-title">{{ receipt ? '发放回执' : preview ? '确认包裹' : '待发包裹' }}</h2>
        <span v-if="!receipt && draft.length" class="catalog-count">{{ draft.length }} 种奖励</span>
      </div>
      <template v-if="receipt">
        <div class="parcel-receipt" role="status">
          <Icon name="check" :size="21" />
          <div><strong>已发给 {{ receipt.recipient.name }}</strong><span>{{ receipt.status }}</span></div>
        </div>
        <dl class="parcel-receipt-id"><dt>包裹编号</dt><dd>{{ receipt.parcelId }}</dd></dl>
        <p v-if="receipt.status === '待领取'" class="receipt-note">
          打开游戏收件箱即可查看。主城包裹提示随原客户端约 15 分钟一次的轮询刷新。
        </p>
        <div class="draft-actions"><button class="primary-button" @click="receipt = null">新建包裹</button></div>
      </template>
      <template v-else-if="preview">
        <div class="draft-recipient"><span>{{ props.environment }}收件角色</span><strong>{{ preview.recipient.name }}</strong><small>{{ preview.recipient.id }}</small></div>
        <ul class="draft-items">
          <li v-for="reward in preview.items" :key="reward.itemId">
            <span class="item-title"><strong>{{ reward.name }}</strong><small>{{ reward.itemId }}</small></span>
            <strong class="preview-quantity">×{{ format(reward.quantity) }}</strong>
          </li>
        </ul>
        <p v-if="error" class="parcel-error draft-error" role="alert">{{ error }}</p>
        <div class="draft-actions">
          <button class="secondary-button" :disabled="busy" @click="preview = null; error = ''">返回修改</button>
          <button class="primary-button" :disabled="busy" @click="send">
            {{ busy ? '正在发放…' : '确认发放' }} <Icon name="arrow" :size="16" />
          </button>
        </div>
      </template>
      <template v-else>
        <div class="draft-recipient"><span>收件角色</span><strong>{{ recipient?.name || '尚未选择' }}</strong><small v-if="recipient">{{ recipient.id }}</small></div>
        <p v-if="!draft.length" class="draft-empty"><Icon name="news" :size="25" />从奖励目录添加道具</p>
        <ul v-else class="draft-items">
          <li v-for="(reward, index) in draft" :key="reward.itemId">
            <span class="item-title"><strong>{{ reward.name }}</strong><small>{{ reward.itemId }}</small></span>
            <input v-model.number="reward.quantity" min="1" max="2147483647" step="1" type="number"
                   :aria-label="reward.name + '数量'" :disabled="busy" required />
            <button class="icon-button remove-reward" type="button" :aria-label="'移除' + reward.name"
                    :disabled="busy" @click="draft.splice(index, 1)"><Icon name="close" :size="16" /></button>
          </li>
        </ul>
        <p v-if="error" class="parcel-error draft-error" role="alert">{{ error }}</p>
        <div class="draft-actions">
          <button class="primary-button" :disabled="busy || !canPreview" @click="showPreview">
            {{ busy ? '正在预览…' : '预览包裹' }} <Icon name="arrow" :size="16" />
          </button>
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.parcel-layout { display: grid; grid-template-columns: minmax(0, 1.42fr) minmax(340px, 1fr); gap: 20px; align-items: start; }
.parcel-inputs { min-width: 0; display: grid; gap: 17px; }
.parcel-section { padding: 22px; }
.parcel-heading, .draft-header { display: flex; align-items: center; gap: 9px; }
.parcel-heading { margin-bottom: 15px; color: #688268; }
.parcel-heading h2, .draft-header h2 { margin: 0; color: #26392d; font-size: 16px; }
.catalog-count { margin-left: auto; color: #697767; font-size: 13px; white-space: nowrap; }
.parcel-search { display: flex; align-items: center; gap: 9px; padding: 0 12px; color: #657968; background: #f7f9f6; border: 1px solid #d4ded3; border-radius: 7px; }
.parcel-search:focus-within { border-color: #789477; box-shadow: 0 0 0 2px #e5ede3; }
.parcel-search input { flex: 1; min-width: 0; width: 100%; border: 0; outline: 0; background: transparent; font: inherit; color: #23352a; height: 39px; }
.parcel-recipient, .parcel-roles button { display: flex; align-items: center; width: 100%; gap: 12px; text-align: left; }
.parcel-recipient { border: 1px solid #d9e6d9; border-radius: 7px; background: #f1f6ee; padding: 12px; }
.recipient-avatar { display: grid; place-items: center; flex: 0 0 38px; height: 38px; background: #e3eee0; color: #527654; border-radius: 7px; }
.parcel-recipient .text-button, .role-choose { margin-left: auto; }
.parcel-recipient strong, .parcel-roles strong, .item-title strong { display: block; color: #26392c; font-size: 14px; font-weight: 600; overflow-wrap: anywhere; }
.parcel-recipient small, .parcel-roles small, .item-title small { display: block; font: 11px/1.6 Consolas, monospace; color: #617463; overflow-wrap: anywhere; }
.parcel-roles, .parcel-catalog, .draft-items { list-style: none; margin: 0; padding: 0; }
.parcel-roles { margin-top: 9px; max-height: 215px; overflow: auto; }
.parcel-roles button { padding: 8px 10px; border: 0; border-bottom: 1px solid #edf1ec; background: white; }
.parcel-roles button:hover { background: #f2f8f1; }
.role-choose { display: flex; align-items: center; gap: 4px; color: #547555; font-size: 12px; white-space: nowrap; }
.parcel-filters { display: flex; flex-wrap: wrap; gap: 6px; margin: 11px 0 12px; }
.parcel-filters button { border: 1px solid #dce5db; border-radius: 5px; padding: 4px 12px; background: white; color: #4f6153; font-size: 12px; }
.parcel-filters button[aria-pressed="true"] { color: #2e5435; background: #e9f1e7; border-color: #bdd1ba; }
.parcel-catalog { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; max-height: 388px; overflow: auto; padding: 2px 3px 2px 1px; }
.catalog-item { display: flex; align-items: center; gap: 9px; padding: 8px; width: 100%; min-height: 58px; text-align: left; border-radius: 7px; border: 1px solid #e1e8e0; background: white; }
.catalog-item:hover:not(:disabled) { background: #f5f9f4; border-color: #9eb49e; }
.catalog-item:disabled { cursor: default; opacity: 1; }
.catalog-item:has(.added) { background: #f1f6ef; border-color: #c9ddc8; }
.parcel-icon { display: grid; place-items: center; flex: 0 0 34px; width: 34px; height: 34px; overflow: hidden; background: #eef3ed; color: #5b7a5d; border-radius: 5px; }
.parcel-icon img { display: block; width: 100%; height: 100%; object-fit: contain; }
.item-title { min-width: 0; flex: 1; }
.catalog-add { display: grid; place-items: center; margin-left: auto; flex: 0 0 24px; height: 24px; border-radius: 5px; color: #527955; background: #eef4ec; }
.catalog-add.added { color: #285e37; background: #d9e9d7; }
.parcel-state, .parcel-error { margin: 10px 0 0; color: #556b59; font-size: 13px; }
.parcel-error { color: #9a3a32; overflow-wrap: anywhere; }
.parcel-icon-note { margin: 0 0 10px; color: #617463; font-size: 12px; }
.parcel-draft { position: sticky; top: 20px; overflow: hidden; }
.draft-header { padding: 17px 20px; background: #edf4eb; border-bottom: 1px solid #dce8d9; }
.draft-recipient { display: grid; grid-template-columns: auto 1fr; align-items: baseline; column-gap: 12px; padding: 14px 20px; border-bottom: 1px solid #edf1ec; color: #445e48; font-size: 13px; }
.draft-recipient strong, .draft-recipient small { text-align: right; }
.draft-recipient small { grid-column: 2; font: 11px/1.4 Consolas, monospace; color: #617463; overflow-wrap: anywhere; }
.draft-items { max-height: 390px; overflow: auto; padding: 0 20px; }
.draft-items li { display: flex; align-items: center; gap: 8px; min-height: 60px; border-bottom: 1px solid #edf1ec; }
.draft-items input { width: 88px; border: 1px solid #cfdacf; border-radius: 5px; padding: 5px 7px; font: inherit; font-variant-numeric: tabular-nums; box-sizing: border-box; }
.draft-items input:invalid { border-color: #a54940; }
.draft-items .remove-reward { color: #778a79; }
.preview-quantity { color: #365e3c; font-variant-numeric: tabular-nums; }
.draft-empty { display: grid; justify-items: center; gap: 9px; margin: 0; padding: 34px 16px; font-size: 13px; color: #607864; }
.draft-actions { display: flex; justify-content: flex-end; gap: 9px; padding: 17px 20px; }
.draft-error { margin: 12px 20px 0; }
.parcel-receipt { display: flex; gap: 10px; margin: 16px 20px; padding: 13px; border-radius: 7px; color: #335f3e; background: #ebf4e8; }
.parcel-receipt strong, .parcel-receipt span { display: block; }
.parcel-receipt span { font-size: 12px; margin-top: 2px; }
.parcel-receipt-id { margin: 0 20px; color: #4f6553; }
.parcel-receipt-id dt { font-size: 13px; }
.parcel-receipt-id dd { margin: 4px 0; overflow-wrap: anywhere; font: 12px/1.4 Consolas, monospace; }
.receipt-note { margin: 12px 20px 0; color: #4f6553; font-size: 13px; line-height: 1.6; }
@media (max-width: 1050px) { .parcel-layout { grid-template-columns: minmax(0, 1fr); } .parcel-draft { position: static; } }
@media (max-width: 540px) { .parcel-section { padding: 15px; } .parcel-catalog { grid-template-columns: minmax(0, 1fr); } }
</style>
