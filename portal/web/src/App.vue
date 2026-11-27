<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import Icon from './Icon.vue'
import ParcelPanel from './ParcelPanel.vue'
import GiganticPanel from './GiganticPanel.vue'

interface News { id: number; title: string; excerpt: string; body: string; category: string; status: string; pinned: number | boolean; created_at: string; updated_at: string; published_at: string | null; preview: number }
interface Page<T> { items: T[]; total: number; page: number; size: number }
interface Session { username: string; csrf: string }
interface Overview {
  sampled_at: number; environment: string
  system: { cpu_percent: number; cpu_cores: number; memory_percent: number; memory_total_mb: number; memory_available_mb: number; process_mb: number; disk_percent: number; uptime_seconds: number }
  game: { connected: boolean; registered_accounts: number | null; players: number | null; active_players: number | null; note: string }
  coverage: { registered: number; dedicated: number; placeholders: number; groups: Record<string, number>; note: string }
  services: { proxy80: boolean; stub: boolean }
  history: { time: number; cpu: number; memory: number }[]
}
interface Player { account_key: string; player_id: string; created_at: number; last_seen: number; updated_at: number | null }

const path = ref(location.pathname), session = ref<Session | null>(null), sessionReady = ref(false)
const config = ref({ preview: false, local_parcels: false, cloud_parcels: false, local_gigantic: false, download_url: '' })
const parcelsEnabled = computed(() => config.value.local_parcels || config.value.cloud_parcels)
const parcelEnvironment = computed(() => config.value.local_parcels ? '本地测试服' : '云端正式服')
const publicNews = ref<Page<News>>({ items: [], total: 0, page: 1, size: 6 })
const adminNews = ref<Page<News>>({ items: [], total: 0, page: 1, size: 20 })
const playerData = ref<Page<Player>>({ items: [], total: 0, page: 1, size: 20 })
const overview = ref<Overview | null>(null), article = ref<News | null>(null)
const publicLoading = ref(true), refreshing = ref(false), busy = ref(false)
const error = ref(''), playerError = ref(''), message = ref(''), category = ref('全部公告')
const loginForm = reactive({ username: 'admin', password: '' }), playerSearch = ref('')
const editorOpen = ref(false), editingId = ref<number | null>(null), previewDialog = ref<HTMLDialogElement>()
const editor = reactive({ title: '', excerpt: '', body: '', category: '项目动态', status: 'draft', pinned: false })
const editorPreview = ref(false), mobileNav = ref(false), editorPanel = ref<HTMLElement>()
let previousFocus: HTMLElement | null = null
let timer: ReturnType<typeof setInterval> | undefined, messageTimer: ReturnType<typeof setTimeout> | undefined
const isAdmin = computed(() => path.value.startsWith('/admin'))
const section = computed(() => { const key = path.value.split('/')[2]; return !key || key === 'login' ? 'overview' : key })
const isArticle = computed(() => /^\/news\/\d+$/.test(path.value))
const navItems = computed(() => [
  { key: 'overview', label: '运行概览', icon: 'grid' },
  { key: 'players', label: '玩家查询', icon: 'users' },
  ...(parcelsEnabled.value ? [{ key: 'parcels', label: '包裹发放', icon: 'download' }] : []),
  ...(config.value.local_gigantic ? [{ key: 'gigantic', label: '巨恶热控', icon: 'clock' }] : []),
  { key: 'announcements', label: '公告管理', icon: 'news' },
  { key: 'services', label: '服务状态', icon: 'server' },
])
const currentTitle = computed(() => navItems.value.find(item => item.key === section.value)?.label || '运行概览')
const categories = ['全部公告', '项目动态', '更新公告', '维护通知', '开发日志']
const fmt = (value: number | null | undefined) => value == null ? '—' : value.toLocaleString('zh-CN')
const date = (value?: string | number | null) => value ? new Date(typeof value === 'number' ? value * 1000 : value).toLocaleDateString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' }).replaceAll('/', '.') : '—'
const clock = (value?: number) => value ? new Date(value * 1000).toLocaleTimeString('zh-CN', { hour12: false }) : '等待采样'
const statusLabel: Record<string, string> = { published: '已发布', draft: '草稿', archived: '已撤下' }
const uptime = computed(() => { const n = overview.value?.system.uptime_seconds ?? 0; return n < 60 ? `${n} 秒` : n < 3600 ? `${Math.floor(n / 60)} 分钟` : `${Math.floor(n / 3600)} 小时 ${Math.floor(n % 3600 / 60)} 分钟` })
const chartLine = (key: 'cpu' | 'memory') => (overview.value?.history || []).map((point, index, arr) => `${arr.length > 1 ? index / (arr.length - 1) * 660 : 0},${175 - point[key] * 1.55}`).join(' ')

async function api<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body) headers.set('Content-Type', 'application/json')
  if (session.value) headers.set('X-CSRF-Token', session.value.csrf)
  const response = await fetch('/portal-api' + url, { ...options, headers, signal: AbortSignal.timeout(10_000) })
  if (!response.ok) {
    if (response.status === 401 && url.startsWith('/admin/')) session.value = null
    const data = await response.json().catch(() => ({}))
    throw new Error(typeof data.detail === 'string' ? data.detail : '请求未完成，请稍后重试')
  }
  return response.json()
}
function notify(text: string) { message.value = text; clearTimeout(messageTimer); messageTimer = setTimeout(() => { message.value = '' }, 4500) }
function navigate(url: string) { if (path.value !== url) { history.pushState({}, '', url); path.value = url; window.scrollTo(0, 0) }; mobileNav.value = false; error.value = '' }
function popstate() { path.value = location.pathname; error.value = '' }
async function anchor(id: string) { navigate('/'); await nextTick(); document.getElementById(id)?.scrollIntoView({ behavior: 'smooth' }) }
async function loadPublic(page = 1) {
  publicLoading.value = true
  try { publicNews.value = await api<Page<News>>(`/public/announcements?page=${page}&size=6&category=${encodeURIComponent(category.value === '全部公告' ? '' : category.value)}`) }
  catch (err) { error.value = (err as Error).message }
  finally { publicLoading.value = false }
}
async function loadArticle() {
  if (!isArticle.value) { article.value = null; return }
  try { article.value = await api<News>('/public/announcements/' + path.value.split('/')[2]) }
  catch (err) { article.value = null; error.value = (err as Error).message }
}
async function loadOverview() { overview.value = await api<Overview>('/admin/overview') }
async function loadAdminNews(page = 1) { adminNews.value = await api<Page<News>>(`/admin/announcements?page=${page}`) }
async function loadPlayers(page = 1) {
  playerError.value = ''
  try { playerData.value = await api<Page<Player>>(`/admin/players?page=${page}&search=${encodeURIComponent(playerSearch.value)}`) }
  catch (err) { playerData.value = { items: [], total: 0, page: 1, size: 20 }; playerError.value = (err as Error).message }
}
async function refresh() {
  if (refreshing.value || !session.value || !isAdmin.value || ['parcels', 'gigantic'].includes(section.value)) return
  refreshing.value = true; error.value = ''
  const requestedSection = section.value
  try {
    if (section.value === 'announcements') await loadAdminNews(adminNews.value.page)
    else if (section.value === 'players') await loadPlayers()
    else await loadOverview()
  } catch (err) { error.value = (err as Error).message }
  finally { refreshing.value = false }
  if (session.value && isAdmin.value && requestedSection !== section.value) refresh()
}
async function login(preview = false) {
  busy.value = true; error.value = ''
  try {
    session.value = await api<Session>(preview ? '/auth/preview' : '/auth/login', {
      method: 'POST', ...(preview ? {} : { body: JSON.stringify(loginForm) }),
    })
    loginForm.password = ''
    if (!['parcels', 'gigantic'].includes(section.value)) navigate('/admin')
  }
  catch (err) { error.value = (err as Error).message }
  finally { busy.value = false }
}
async function logout() {
  try { await api('/auth/logout', { method: 'POST' }); session.value = null; overview.value = null; adminNews.value.items = []; playerData.value.items = []; navigate('/admin/login') }
  catch (err) { error.value = (err as Error).message }
}
function editNews(item?: News) {
  editingId.value = item?.id ?? null
  Object.assign(editor, item ? { title: item.title, excerpt: item.excerpt, body: item.body, category: item.category, status: item.status, pinned: !!item.pinned } : { title: '', excerpt: '', body: '', category: '项目动态', status: 'draft', pinned: false })
  editorPreview.value = false; editorOpen.value = true; error.value = ''
}
async function saveNews(status: string) {
  if (!editor.title.trim() || !editor.excerpt.trim() || !editor.body.trim()) { notify('请填写标题、摘要和正文'); return }
  busy.value = true
  try {
    await api('/admin/announcements' + (editingId.value ? `/${editingId.value}` : ''), { method: editingId.value ? 'PUT' : 'POST', body: JSON.stringify({ ...editor, status }) })
    editorOpen.value = false; await Promise.all([loadAdminNews(), loadPublic()]); notify(status === 'published' ? '公告已发布，官网同步更新' : '草稿已保存')
  } catch (err) { error.value = (err as Error).message }
  finally { busy.value = false }
}
async function archive(item: News) {
  busy.value = true
  try { await api(`/admin/announcements/${item.id}`, { method: 'PUT', body: JSON.stringify({ ...item, status: 'archived', pinned: !!item.pinned }) }); await Promise.all([loadAdminNews(adminNews.value.page), loadPublic()]); notify('公告已撤下，仍可编辑并重新发布') }
  catch (err) { error.value = (err as Error).message }
  finally { busy.value = false }
}
function previewNews() { editorPreview.value = true; nextTick(() => previewDialog.value?.showModal()) }
function download() { if (config.value.download_url) window.open(config.value.download_url, '_blank', 'noopener,noreferrer'); else notify('客户端下载尚未开放，请关注后续公告') }

function editorKeys(event: KeyboardEvent) {
  if (event.key === 'Escape' && !busy.value) { event.preventDefault(); editorOpen.value = false; return }
  if (event.key !== 'Tab') return
  const elements = editorPanel.value?.querySelectorAll<HTMLElement>('button:not([disabled]), input:not([disabled]), select, textarea')
  if (!elements?.length) return
  const first = elements[0], last = elements[elements.length - 1]
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
}
watch(editorOpen, async open => {
  if (open) {
    previousFocus = document.activeElement as HTMLElement
    await nextTick()
    editorPanel.value?.querySelector<HTMLInputElement>('#news-title')?.focus()
    document.body.style.overflow = 'hidden'
  } else {
    document.body.style.overflow = ''
    await nextTick()
    if (previousFocus?.isConnected) previousFocus.focus()
  }
})
watch(category, () => loadPublic())
watch(path, () => { loadArticle(); if (isAdmin.value && session.value) refresh() })
watch(session, () => { if (isAdmin.value && session.value) refresh() })
onMounted(async () => {
  window.addEventListener('popstate', popstate)
  try { config.value = await api('/public/config') } catch { error.value = '网页服务暂不可用' }
  await Promise.all([loadPublic(), loadArticle(), api<Session>('/auth/session').then(value => { session.value = value }).catch(() => {})])
  sessionReady.value = true
  timer = setInterval(() => { if (!document.hidden && ['overview', 'services'].includes(section.value)) refresh() }, 15_000)
})
onUnmounted(() => { clearInterval(timer); clearTimeout(messageTimer); window.removeEventListener('popstate', popstate) })
</script>

<template>
  <div v-if="message" class="toast" role="status"><Icon name="check" />{{ message }}<button class="icon-button" aria-label="关闭提示" @click="message = ''"><Icon name="close" :size="16" /></button></div>
  <div v-if="error" class="error-toast" role="alert"><Icon name="info" />{{ error }}<button class="icon-button" aria-label="关闭错误提示" @click="error = ''"><Icon name="close" :size="16" /></button></div>

  <div v-if="!isAdmin" class="public-site">
    <header class="public-header"><div class="public-header-inner">
      <a href="/" class="brand" @click.prevent="navigate('/')"><span class="brand-seal">魂</span><span class="brand-words">鬼武者<span>魂</span><small>ONIMUSHA SOUL</small></span></a>
      <nav class="public-nav" aria-label="官网导航"><a href="/" :class="{ active: path === '/' }" @click.prevent="navigate('/')">项目首页</a><a href="/#news" @click.prevent="anchor('news')">最新公告</a><a href="/#journey" @click.prevent="anchor('journey')">复刻进展</a></nav>
      <a href="/admin" class="admin-entry" @click.prevent="navigate('/admin')"><Icon name="shield" :size="16" />管理后台<Icon name="external" :size="13" /></a>
    </div></header>

    <template v-if="!isArticle">
      <main>
        <section class="hero"><div class="hero-stage" role="img" aria-label="原版鬼武者魂左侧武将群像与右侧女武将立绘"><div class="hero-art hero-art-left"></div><div class="hero-art hero-art-right"></div></div><div class="hero-grain"></div><div class="public-width hero-content">
          <p class="eyebrow"><span></span> ONI SOUL · 复刻计划</p><h1>战国未尽，<br />鬼武者<span>再临。</span></h1>
          <p class="hero-description">重拾熟悉的武将，重温未完的征途。<br />让属于我们的战国故事，再次延续。</p>
          <div class="hero-actions"><button class="gold-button" @click="anchor('news')">查看最新动态<Icon name="arrow" :size="18" /></button><button class="quiet-button" @click="download()"><Icon name="download" :size="17" />客户端下载<span v-if="!config.download_url" class="small-tag">筹备中</span></button></div>
          <div class="hero-caption"><span class="live-dot"></span>项目持续开发中<span class="caption-line"></span><span>一步一印，重返战国</span></div>
        </div><span class="hero-vertical" aria-hidden="true">戦国の物語、ふたたび。</span><div class="hero-bottom"><span>始于热爱 · 忠于记忆</span><button aria-label="向下查看公告" @click="anchor('news')">向下探索<span>↓</span></button><span>ONI SOUL RESTORATION PROJECT</span></div></section>

        <section id="news" class="news-section public-width">
          <div class="section-heading"><div><p class="eyebrow">NEWS & UPDATES</p><h2>战国手记<span>最新公告</span></h2></div><span class="section-side-note">记录每一步重逢</span></div>
          <div class="news-tabs" role="group" aria-label="公告分类"><button v-for="tab in categories" :key="tab" :class="{ active: category === tab }" :aria-pressed="category === tab" @click="category = tab">{{ tab }}</button><span class="news-count">{{ publicNews.total }} 篇手记</span></div>
          <div v-if="publicLoading" class="public-empty">正在翻阅战国手记…</div>
          <div v-else-if="!publicNews.items.length" class="public-empty">这一卷手记，尚待续写。<small>暂无该分类的公告</small></div>
          <div v-else class="public-news-list"><a v-for="item in publicNews.items" :key="item.id" :href="`/news/${item.id}`" class="news-row" @click.prevent="navigate(`/news/${item.id}`)"><div class="news-date"><strong>{{ date(item.published_at).slice(-2) }}</strong><span>{{ date(item.published_at).slice(0, 7) }}</span></div><div class="news-row-body"><div class="news-row-labels"><span class="category-label" :class="{ red: item.category === '维护通知' }">{{ item.category }}</span><span v-if="item.pinned" class="pin-label">置顶</span><span v-if="item.preview" class="preview-label">预览公告</span></div><h3>{{ item.title }}</h3><p>{{ item.excerpt }}</p></div><Icon name="arrow" :size="21" /></a></div>
          <div v-if="publicNews.total > publicNews.size" class="pagination public-pagination"><button :disabled="publicNews.page <= 1" @click="loadPublic(publicNews.page - 1)">上一页</button><span>{{ publicNews.page }} / {{ Math.ceil(publicNews.total / publicNews.size) }}</span><button :disabled="publicNews.page * publicNews.size >= publicNews.total" @click="loadPublic(publicNews.page + 1)">下一页</button></div>
        </section>

        <section id="journey" class="journey-section"><div class="public-width"><div class="section-heading"><div><p class="eyebrow">THE JOURNEY CONTINUES</p><h2>旧日之魂，<span class="inline-accent">正在归来</span></h2></div><p class="journey-intro">循着真实客户端的痕迹，逐步还原。<br />每一次接通，都让记忆更近一点。</p></div><div class="journey-grid"><article><span class="chapter">壹</span><Icon name="shield" :size="30" /><span class="journey-status"><span class="live-dot"></span>已接通</span><h3>再启征程</h3><p>从账号登录到进入主城，<br />重新连接熟悉的世界。</p><small>登录与会话</small></article><article><span class="chapter">贰</span><Icon name="map" :size="30" /><span class="journey-status amber"><span class="live-dot"></span>持续验证</span><h3>重返城下</h3><p>主城与部分任务逐步打通，<br />沿着旧日足迹继续前行。</p><small>主城与任务</small></article><article><span class="chapter">叁</span><Icon name="sword" :size="30" /><span class="journey-status muted"><span class="live-dot"></span>逐步还原</span><h3>未完之战</h3><p>更多玩法与资源仍在整理，<br />等待下一次重逢。</p><small>更多游戏内容</small></article></div><p class="journey-disclaimer"><Icon name="info" :size="14" />项目仍处于复刻开发阶段，完整游戏流程尚待验收。</p></div></section>
        <section class="closing-section public-width"><span class="closing-seal">魂</span><div><p class="eyebrow">FOR THE WORLD WE REMEMBER</p><h2>因为记得，所以归来。</h2><p>这里记录着鬼武者魂的复刻之路。下一章，与你一起见证。</p></div><button class="outline-gold" @click="anchor('news')">关注项目动态<Icon name="arrow" :size="17" /></button></section>
      </main>
    </template>
    <main v-else class="article-page public-width"><button class="back-link" @click="anchor('news')">← 返回公告列表</button><article v-if="article"><div class="news-row-labels"><span class="category-label">{{ article.category }}</span><span v-if="article.preview" class="preview-label">预览公告</span><time>{{ date(article.published_at) }}</time></div><h1>{{ article.title }}</h1><p class="article-excerpt">{{ article.excerpt }}</p><div class="article-body"><p v-for="(paragraph, i) in article.body.split('\n\n')" :key="i">{{ paragraph }}</p></div><button class="outline-gold" @click="anchor('news')">继续阅读其他公告<Icon name="arrow" :size="17" /></button></article><div v-else class="public-empty">{{ error || '正在读取公告…' }}</div></main>
    <footer class="public-footer public-width"><div><strong>鬼武者魂 <span>ONI SOUL</span></strong><p>爱好者复刻开发项目 · 非官方运营网站</p></div><span>原作名称与美术素材归原权利人所有</span><a href="/admin" @click.prevent="navigate('/admin')">管理入口<Icon name="external" :size="13" /></a></footer>
  </div>

  <div v-else-if="!session || !sessionReady" class="login-page">
    <aside class="login-art"><a href="/" class="brand" @click.prevent="navigate('/')"><span class="brand-seal">魂</span><span class="brand-words">鬼武者<span>魂</span><small>ONIMUSHA SOUL</small></span></a><div><p class="eyebrow">PROJECT CONSOLE</p><h1>每一次回归，<br />都值得被看见。</h1><p>记录复刻的进展，守护熟悉的世界。</p></div><small>ONI SOUL · 管理控制台</small></aside>
    <main class="login-main"><a class="login-back" href="/" @click.prevent="navigate('/')">← 返回项目官网</a><form class="login-form" @submit.prevent="login()"><span class="login-icon"><Icon name="lock" :size="25" /></span><p class="admin-eyebrow">WELCOME BACK</p><h1>登录管理后台</h1><p class="login-subtitle">查看服务数据，发布新的战国手记。</p><label for="username">管理员账号</label><input id="username" v-model="loginForm.username" autocomplete="username" maxlength="128" required /><label for="password">登录密码</label><input id="password" v-model="loginForm.password" type="password" autocomplete="current-password" maxlength="256" placeholder="请输入管理员密码" required /><button class="primary-button" type="submit" :disabled="busy || !sessionReady">{{ busy ? '正在登录…' : '登录控制台' }}<Icon name="arrow" :size="17" /></button><div v-if="config.preview" class="preview-login"><span><span class="live-dot"></span>本机预览模式</span><p>先看看界面与功能，正式部署时使用管理员账号登录。</p><button class="secondary-button" type="button" :disabled="busy" @click="login(true)">进入本地预览<Icon name="arrow" :size="16" /></button></div><p class="login-footnote"><Icon name="shield" :size="14" />仅供项目管理员使用</p></form></main>
  </div>

  <div v-else class="admin-layout">
    <aside :inert="editorOpen" class="admin-sidebar" :class="{ open: mobileNav }"><a href="/admin" class="brand" @click.prevent="navigate('/admin')"><span class="brand-seal">魂</span><span class="brand-words">鬼武者魂<small>管理控制台</small></span></a><p class="sidebar-caption">工作空间</p><nav aria-label="管理后台导航"><a v-for="item in navItems" :key="item.key" :href="'/admin' + (item.key === 'overview' ? '' : '/' + item.key)" :class="{ active: section === item.key }" @click.prevent="navigate('/admin' + (item.key === 'overview' ? '' : '/' + item.key))"><Icon :name="item.icon" :size="19" />{{ item.label }}<span v-if="section === item.key" class="nav-active-dot"></span></a></nav><div class="sidebar-bottom"><a href="/" @click.prevent="navigate('/')"><Icon name="external" :size="17" />返回项目官网</a><div class="sidebar-runtime"><span class="live-dot"></span>轻量运行<small>15 秒缓存 · 单进程</small></div></div></aside>
    <div :inert="editorOpen" class="admin-workspace"><header class="admin-topbar"><button class="icon-button mobile-menu" aria-label="切换后台导航" @click="mobileNav = !mobileNav"><Icon name="menu" /></button><div class="breadcrumb">控制台<span>/</span><strong>{{ currentTitle }}</strong></div><div class="admin-user"><span v-if="config.preview" class="environment-badge"><span class="live-dot"></span>本机预览</span><span class="user-avatar">管</span><span>{{ session.username }}</span><button class="icon-button" aria-label="退出登录" title="退出登录" @click="logout()"><Icon name="logout" :size="18" /></button></div></header>
      <main class="admin-main">
        <div v-if="section === 'parcels'" class="admin-page-heading">
          <div><h1>包裹发放</h1><p>{{ parcelsEnabled ? `将多种奖励放入一个包裹，发给${parcelEnvironment}角色。` : '此后台尚未启用包裹发放。' }}</p></div>
          <span v-if="parcelsEnabled" class="environment-badge"><span class="live-dot"></span>{{ parcelEnvironment }}</span>
        </div>
        <div v-else-if="section === 'gigantic'" class="admin-page-heading"><div><h1>巨恶热控</h1><p>在本地测试服随时开场、切换首领或结束活动。</p></div></div>
        <div v-else class="admin-page-heading"><div><p class="admin-eyebrow">{{ section === 'announcements' ? 'CONTENT MANAGEMENT' : section === 'players' ? 'PLAYER DIRECTORY' : section === 'services' ? 'SERVICE HEALTH' : 'PROJECT OVERVIEW' }}</p><h1>{{ currentTitle }}</h1><p>{{ section === 'announcements' ? '写下新的进展，让每一次更新被看见。' : section === 'players' ? '只读查看账号与角色，不修改游戏存档。' : section === 'services' ? '从代理到 Stub，查看当前服务的连接状态。' : '从这里，掌握项目的每一次心跳。' }}</p></div><button v-if="section === 'announcements'" class="primary-button" @click="editNews()"><Icon name="plus" :size="17" />新建公告</button><button v-else class="secondary-button" :disabled="refreshing" @click="refresh()"><Icon name="refresh" :size="16" :class="{ spinning: refreshing }" />{{ refreshing ? '刷新中' : '刷新数据' }}</button></div>

        <ParcelPanel v-if="section === 'parcels' && parcelsEnabled" :api="api" :environment="parcelEnvironment" />
        <GiganticPanel v-else-if="section === 'gigantic' && config.local_gigantic" :api="api" />
        <template v-else-if="section === 'overview'">
          <div v-if="!overview" class="admin-loading"><span class="loading-ring"></span>正在读取当前主机与项目数据…</div>
          <template v-else>
            <div v-if="!overview.game.connected" class="notice-banner"><Icon name="info" :size="17" /><span>游戏数据库尚未连接，玩家统计暂不可用。下方主机数据来自{{ config.preview ? '当前预览机器' : '当前服务器' }}。</span><a href="/admin/services" @click.prevent="navigate('/admin/services')">查看服务状态<Icon name="arrow" :size="15" /></a></div>
            <div class="stats-grid"><article class="stat-card"><div><span>注册账号</span><Icon name="users" /></div><strong>{{ fmt(overview.game.registered_accounts) }}</strong><small>{{ overview.game.registered_accounts == null ? '等待游戏数据库连接' : '来源：users 注册表' }}</small></article><article class="stat-card"><div><span>已建角色</span><Icon name="shield" /></div><strong>{{ fmt(overview.game.players) }}</strong><small>{{ overview.game.players == null ? '等待游戏数据库连接' : '来源：players 存档表' }}</small></article><article class="stat-card"><div><span>近期活跃角色</span><Icon name="clock" /></div><strong>{{ fmt(overview.game.active_players) }}</strong><small>最近 5 分钟 · 有效会话去重</small></article><article class="stat-card accent-card"><div><span>已登记接口</span><Icon name="server" /></div><strong>{{ fmt(overview.coverage.registered) }}<em>个</em></strong><small>以当前服务端注册表为准</small></article></div>
            <div class="dashboard-columns"><section class="panel chart-panel"><div class="panel-heading"><div><h2>主机资源趋势</h2><p>服务启动后采样 · 最多保留 60 个点</p></div><div class="chart-legend"><span><i class="cpu-color"></i>CPU</span><span><i class="memory-color"></i>内存</span></div></div><div class="chart"><div class="chart-y"><span>100%</span><span>75%</span><span>50%</span><span>25%</span><span>0%</span></div><svg viewBox="0 0 660 190" preserveAspectRatio="none" role="img" aria-label="当前主机 CPU 与内存实际采样趋势"><line v-for="y in [20, 59, 98, 136, 175]" :key="y" x1="0" :y1="y" x2="660" :y2="y" stroke="#e9ece8" stroke-dasharray="4 5" /><polyline :points="chartLine('memory')" fill="none" stroke="#71998b" stroke-width="2.2" vector-effect="non-scaling-stroke" /><polyline :points="chartLine('cpu')" fill="none" stroke="#ba954b" stroke-width="2.2" vector-effect="non-scaling-stroke" /></svg><div v-if="overview.history.length < 2" class="chart-wait"><Icon name="clock" :size="18" />正在积累采样，15 秒后更新</div></div><div class="chart-x"><span>{{ clock(overview.history[0]?.time) }}</span><span>{{ clock(overview.sampled_at) }}</span></div><div class="panel-footnote"><span class="live-dot"></span>{{ config.preview ? '当前预览主机' : '当前服务器' }}<span>自动刷新 · {{ clock(overview.sampled_at) }}</span></div></section>
              <section class="panel resource-panel"><div class="panel-heading"><div><h2>资源使用情况</h2><p>{{ overview.system.cpu_cores }} 核 · {{ (overview.system.memory_total_mb / 1024).toFixed(1) }} GB 内存</p></div><span class="subtle-icon"><Icon name="server" /></span></div><div v-for="resource in [{ label: 'CPU 使用率', value: overview.system.cpu_percent, note: '当前主机' }, { label: '内存使用率', value: overview.system.memory_percent, note: `可用 ${fmt(overview.system.memory_available_mb)} MB` }, { label: '磁盘使用率', value: overview.system.disk_percent, note: '公告存储所在磁盘' }]" :key="resource.label" class="resource-item"><div><span>{{ resource.label }}</span><strong>{{ resource.value.toFixed(1) }}<small>%</small></strong></div><div class="meter"><span :class="{ warning: resource.value >= 80 }" :style="{ width: `${Math.min(resource.value, 100)}%` }"></span></div><small>{{ resource.note }}</small></div><div class="process-memory"><span>网页服务进程内存</span><strong>{{ overview.system.process_mb }} MB</strong></div></section></div>
            <div class="dashboard-columns bottom-columns"><section class="panel"><div class="panel-heading"><div><h2>服务连接</h2><p>TCP 端口探测，不代表完整游戏流程通过</p></div><button class="text-button" @click="navigate('/admin/services')">查看详情<Icon name="arrow" :size="15" /></button></div><div class="service-line"><span class="service-symbol"><Icon name="server" :size="19" /></span><div><strong>proxy80</strong><small>客户端请求代理</small></div><span class="status-badge" :class="overview.services.proxy80 ? 'published' : 'unavailable'">{{ overview.services.proxy80 ? '端口可达' : '未连接' }}</span></div><div class="service-line"><span class="service-symbol"><Icon name="shield" :size="19" /></span><div><strong>Stub 服务</strong><small>游戏接口与资源路由</small></div><span class="status-badge" :class="overview.services.stub ? 'published' : 'unavailable'">{{ overview.services.stub ? '端口可达' : '未连接' }}</span></div><div class="service-line"><span class="service-symbol"><Icon name="server" :size="19" /></span><div><strong>MySQL</strong><small>游戏账号、角色与会话</small></div><span class="status-badge" :class="overview.game.connected ? 'published' : 'unavailable'">{{ overview.game.connected ? '已连接' : '未连接' }}</span></div></section><section class="panel coverage-panel"><div class="panel-heading"><div><h2>接口实现覆盖</h2><p>依据当前注册表，区分专用处理器与契约占位</p></div></div><div class="coverage-numbers"><div><strong>{{ overview.coverage.dedicated }}</strong><span><i class="memory-color"></i>专用处理器</span></div><div><strong>{{ overview.coverage.placeholders }}</strong><span><i class="neutral-color"></i>契约占位</span></div></div><div class="coverage-bar"><span :style="{ width: `${overview.coverage.registered ? overview.coverage.dedicated / overview.coverage.registered * 100 : 0}%` }"></span></div><p class="coverage-note"><Icon name="info" :size="14" />{{ overview.coverage.note }}</p></section></div>
          </template>
        </template>

        <template v-else-if="section === 'announcements'"><section class="panel news-admin-panel"><div class="table-toolbar"><div><h2>全部公告 <span class="count-badge">{{ adminNews.total }}</span></h2><p>发布后同步显示在官网；草稿与已撤下的内容仅管理员可见。</p></div><span class="muted-text">每页 20 条</span></div><div class="table-scroll"><table><thead><tr><th>公告标题</th><th>分类</th><th>状态</th><th>更新时间</th><th class="align-right">操作</th></tr></thead><tbody><tr v-for="item in adminNews.items" :key="item.id"><td class="news-title-cell"><button @click="editNews(item)">{{ item.title }}</button><small><span v-if="item.pinned">置顶 · </span><span v-if="item.preview">预览公告 · </span>{{ item.excerpt }}</small></td><td>{{ item.category }}</td><td><span class="status-badge" :class="item.status">{{ statusLabel[item.status] }}</span></td><td class="muted-text nowrap">{{ date(item.updated_at) }}</td><td><div class="table-actions"><button :disabled="busy" @click="editNews(item)"><Icon name="edit" :size="15" />编辑</button><button v-if="item.status === 'published'" :disabled="busy" @click="archive(item)">撤下</button></div></td></tr><tr v-if="!adminNews.items.length"><td colspan="5" class="table-empty"><Icon name="news" :size="28" /><strong>还没有公告</strong><span>写下第一篇项目手记吧。</span><button class="primary-button" @click="editNews()">新建公告</button></td></tr></tbody></table></div><div class="pagination"><span>共 {{ adminNews.total }} 篇公告</span><button :disabled="adminNews.page <= 1" @click="loadAdminNews(adminNews.page - 1)">上一页</button><span>{{ adminNews.page }}</span><button :disabled="adminNews.page * 20 >= adminNews.total" @click="loadAdminNews(adminNews.page + 1)">下一页</button></div></section></template>

        <template v-else-if="section === 'players'"><section class="panel"><form class="table-toolbar" @submit.prevent="loadPlayers()"><div><h2>账号与角色</h2><p>按账号或角色 ID 搜索，仅返回基础信息。</p></div><div class="search-field"><Icon name="search" :size="17" /><input v-model="playerSearch" aria-label="搜索账号或角色 ID" placeholder="搜索账号 / 角色 ID" maxlength="64" /><button class="secondary-button" type="submit">查询</button></div></form><div v-if="playerError" class="empty-state"><Icon name="users" :size="36" /><h2>玩家数据暂不可用</h2><p>{{ playerError }}</p><button class="secondary-button" @click="loadPlayers()">重新连接</button></div><template v-else><div class="table-scroll"><table><thead><tr><th>账号</th><th>角色 ID</th><th>首次进入</th><th>最近活动</th><th>存档更新</th></tr></thead><tbody><tr v-for="item in playerData.items" :key="item.account_key"><td>{{ item.account_key }}</td><td class="mono muted-text">{{ item.player_id }}</td><td>{{ date(item.created_at) }}</td><td>{{ date(item.last_seen) }}</td><td>{{ date(item.updated_at) }}</td></tr><tr v-if="!playerData.items.length"><td colspan="5" class="table-empty">暂无匹配的账号记录</td></tr></tbody></table></div><div class="pagination"><span>共 {{ playerData.total }} 个账号</span><button :disabled="playerData.page <= 1" @click="loadPlayers(playerData.page - 1)">上一页</button><span>{{ playerData.page }}</span><button :disabled="playerData.page * 20 >= playerData.total" @click="loadPlayers(playerData.page + 1)">下一页</button></div></template></section></template>

        <template v-else-if="section === 'services'"><div v-if="!overview" class="admin-loading">正在探测服务…</div><template v-else><div class="notice-banner"><Icon name="info" :size="17" /><span>{{ config.preview ? '本机预览：下列状态属于当前电脑。部署到云端后，会读取云端服务与主机数据。' : '连接状态来自当前服务器；客户端与 hosts 需要在游戏所在设备检查。' }}</span></div><section class="panel chain-panel"><div class="panel-heading"><div><h2>游戏请求链路</h2><p>沿客户端 → hosts → proxy80 → Stub 检查</p></div></div><div class="request-chain"><div><Icon name="users" :size="25" /><strong>客户端</strong><span class="status-badge draft">需本地检查</span></div><span class="chain-arrow">→</span><div><Icon name="map" :size="25" /><strong>hosts</strong><span class="status-badge draft">需本地检查</span></div><span class="chain-arrow">→</span><div><Icon name="server" :size="25" /><strong>proxy80</strong><span class="status-badge" :class="overview.services.proxy80 ? 'published' : 'unavailable'">{{ overview.services.proxy80 ? '端口可达' : '未连接' }}</span></div><span class="chain-arrow">→</span><div><Icon name="shield" :size="25" /><strong>Stub</strong><span class="status-badge" :class="overview.services.stub ? 'published' : 'unavailable'">{{ overview.services.stub ? '端口可达' : '未连接' }}</span></div></div></section><div class="dashboard-columns"><section class="panel"><div class="panel-heading"><div><h2>状态口径</h2><p>连接成功与玩法完整性分别确认</p></div></div><dl class="definition-list"><div><dt>stub has no assets</dt><dd>静态资源缺失，需要核对资源目录、路径与文件。</dd></div><div><dt>no stub response</dt><dd>接口未登记或没有对应返回，需要核对请求路由。</dd></div><div><dt>HTTP 200</dt><dd>仅表示请求获得成功状态码，契约占位也可能返回 200。</dd></div><div><dt>近期活跃</dt><dd>最近 5 分钟内有请求且会话有效的去重角色，不等于精确在线。</dd></div></dl></section><section class="panel"><div class="panel-heading"><div><h2>网页服务</h2><p>与原游戏协议独立运行</p></div></div><dl class="detail-list"><div><dt>运行模式</dt><dd>{{ config.preview ? '本机预览' : '服务器模式' }}</dd></div><div><dt>运行时间</dt><dd>{{ uptime }}</dd></div><div><dt>网页进程内存</dt><dd>{{ overview.system.process_mb }} MB</dd></div><div><dt>指标缓存</dt><dd>15 秒</dd></div><div><dt>MySQL</dt><dd>{{ overview.game.connected ? '可连接 · 只读查询' : '未连接' }}</dd></div><div><dt>采样时间</dt><dd>{{ clock(overview.sampled_at) }}</dd></div></dl></section></div></template></template>
        <footer class="admin-footer"><span>ONI SOUL · 项目管理控制台</span><span>每一步进展，都有所记录。</span></footer>
      </main>
    </div>
    <div v-if="editorOpen" class="editor-overlay" @click.self="!busy && (editorOpen = false)"><section ref="editorPanel" class="editor-panel" role="dialog" @keydown="editorKeys" aria-modal="true" aria-labelledby="editor-title"><header><div><p class="admin-eyebrow">ANNOUNCEMENT EDITOR</p><h2 id="editor-title">{{ editingId ? '编辑公告' : '新的战国手记' }}</h2></div><button class="icon-button" aria-label="关闭公告编辑器" :disabled="busy" @click="editorOpen = false"><Icon name="close" /></button></header><form class="editor-form" @submit.prevent="saveNews('published')"><div class="editor-fields"><label for="news-title">公告标题 <span>{{ editor.title.length }}/90</span></label><input id="news-title" v-model="editor.title" maxlength="90" placeholder="给这一次更新起个名字" required autofocus /><div class="editor-options"><div><label for="news-category">公告分类</label><select id="news-category" v-model="editor.category"><option v-for="value in categories.slice(1)" :key="value">{{ value }}</option></select></div><label class="checkbox-label"><input v-model="editor.pinned" type="checkbox" />置顶公告</label></div><label for="news-excerpt">内容摘要 <span>{{ editor.excerpt.length }}/240</span></label><textarea id="news-excerpt" v-model="editor.excerpt" rows="3" maxlength="240" placeholder="用一两句话介绍这篇公告，显示在官网列表中" required></textarea><label for="news-body">公告正文</label><textarea id="news-body" v-model="editor.body" class="body-textarea" rows="12" maxlength="20000" placeholder="写下新的项目进展…&#10;&#10;空行可以分隔段落。" required></textarea><p class="editor-hint">正文以纯文本保存，空行分段。</p></div><footer><button class="text-button" type="button" @click="previewNews()">预览</button><button class="secondary-button" type="button" :disabled="busy" @click="saveNews('draft')">保存草稿</button><button class="primary-button" type="submit" :disabled="busy">{{ busy ? '保存中…' : '发布公告' }}<Icon name="arrow" :size="16" /></button></footer></form></section></div>
    <dialog v-if="editorPreview" ref="previewDialog" class="article-preview"><button class="icon-button" aria-label="关闭公告预览" @click="previewDialog?.close()"><Icon name="close" /></button><span class="category-label">{{ editor.category }} · 发布前预览</span><h1>{{ editor.title || '公告标题' }}</h1><p class="article-excerpt">{{ editor.excerpt }}</p><div class="article-body"><p v-for="(paragraph, i) in editor.body.split('\n\n')" :key="i">{{ paragraph }}</p></div></dialog>
  </div>
</template>
