import {
  $,
  api,
  root,
  esc,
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
  modal,
  poll,
  positions,
  kindName,
  decisions,
  badges,
  signed,
  periodSelect,
  games,
  date,
} from './ui.js';
import { avatar } from './icons.js';

const person = (p, info = '') =>
  `<div class="person">${avatar(p.player_id)}<div><strong>${esc(p.nickname)}</strong> ${badges(p)}<p>${p.sp} SP　·　${positions(p)}</p></div>${info}</div>`;
const feedbackPath = (c) => (c.category === 'dispute' ? 'score-disputes' : 'player-reports');
export async function scoreboard(h) {
  const d = await api('scoreboard');
  root.innerHTML = head(
    '分数公示',
    'SP 为天梯分除以 100，四舍五入。公示期间可上传截图提出异议，运营确认后才会改分。',
    link('/vote', '话事人投票'),
  );
  if (!d.published) {
    root.innerHTML += empty(
      '报名截止后公开',
      `已有 ${d.signup_count} 人报名`,
      link('/signup', '报名资料'),
    );
    return;
  }
  const open = d.status === 'score_public';
  const offset = d.server_now_ms - Date.now();
  root.innerHTML += `<div class="notice" id="deadline">${open ? '公示至 ' + date(d.score_lock_at) : '分数已锁定'}</div>
 ${list(d.cases, (c) => `<section class="panel compact"><strong>${c.submitted ? '我提交的' : '关于我的'}${kindName[c.kind]} · ${decisions[c.status]}</strong><p>${esc(c.note)}</p>${c.can_reply && open ? button(c.category === 'dispute' ? '提出申诉' : '提交说明', `data-reply="${c.id}"`) : ''}</section>`)}
 <div class="grid">${list(
   d.players,
   (
     p,
   ) => `<article class="panel compact">${person(p, `<b class="score">${p.mmr} 分</b>`)}<p>${esc(p.intro)}</p>
 ${h.current_player && h.current_player.id !== p.player_id && d.accepting ? `<div class="actions"><button class="text-link" data-feedback="${p.player_id}">分数异议</button><button data-report="${p.player_id}">举报</button></div>` : ''}</article>`,
 )}</div>`;
  if (open)
    setInterval(() => {
      const left = d.score_lock_at - Date.now() - offset;
      if (left <= 0) return location.reload();
      $('#deadline').textContent =
        `${d.accepting ? '公示中' : '延期复核中，停止收件'} · 剩余 ${Math.floor(left / 3600000)} 小时 ${Math.floor(left / 60000) % 60} 分 ${Math.floor(left / 1000) % 60} 秒`;
    }, 1000);
  root.onclick = (e) => {
    const b = e.target.closest('[data-report],[data-feedback],[data-reply]');
    if (!b) return;
    const { report, feedback, reply } = b.dataset;
    const c = d.cases.find((x) => x.id === Number(reply));
    const pid = Number(report || feedback);
    const title = c
      ? '补充说明'
      : (report ? '举报 · ' : '分数异议 · ') + d.players.find((x) => x.player_id === pid).nickname;
    const url = c
      ? feedbackPath(c) + '/' + reply + (c.category === 'dispute' ? '/appeal' : '/statement')
      : report
        ? 'player-reports'
        : 'score-disputes';
    modal(
      title,
      form(
        'feedback',
        `${report ? '<select name="kind"><option value="smurf">疑似小号或借号</option><option value="impersonation">冒充他人</option><option value="other">其他违规</option></select>' : ''}
 <label class="field">说明<textarea name="note" maxlength="200" ${report ? 'required' : ''}></textarea></label>
 ${field('天梯截图 · JPG / PNG，最多 2 MB', 'image', `type="file" accept="image/png,image/jpeg" ${feedback ? 'required' : ''}`)}
 <p class="hint">${feedback ? '图片可能交由视觉模型初审，请裁去无关私人信息。' : '交由运营人工复核。'}${reply ? '仅能回复一次。' : '同类反馈每天最多提交三条。'}</p>`,
        '提交',
      ),
    );
    onForm('#feedback', async (_, fd) => {
      if (!c) fd.set('target_player_id', pid);
      if (!fd.get('image').size) fd.delete('image');
      await api(url, fd);
      location.reload();
    });
  };
}
export function vote(h) {
  let selected,
    dirty = false;
  async function refresh() {
    const d = await api('vote');
    if (!dirty) selected = new Set(d.my_votes);
    const labels = { main: '票数', grudge: '恩怨', bond: '羁绊', lot: '抽签' };
    root.innerHTML =
      head(
        '投票选话事人',
        '每人最多选 4 位，可投自己。投票期内可改票或清空，票数实时公开。',
        link('/period', '本期出勤'),
      ) +
      (d.candidates.length
        ? `<div class="notice">${d.ranking.length ? '前四位当选，第五、第六位候补。' : '同票依次比较成立的恩怨数、羁绊数，仍相同则抽签。'}${!h.current_player ? ' <a href="/login">登录参投</a>' : ''}</div>
 <div class="grid">${list(
   d.candidates,
   (
     p,
   ) => `<button class="panel compact choice" data-choice="${p.player_id}" aria-pressed="${selected.has(p.player_id)}" ${d.can_vote ? '' : 'disabled'}>
 <div class="section-head"><b># ${p.rank}　${p.elected ? '当选 · ' + labels[p.elected_via] : p.reserve ? '候补' : ''}</b><strong class="score">${p.votes} 票</strong></div>
 ${person(p)}<p>${esc(p.intro)}</p><small>恩怨 ${p.grudges}　羁绊 ${p.bonds}${d.ranking.length ? '　抽签值 ' + p.lot : ''}</small></button>`,
 )}</div>
 ${d.can_vote ? `<div class="dock">${button('清空', 'id="clear"')}${button('提交选票 · ' + selected.size + ' / 4', 'id="send"', true)}</div>` : ''}`
        : empty('报名截止后公布候选人'));
    if (!d.can_vote) return;
    function update() {
      dirty = true;
      root
        .querySelectorAll('[data-choice]')
        .forEach((b) => b.setAttribute('aria-pressed', selected.has(+b.dataset.choice)));
      $('#send').textContent = '提交选票 · ' + selected.size + ' / 4';
    }
    root.querySelectorAll('[data-choice]').forEach(
      (b) =>
        (b.onclick = () => {
          const id = +b.dataset.choice;
          if (selected.has(id)) selected.delete(id);
          else if (selected.size < 4) selected.add(id);
          else return toast('最多选四人，请先取消一位');
          update();
        }),
    );
    $('#clear').onclick = () => {
      selected.clear();
      update();
    };
    $('#send').onclick = async () => {
      try {
        await api('vote', { candidate_ids: [...selected] }, 'PUT');
        dirty = false;
        toast('选票已更新');
        await refresh();
      } catch (e) {
        toast(e.message);
      }
    };
  }
  return poll(refresh);
}
export function period(h) {
  async function refresh() {
    const p = await api('period');
    root.innerHTML = head(
      p.id ? '第 ' + p.id + ' 期 · ' + stages[p.status] : '本期出勤',
      '正式和候补都能发车。正式优先，候补按第 5、第 6 名补位。满 4 席发车，前 16 人上车。',
      link('/draft', '前往选人'),
    );
    if (!p.id) {
      root.innerHTML += empty('等待运营开新一期');
      return;
    }
    const id = h.current_player?.id;
    const attendee = p.attendance.find((x) => x.player_id === id);
    const cap = p.captains.find((x) => x.player_id === id);
    const cards = p.attendance.length ? p.attendance : p.captains;
    const index = p.queue.findIndex((x) => x.player_id === id);
    const done = ['drafting', 'drafted', 'settled'].includes(p.status);
    const act = (key, label, needed, disabled = false) =>
      button(
        label + (needed ? `　${p.counts[key] || 0}/${needed}` : ''),
        `data-act="${key}" ${disabled || p.my_actions.includes(key) ? 'disabled' : ''}`,
        !['clear', 'leave', 'undepart'].includes(key),
      );
    let actions = '';
    if (!done && p.writable) {
      if (attendee)
        actions += attendee.present ? act('undepart', '取消来') : act('depart', '发车', 4);
      if (cap?.present) {
        if (p.status === 'boarding')
          actions += act('close', '关车门', 4, p.queue.length < 16 || p.counts.depart < 4);
        if (p.status === 'closed')
          actions +=
            act('start-draft', '开始选人', 4, p.needs_reopen || p.counts.depart < 4) + act('reopen', '重新开门', 3);
        if (p.status !== 'idle') actions += act('clear', '清车', 2);
      } else if (p.can_board)
        actions += index < 0 ? act('board', '上车') : act('leave', index < 16 ? '下车' : '退出排队');
      else if (!id) actions = link('/login', '选手登录', true);
    }
    root.innerHTML += `<div class="section-head"><h2>话事人 · ${p.counts.depart}/4 到齐</h2></div>
 <div class="team-grid">${list(cards, (c) => `<div class="panel compact">${person(c)}<b class="${c.present ? 'score' : ''}">${done ? '当期话事人' : (c.reserve ? '候补' : '正式') + ' · ' + (c.active ? (c.present ? '在任' : '已取消来') : c.present ? '已到场' : '未发车')}${c.frozen ? ' · 车位冻结' : ''}</b></div>`)}</div>
 ${p.needs_reopen ? '<div class="notice">出勤已变更。原名单仍锁定，需原在任话事人 3 票重新开门，重排后再关门。</div>' : ''}
 <div class="actions">${actions}</div>
 <p class="hint">${done ? '选人开始后名单已锁定。' : '候补顶班时原车位冻结，关门前被挤出就恢复原位，顶班到关门则车位作废。选人前可 3 票重开、2 票清车。'}</p>
 <div class="section-head block-title"><h2>车上 · ${Math.min(16, p.queue.length)}/16</h2><b>${index >= 0 ? (index < 16 ? '你已上车' : '你在排队，第 ' + (index - 15) + ' 位') : ''}</b></div>
 ${p.queue.length ? list([p.queue.slice(0, 16), p.queue.slice(16)], (people, i) => (people.length ? `${i ? '<h2 class="block-title">排队中</h2>' : ''}<div class="grid">${list(people, (x, j) => `<div class="panel compact">${person(x, '<b>#' + (j + 1 + i * 16) + '</b>')}</div>`)}</div>` : '')) : empty('还没有选手上车')}`;
    root.querySelectorAll('[data-act]').forEach(
      (b) =>
        (b.onclick = async () => {
          const action = b.dataset.act;
          if (
            ['clear', 'undepart', 'start-draft'].includes(action) &&
            !confirm('确认' + b.textContent.trim() + '？')
          )
            return;
          b.disabled = true;
          try {
            await api('period/' + action, { period: p.id, epoch: p.epoch });
          } catch (e) {
            toast(e.message);
          }
          await refresh();
        }),
    );
  }
  return poll(refresh, 3000);
}
function teams(rows) {
  return `<div class="team-grid">${list(
    rows,
    (
      t,
    ) => `<section class="panel compact"><div class="section-head"><h3>${t.seed_no} 号队</h3><b class="score">${t.sp} SP</b></div>
 <strong>${esc(t.captain.nickname)}　队长</strong>${badges(t.captain)}
 ${list(
   t.members.filter((p) => p.player_id !== t.captain.player_id),
   (p) => `<div class="section-head"><span>${esc(p.nickname)}</span><small>${p.sp}</small></div>`,
 )}
 ${!t.members.some((p) => p.player_id === t.captain.player_id) ? '<small>队长本场缺席</small>' : ''}</section>`,
  )}</div>`;
}
export function draft() {
  let deadline = 0,
    last = '',
    busy = false;
  function tick() {
    if ($('#timer'))
      $('#timer').textContent = Math.max(0, Math.ceil((deadline - Date.now()) / 1000)) + ' 秒';
  }
  setInterval(tick, 200);
  async function refresh() {
    const v = await api('draft');
    if (v.status === 'idle') {
      root.innerHTML =
        head('蛇形选人') +
        empty('等待四位话事人开始选人', '关门后需四人分别确认开始。', link('/period', '查看出勤'));
      return;
    }
    deadline = Date.now() + v.turn_void_at_ms - v.grace_ms - v.server_now_ms;
    const stamp = [
      v.period,
      v.status,
      v.version,
      v.can_pick,
      ...v.pool.map((p) => p.nickname),
      ...v.teams.map((t) => t.captain.nickname),
    ].join();
    if (stamp === last) return;
    last = stamp;
    const running = v.status === 'running';
    const c = v.teams.find((t) => t.captain.player_id === v.current_captain_id)?.captain;
    root.innerHTML =
      head(
        '第 ' + v.period + ' 期 · 蛇形选人',
        '每手 60 秒，另留 1.5 秒网络宽限。超时与后面最近的另一位换顺位，剩余全是同一人的手时，超时后按 SP 降序、同分按昵称连续自动归队，不扣分。',
        link('/bracket', '查看对阵', !running),
      ) +
      `<div class="lineup">${list(v.order, (team, i) => `<span class="${v.pick_no === i + 1 ? 'active' : i + 1 < v.pick_no || v.status === 'done' ? 'past' : ''}">${team}</span>`)}</div>
 ${running ? `<div class="turn"><div><strong>${v.can_pick ? '轮到你了，点卡即选定' : '轮到 ' + esc(c.nickname)}</strong><p>第 ${v.round_no} 轮　·　第 ${v.pick_no} / 16 手</p></div><b id="timer"></b></div>` : `<div class="notice">${v.status === 'done' ? '分队完成，配对已公示' : '赛季已提前结束'}</div>`}
 <div class="team-grid">${list(v.pool, (p) => `<button data-pick="${p.player_id}" class="panel compact choice ${p.picked ? 'picked' : ''}" ${!v.can_pick || p.picked ? 'disabled' : ''}>${person(p)}${p.picked ? '归属 ' + p.picked_by + ' 号队' : list(p.hints, (x) => `<span class="badge">${x.name} ${signed(x.delta)}</span>`)}</button>`)}</div>
 <h2 class="block-title">分队名单</h2>${teams(v.teams)}`;
    tick();
    root.querySelectorAll('[data-pick]:enabled').forEach(
      (b) =>
        (b.onclick = async () => {
          if (busy) return;
          busy = true;
          try {
            await api('draft/pick', {
              period: v.period,
              pick_no: v.pick_no,
              version: v.version,
              player_id: +b.dataset.pick,
            });
          } catch (e) {
            toast(e.message);
          } finally {
            busy = false;
          }
          await refresh();
        }),
    );
  }
  return poll(refresh, 1000);
}
export async function bracket(h) {
  const no = Number(new URLSearchParams(location.search).get('period')) || h.period;
  const d = await api('bracket' + (no ? '?period=' + no : ''));
  root.innerHTML = head(
    '分组与对阵',
    '半决赛与决赛均为单败 BO1。每局由大厅掷币决定选边或 BP 先后手。',
    h.period ? periodSelect(h, no, false) : '',
  );
  if ($('#filter')) $('#filter').onchange = (e) => (location.search = 'period=' + e.target.value);
  if (!d.matches.length) {
    root.innerHTML += empty('分队完成后公布对阵', '', link('/draft', '查看选人'));
    return;
  }
  root.innerHTML += `<div class="section-head"><h2>第 ${d.period} 期 · ${stages[d.status]}</h2>${league(h)}</div><div class="grid">
 ${list(
   d.matches,
   (m) => `<section class="panel compact"><h3>${games[m.stage]}</h3>
 ${list([m.team_a, m.team_b], (team) => `<div class="section-head duel ${team && team === m.winner_team ? 'score' : ''}"><b>${team ? team + ' 号队 · ' + esc(d.teams[team - 1].captain.nickname) : '待定'}</b><b>${m.winner_team ? (team === m.winner_team ? 1 : 0) : '–'}</b></div>`)}
 ${m.winner_team ? link('/report/' + m.id, (m.status === 'forfeit' ? '判负 · ' : '') + '查看战报') : m.status === 'void' ? '作废，等待重赛' : '等待赛果'}${m.dota_match_id ? '<p>比赛 ID · ' + esc(m.dota_match_id) + '</p>' : ''}</section>`,
 )}</div>
 <h2 class="block-title">分队与实力点</h2>${teams(d.teams)}
 <h2 class="block-title">三种配对方案</h2><p class="hint">按选人结束时的队伍总 SP 估算胜率，选择预计宿敌交手次数最高的方案，完全并列时抽签。</p>
 <div class="grid">${list(d.choices, (x) => `<section class="panel compact ${x.selected ? 'chosen' : ''}"><h3>${x.pairs.map((p) => p.join(' 对 ')).join('　/　')}</h3><p>预计交手 ${x.expected.toFixed(3)} 次　${x.selected ? (x.tied ? '抽签选中' : '已选中') : ''}</p></section>`)}</div>`;
}
