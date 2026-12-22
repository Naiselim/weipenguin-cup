export const $ = (s, root = document) => root.querySelector(s);
export const root = $('#content');
export const esc = (s) =>
  String(s ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
export const signed = (n) => (n > 0 ? '+' + n : String(n));
export const date = (ms) =>
  new Date(ms).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false });
export const path = location.pathname.replace(/\/$/, '') || '/';
export const query = new URLSearchParams(location.search);
export const stages = {
  idle: '等待发车',
  boarding: '正在上车',
  closed: '名单锁定',
  drafting: '选人中',
  drafted: '比赛中',
  settled: '已结算',
};
export const games = { semi_a: '半决赛 A', semi_b: '半决赛 B', final: '决赛' };
export const boardName = (b) => (b === 'captain' ? '话事人积分' : b === 'pokemon' ? '宝可梦积分' : b === 'total' ? '总榜' : '');
export const kindName = {
  score: '分数异议',
  smurf: '小号或借号',
  impersonation: '冒充他人',
  other: '其他违规',
};
export const decisions = {
  pending_confirm: '等待运营确认',
  pending_manual: '等待复核',
  auto_rejected: '与公示一致',
  appealed: '已申诉',
  resolved_correct: '已更正',
  resolved_reject: '已驳回',
  resolved_upheld: '举报成立',
  resolved_dismissed: '已驳回',
};
export const link = (to, label, primary = false) =>
  `<a class="btn ${primary ? 'primary' : ''}" href="${to}">${label}</a>`;
export const empty = (title, desc = '', actions = '') =>
  `<section class="empty"><h3>${title}</h3><p>${desc}</p>${actions}</section>`;
export function head(title, desc = '', extra = '') {
  document.title = title + ' · 微企鹅杯 S1';
  return `<div class="page-head wide-head"><div><p class="eyebrow"><b></b>微企鹅杯　/　S1</p><h1>${title}</h1><p>${desc}</p></div>${extra}</div>`;
}
export const field = (label, name, attrs = '', value = '') =>
  `<label class="field">${label}<input name="${name}" value="${esc(value)}" ${attrs}></label>`;
export const button = (title, attr = '', primary = false) =>
  `<button class="btn ${primary ? 'primary' : ''}" ${attr}>${title}</button>`;
export const form = (id, body, submit = '确认') =>
  `<form class="form" id="${id}">${body}${button(submit, 'type="submit"', true)}<p role="alert" hidden></p></form>`;
export const badges = (p) =>
  (p.honors || []).map((x) => `<span class="badge">${esc(x)}</span>`).join('');
export const positions = (p) => (p.positions.length ? p.positions.join(' / ') + ' 号位' : '');
export const league = (h) =>
  h.league_url
    ? `<a class="text-link" href="${esc(h.league_url)}" target="_blank" rel="noopener noreferrer">Steam 联赛 ↗</a>`
    : '';
export const list = (items, render) => items.map(render).join('');
export const periodSelect = (h, selected = 'all', all = true) =>
  `<select id="filter" aria-label="按期筛选">${all ? '<option value="all">赛季累计</option>' : ''}${Array.from({ length: h.period || 0 }, (_, i) => `<option value="${i + 1}" ${Number(selected) === i + 1 ? 'selected' : ''}>第 ${i + 1} 期</option>`).join('')}</select>`;
export function modal(title, body) {
  $('#modal-title').textContent = title;
  $('#modal-body').innerHTML = body;
  if (!$('#modal').open) $('#modal').showModal();
}
export function toast(message) {
  const t = $('#toast');
  clearTimeout(toast.timer);
  t.textContent = message;
  t.hidden = false;
  toast.timer = setTimeout(() => (t.hidden = true), 4000);
}
export async function api(url, body, method) {
  const formData = body instanceof FormData;
  const r = await fetch('/api/' + url, {
    method: method || (body === undefined ? 'GET' : 'POST'),
    headers: formData || body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: formData ? body : JSON.stringify(body),
    cache: 'no-store',
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.detail || '请求失败，请刷新重试'), { status: r.status });
  return data;
}
export function onForm(selector, fn) {
  const f = $(selector);
  f.onsubmit = async (e) => {
    e.preventDefault();
    if (f.dataset.busy) return;
    const submit = $('[type=submit]', f),
      alert = $('[role=alert]', f);
    const fd = new FormData(f);
    f.dataset.busy = '1';
    submit.disabled = true;
    alert.hidden = true;
    try {
      await fn(Object.fromEntries(fd), fd);
    } catch (err) {
      alert.hidden = false;
      alert.textContent = err.message;
      alert.scrollIntoView({ block: 'nearest' });
    } finally {
      submit.disabled = false;
      delete f.dataset.busy;
    }
  };
}
export function poll(refresh, interval = 4000) {
  let busy = false;
  async function update() {
    if (busy || document.hidden || $('#modal').open) return;
    busy = true;
    try {
      await refresh();
      $('#status').hidden = true;
    } catch (e) {
      $('#status').textContent = '连接中断，正在重试…';
      $('#status').hidden = false;
    } finally {
      busy = false;
    }
  }
  document.addEventListener('visibilitychange', update);
  setInterval(update, interval);
  return update();
}
