import './style.css';
import './season.css';
import './fish.js';
import art from './hero.svg';
import { decorate, icon } from './icons.js';
import {
  $,
  api,
  root,
  esc,
  path,
  query,
  form,
  field,
  link,
  button,
  empty,
  onForm,
  head,
  stages,
  list,
  toast,
  league,
} from './ui.js';
import { scoreboard, vote, period, draft, bracket } from './play.js';
import { standings, grudges, honors, report } from './results.js';
import { ops } from './ops.js';

decorate(document);
$('[data-rules]').onclick = () => $('#rules').showModal();
$('[data-close]').onclick = () => $('#rules').close();
$('[data-dismiss]').onclick = () => $('#modal').close();
const html = document.documentElement;
function theme() {
  const dark = getComputedStyle(html).colorScheme === 'dark';
  $('#theme').innerHTML = icon(dark ? 'sun' : 'moon');
  $('#theme').onclick = () => {
    html.dataset.theme = dark ? 'light' : 'dark';
    try {
      localStorage.setItem('cup-theme', html.dataset.theme);
    } catch {}
    theme();
  };
}
theme();
if (matchMedia('(max-width: 700px)').matches) {
  $('.nav a').textContent = '大厅';
  $('[data-rules]').textContent = '规则';
}
const current = [...document.querySelectorAll('.nav a')].find((a) => a.pathname === path);
if (current) {
  current.setAttribute('aria-current', 'page');
  current.scrollIntoView({ inline: 'center', block: 'nearest' });
}
function home(h) {
  const registered = !!h.current_player;
  const entries = [
    ['/signup', '报名', 'signup', '填写资料，约好战友和宿敌'],
    ['/scoreboard', '公示', 'check', '查看天梯分，提出异议或举报'],
    ['/vote', '投票', 'vote', '每人最多投给四位话事人'],
    ['/period', '上车', 'flag', '发车、排队、锁定当晚名单'],
    ['/draft', '选人', 'schedule', '四轮蛇形选人，每手 60 秒'],
    ['/bracket', '对阵', 'playoff', '查看分队、配对和单局战报'],
    ['/standings', '总榜', 'done', '两项积分、称号与战绩卡'],
    ['/grudges', '恩怨板', 'flag', '查看已成立的关系和交手记录'],
    ['/honors', '名人堂', 'done', '当期荣誉和赛季纪录'],
  ];
  const i = {
    signup: 0,
    score_public: 1,
    score_locked: 1,
    captain_vote: 2,
    captains_set: 2,
    ongoing: { drafting: 4, drafted: 5, settled: 6 }[h.period_status] ?? 3,
    finished: 6,
    ended_early: 6,
  }[h.status];
  const primary =
    i === 0
      ? registered
        ? link('/me', '我的报名', true)
        : link('/signup', '立即报名 ' + icon('arrow'), true)
      : link(
          entries[i][0],
          ['', '查看公示', '话事人投票', '本期上车', '进入选人', '查看对阵', '查看总榜'][i],
          true,
        );
  const secondary = registered
    ? i
      ? link('/me', '我的报名')
      : button('赛事规则', 'id="open-rules"')
    : link('/login', '选手登录');
  root.innerHTML = `<section class="hero"><div class="hero-copy"><p class="eyebrow"><b></b>DOTA 2 群内暖场赛</p>
 <h1>微企鹅杯<span class="seal">S1</span></h1><p class="tagline">四队同场，一期一冠。</p>
 <div class="hero-actions">${primary}${secondary}</div>
 <p class="identity">${h.period ? '第 ' + h.period + ' 期 · ' + stages[h.period_status] : '4 期赛事　·　5 人一队　·　单败 BO1'}　${league(h)}</p></div>
 <img src="${art}" class="hero-art" alt="系着红头巾的企鹅踏浪捧杯" width="710" height="420" fetchpriority="high"></section>
 <section class="overview"><div class="registration"><div class="section-head"><h2>报名进度</h2><span id="availability">${h.candidate_count} 人愿意带队</span></div>
 <div class="stat-line"><strong>${h.player_count}</strong><span>人已报名</span><small>开赛需 20 人、4 位候选</small></div>
 <div class="track"><div id="progress" style="width:${Math.min(100, h.player_count * 5, h.candidate_count * 25)}%"></div></div></div>
 <div class="schedule"><div class="section-head"><h2>赛事进程</h2><span class="live"><b></b>${h.stage_label}</span></div>
 <ol class="steps">${list(entries.slice(0, 7), ([url, title, ico], j) => `<li ${j === i ? 'aria-current="step"' : j < i ? 'class="done"' : ''}><a href="${url}"><span>${icon(ico)}</span>${title}</a></li>`)}</ol></div></section>
 <div class="section-head block-title"><h2>赛事手册</h2><a class="text-link" href="/rules">完整赛规 ${icon('arrow')}</a></div>
 <div class="directory">${list(entries.slice(3), ([url, title, ico, desc]) => `<a href="${url}">${icon(ico)}<div><h3>${title}</h3><p>${desc}</p></div>${icon('arrow')}</a>`)}</div>`;
  if ($('#open-rules')) $('#open-rules').onclick = () => $('#rules').showModal();
}
async function account(h) {
  const me = path === '/me',
    login = path === '/login';
  if (!me && h.current_player) return location.replace('/me');
  if (me && !h.current_player) return location.replace('/login');
  if (!me && !login && h.status !== 'signup') {
    root.innerHTML =
      head('报名已截止') + empty('已报名的选手可直接登录', '', link('/login', '选手登录', true));
    return;
  }
  const p = me ? await api('me') : { positions: [], allies: [], rivals: [] };
  const title = me ? '我的报名' : login ? '选手登录' : '报名参赛';
  const signup = `${h.invite_required && !me ? field('群邀请码', 'invite_code', 'required') : ''}
 <div class="cols">${field('当前天梯分', 'mmr', 'required type="number" min="1" max="20000" inputmode="numeric"', p.mmr)}
 ${field('Steam 好友代码 · 仅本人和运营可见', 'steam_friend_code', 'required pattern="[0-9]{5,20}" inputmode="numeric"', p.steam_friend_code)}</div>
 <p class="hint">请用本人已出分的主账号，并公开 Steam 游戏详情。只填好友代码，不用给 Steam 密码或验证码。</p>
 <fieldset><legend>常打位置 · 可多选，上场不限</legend><div class="chips positions">${list([1, 2, 3, 4, 5], (n) => `<label><input type="checkbox" name="positions" value="${n}" ${p.positions.includes(n) ? 'checked' : ''}><span>${n} 号位</span></label>`)}</div></fieldset>
 <label class="option"><input name="willing_captain" type="checkbox" ${p.willing_captain ? 'checked' : ''}>愿意当话事人（含候补）</label>
 <div class="cols">${list(['allies', 'rivals'], (key, i) => `<div class="stack">${[0, 1].map((n) => field((i ? '宿敌' : '战友') + ' ' + (n + 1), 'rel-' + key, 'maxlength="32" placeholder="参赛昵称，选填"', p[key][n])).join('')}</div>`)}</div>
 <p class="hint">截止时按昵称匹配，双方互填才成立。混填按宿敌算，单向填写不公开。</p>
 <label class="field">自我介绍 · 选填<textarea name="intro" maxlength="120">${esc(p.intro)}</textarea></label>`;
  root.innerHTML =
    head(
      title,
      login
        ? '换设备或登录过期时，用参赛昵称和本站密码登录。'
        : me && !p.editable
          ? '报名已截止，资料已锁定。'
          : '昵称、天梯分、位置和介绍将在报名截止后公开。请使用游戏 ID，避免填写真实姓名。',
    ) +
    `<div class="narrow">${form(
      'profile',
      `<fieldset ${me && !p.editable ? 'disabled' : ''}>${field('参赛昵称', 'nickname', 'required maxlength="32" autocomplete="username"', p.nickname)}
 ${me && !p.editable ? '' : field(me ? '新登录密码 · 留空不修改' : '本站登录密码 · 6–32 位', 'password', `type="password" minlength="6" maxlength="32" autocomplete="${login ? 'current' : 'new'}-password" ${me ? '' : 'required'}`)}
 ${login ? '' : signup}</fieldset>`,
      me ? '保存修改' : title,
    )}
 <div class="actions">${me ? button('退出登录', 'id="logout"') : login ? link('/signup', '还没报名？') : link('/login', '已报名，去登录')}</div></div>`;
  if (me)
    $('#logout').onclick = async () => {
      await api('logout', {});
      location.assign('/');
    };
  if (me && !p.editable) {
    $('#profile button[type=submit]').remove();
    return;
  }
  onForm('#profile', async (data, fd) => {
    const body = login
      ? data
      : {
          nickname: data.nickname,
          password: data.password,
          mmr: Number(data.mmr),
          steam_friend_code: data.steam_friend_code,
          invite_code: data.invite_code,
          positions: fd.getAll('positions').map(Number),
          intro: data.intro,
          willing_captain: fd.has('willing_captain'),
          allies: fd.getAll('rel-allies'),
          rivals: fd.getAll('rel-rivals'),
        };
    await api(me ? 'me' : login ? 'login' : 'signup', body, me ? 'PUT' : 'POST');
    location.assign(me ? '/me?saved=1' : '/');
  });
  if (query.has('saved')) toast('报名资料已更新');
}
async function rules() {
  const [{ marked }, { default: text }] = await Promise.all([
    import('marked'),
    import('../../docs/proposal.md?raw'),
  ]);
  root.innerHTML = `<article class="prose">${marked.parse(text.replace('(honors.md)', '(/honors)'))}</article>`;
}
async function load() {
  if (['/recommend', '/candidates'].includes(path)) return location.replace('/vote');
  if (query.has('invite')) {
    const invite = query.get('invite');
    history.replaceState(null, '', path);
    await api('invite', { invite });
  }
  const h = await api('home');
  $('#preview').hidden = !h.preview;
  $('#who').hidden = false;
  $('#who').textContent = h.current_player?.nickname || '登录';
  $('#who').href = h.current_player ? '/me' : '/login';
  $('#status').hidden = true;
  const routes = {
    '/': home,
    '/login': account,
    '/signup': account,
    '/me': account,
    '/scoreboard': scoreboard,
    '/vote': vote,
    '/period': period,
    '/draft': draft,
    '/bracket': bracket,
    '/honors': honors,
    '/standings': standings,
    '/grudges': grudges,
    '/rules': rules,
    '/ops': ops,
  };
  const page = /^\/report\/\d+$/.test(path) ? report : routes[path];
  if (page) await page(h);
  else root.innerHTML = empty('找不到这个页面', '', link('/', '返回大厅'));
}
load().catch((e) => {
  $('#status').hidden = true;
  root.innerHTML = empty(
    '暂时无法打开',
    esc(e.message),
    link('/', '返回大厅') + button('重试', 'id="retry"'),
  );
  $('#retry').onclick = () => location.reload();
});
