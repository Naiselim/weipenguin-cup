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
  modal,
  kindName,
  decisions,
  games,
  date,
} from './ui.js';

const why = field('操作原因', 'reason', 'required maxlength="300"');
const mmr = field('更正后的天梯分', 'mmr', 'type="number" min="1" max="20000" required');
const options = (items) =>
  list(items, ([value, label]) => `<option value="${value}">${esc(label)}</option>`);
const select = (label, name, items) =>
  `<label class="field">${label}<select name="${name}" required>${options(items)}</select></label>`;
const op = (name, key, id = '') => button(name, `data-op="${key}" data-id="${id}"`);
const section = (title, html, open = false) =>
  `<details class="panel ops-block" ${open ? 'open' : ''}><summary>${title}</summary>${html}</details>`;
function action(title, url, body = '', transform = (data) => data) {
  modal(title, form('action', body || '<p>请确认执行本次操作。所有运营操作都会留存记录。</p>'));
  onForm('#action', async (data) => {
    await api('ops/' + url, transform(data));
    location.reload();
  });
}
export async function ops(h) {
  let d;
  try {
    d = await api('ops/state');
  } catch (e) {
    if (e.status !== 401) throw e;
    root.innerHTML =
      head('运营台', '运营会话独立于选手登录，12 小时有效。') +
      `<div class="narrow">${form('ops-login', field('运营口令', 'password', 'required type="password" autocomplete="current-password"'), '登录运营台')}</div>`;
    onForm('#ops-login', async (data) => {
      await api('ops/login', data);
      location.reload();
    });
    return;
  }
  const p = d.period,
    open = d.status === 'score_public',
    ended = ['finished', 'ended_early'].includes(d.status);
  const before = ['signup', 'score_public', 'score_locked'].includes(d.status);
  const cases = (
    await Promise.all(['score-disputes', 'player-reports'].map((k) => api('ops/' + k)))
  ).flat();
  const name = (id) => d.players.find((x) => x.player_id === id)?.nickname || '已删除-' + id;
  const roster = p
    ? p.captains.map((id, i) => ({
        id: i + 1,
        players: [id, ...p.picks.filter((x) => x.team_id === i + 1).map((x) => x.player_id)],
      }))
    : [];
  for (const x of p?.changes || []) {
    const team = roster[x.team_id - 1];
    team.players = team.players.filter((id) => id !== x.out_player_id);
    if (x.in_player_id) team.players.push(x.in_player_id);
  }
  const phaseActions =
    {
      signup: [['关闭报名', 'close-registration']],
      score_public: [
        ['提前锁分', 'lock-score'],
        ['延长复核', 'extend-score-lock'],
        ['重开报名', 'reopen-registration'],
      ],
      score_locked: [
        ['开放投票', 'vote/open'],
        ['重开报名', 'reopen-registration'],
      ],
      captain_vote: [['关闭投票并计票', 'vote/close']],
    }[d.status] || [];
  const mayOpen = d.status === 'captains_set' || (d.status === 'ongoing' && p.status === 'settled');
  const people = list(d.players, (u) => {
    const id = u.player_id;
    return `<details><summary>${esc(u.nickname)}　${u.mmr} 分　${d.captains.includes(id) ? '话事人' : d.reserves.includes(id) ? '候补' : u.willing_captain && !d.excluded.includes(id) ? '愿意带队' : ''} ${u.review ? '<span class="badge">同 IP 多人报名，待复核</span>' : ''}</summary>
 <p>好友代码 · ${esc(u.steam_friend_code)}</p>
 <div class="actions">${open ? op('更正分数', 'correct', id) : ''}
 ${before && u.willing_captain && !d.excluded.includes(id) ? op('移出候选', 'exclude', id) : ''}
 ${!ended && d.captains.includes(id) ? op('话事人退出', 'withdraw', id) : ''}
 ${!ended && d.reserves.includes(id) ? op('登记拒绝', 'decline', id) : ''}
 ${op('重置密码', 'reset', id)}${op('匿名化', 'anonymize', id)}${d.status === 'signup' ? op('删除报名', 'delete', id) : ''}</div></details>`;
  });
  const casesHTML = list(
    cases,
    (
      r,
    ) => `<div><strong>#${r.id}　${esc(name(r.author))} → ${esc(name(r.target))} · ${kindName[r.kind]} · ${decisions[r.status]}</strong>
 <p>${esc(r.note)}</p>${r.extracted ? `<p>初审 · ${esc(r.extracted.nickname)}　${r.extracted.mmr} 分　置信度 ${r.extracted.confidence}</p>` : ''}
 ${r.reply !== null ? `<p>本人说明 · ${esc(r.reply)}</p>` : ''}
 <div class="actions">${list(Object.entries(r.images), ([side, id]) => `<a target="_blank" rel="noopener" class="text-link" href="/api/ops/evidence/${id}">${side === 'reply' ? '回复截图' : '原始截图'} ↗</a>`)}
 ${open && ['pending_manual', 'pending_confirm', 'appealed'].includes(r.status) ? op('复核处理', 'review', r.id) : ''}</div></div>`,
  );
  const matchHTML = p
    ? list(
        p.matches,
        (m) => `<div><h3>${games[m.stage]} · ${m.team_a || '待定'} 对 ${m.team_b || '待定'}</h3>
 <p>${m.winner_team ? m.winner_team + ' 号队胜' : m.status === 'void' ? '作废，等待重赛' : '待赛'}</p><div class="actions">
 ${!ended && p.status === 'drafted' && m.team_a && m.team_b ? op('录入或更正', 'result', m.id) : ''}
 ${m.winner_team ? link('/report/' + m.id, '单局战报') : ''}</div></div>`,
      )
    : '';
  root.innerHTML =
    head(
      '运营台',
      h.stage_label + '　·　' + h.player_count + ' 人报名，' + h.candidate_count + ' 位候选',
      op('退出运营台', 'logout'),
    ) +
    `<div class="panel"><h2>赛季进程</h2><p>${p ? '第 ' + p.id + ' 期 · ' + stages[p.status] : open ? '公示截止 · ' + date(h.score_lock_at) : 'S1 · 共 ' + h.periods_total + ' 期'}</p>
 <div class="actions">${list(phaseActions, ([label, k]) => op(label, k))}${mayOpen ? op('开启第 ' + ((p?.id || 0) + 1) + ' 期', 'open') : ''}${op('设置联赛网址', 'league-url')}
 ${!ended ? op('提前结束赛季', 'end') : ''}${op('全部登出', 'logout-all')}</div></div>` +
    (p
      ? section(
          '本期比赛',
          `<div class="sheet">${matchHTML || '<p>选人完成后录入赛果。出勤和选人由话事人操作。</p>'}</div>
 <div class="actions">${!ended && ['closed', 'drafting', 'drafted'].includes(p.status) ? op('标记放鸽子', 'no-show') : ''}
 ${!ended && p.status === 'drafted' ? op('替补或少打', 'change') + op('预览结算', 'settle') : ''}${p.status === 'settled' ? link('/honors', '查看海报') : ''}</div>`,
          true,
        )
      : '') +
    section(
      '分数异议与举报 · ' + cases.length,
      `<div class="sheet">${casesHTML || '暂无记录'}</div>`,
      open,
    ) +
    section('报名管理 · ' + d.players.length, `<div class="sheet">${people || '暂无报名'}</div>`) +
    section(
      '最近 30 条审计记录',
      `<div class="sheet">${list(d.audit, (x) => `<details><summary>${date(x.at)}　${esc(x.actor)} · ${esc(x.action)}</summary><pre>${esc(JSON.stringify(x.detail, null, 2))}</pre></details>`)}</div>`,
    );
  root.onclick = async (e) => {
    const b = e.target.closest('[data-op]');
    if (!b) return;
    const key = b.dataset.op,
      id = Number(b.dataset.id),
      label = b.textContent + (id ? ' · ' + name(id) : '');
    const per = `periods/${p?.id}/`;
    const cap = `season/captains/${id}/`;
    const actions = {
      logout: () => action('退出运营台', 'logout'),
      'logout-all': () => action('注销全部运营会话', 'logout-all'),
      end: () => action('提前结束赛季，冻结当期进度', 'season/end', why),
      'league-url': () =>
        action(
          label,
          'season/league-url',
          field('Steam 联赛链接', 'league_url', 'required type="url"', h.league_url),
        ),
      'extend-score-lock': () =>
        action(
          label,
          'season/extend-score-lock',
          field('顺延分钟数', 'minutes', 'type="number" min="1" max="1440" required') + why,
          (x) => ({ ...x, minutes: +x.minutes }),
        ),
      open: () => action(label, 'periods/open'),
      correct: () =>
        action(label, 'season/score-correct', mmr + why, (x) => ({ ...x, mmr: +x.mmr, player_id: id })),
      exclude: () => action(label, `season/candidates/${id}/exclude`, why),
      withdraw: () =>
        action(label, cap + 'withdraw', '<p>记临阵脱逃 −7 分。没有候补时赛季会提前结束。</p>' + why),
      decline: () => action(label, cap + 'decline', '<p>拒绝接任记临阵脱逃 −7 分。</p>' + why),
      reset: () =>
        action(
          label,
          `players/${id}/reset-password`,
          field(
            '新密码，原会话将全部失效',
            'new_password',
            'required type="password" minlength="6" maxlength="32"',
          ),
        ),
      anonymize: () => action(label, `players/${id}/delete`, why, (x) => ({ ...x, mode: key })),
      delete: () => action(label, `players/${id}/delete`, why, (x) => ({ ...x, mode: key })),
      'no-show': () =>
        action(
          '标记放鸽子',
          per + 'no-show',
          select(
            '缺席者',
            'player_id',
            [
              ...p.roster.map((r) => r.player_id),
              ...p.changes.map((c) => c.in_player_id).filter(Boolean),
            ].map((i) => [i, name(i)]),
          ) +
            '<p>选人开始后在任话事人放鸽子记话事人积分 −7 分，请其余 19 人喝奶茶。其他人请受影响 9 人，图个乐，自愿。</p>' +
            field('备注', 'note'),
          (x) => ({ ...x, player_id: +x.player_id }),
        ),
      change: () =>
        action(
          '缺人逐位登记，先补位，补不满再协商少打',
          per + 'roster-change',
          select(
            '缺席选手',
            'out',
            roster.flatMap((t) => t.players.map((i) => [t.id + '-' + i, t.id + ' 号队 · ' + name(i)])),
          ) +
            select('补位方式', 'sub', [
              [0, '少打一人'],
              ...d.players
                .filter(
                  (x) =>
                    !p.absent.includes(x.player_id) &&
                    !p.roster.some((y) => y.player_id === x.player_id) &&
                    !p.changes.some((y) => y.in_player_id === x.player_id),
                )
                .map((x) => [x.player_id, x.nickname]),
            ]) +
            field('备注', 'note'),
          (x) => ({
            team_id: +x.out.split('-')[0],
            out_player_id: +x.out.split('-')[1],
            kind: +x.sub ? 'substitute' : 'less_one',
            in_player_id: +x.sub || null,
            note: x.note,
          }),
        ),
      settle: async () => {
        const r = await api('ops/' + per + 'settle', {});
        action(
          '确认第 ' + p.id + ' 期结算',
          per + 'settle',
          `<p>冠军 · ${r.champion} 号队。将新增 ${r.events} 条称号记录，确认后不能改赛果。</p>${list(r.matches, (m, i) => `<p>${games[m.stage]} · ${m.team_a} 对 ${m.team_b}，${m.winner_team} 号队胜，${r.member_counts[i]} 人出场</p>`)}`,
          () => ({ confirm: true }),
        );
      },
      result: () => {
        const m = p.matches.find((x) => x.id === id);
        action(
          '录入 · ' + games[m.stage],
          `matches/${id}/result`,
          select('赛果', 'status', [
            ['done', '正常完赛'],
            ['forfeit', '判负'],
            ['pending', '恢复待赛'],
            ['void', '作废重赛'],
          ]) +
            select(
              '胜者',
              'winner_team',
              [m.team_a, m.team_b].map((i) => [i, i + ' 号队 · ' + name(p.captains[i - 1])]),
            ) +
            field(
              '实际开打时间 · 有换人时必填，按设备时区',
              'played_at',
              'type="datetime-local" step="1"',
            ) +
            field('Dota 对局 ID · 选填', 'dota_match_id', 'inputmode="numeric"', m.dota_match_id) +
            button('从 OpenDota 核对', 'type="button" id="check-dota"') +
            '<p class="hint" id="checked"></p>' +
            field('备注', 'note'),
          (x) => ({
            ...x,
            winner_team: +x.winner_team,
            played_at: x.played_at ? new Date(x.played_at).getTime() : undefined,
          }),
        );
        $('#check-dota').onclick = async () => {
          const f = $('#action'),
            msg = $('#checked');
          const dota = f.elements.dota_match_id.value.trim();
          msg.textContent = '正在核对双方阵容…';
          try {
            const data = await api(
              'ops/matches/' + m.id + '/preview?dota_match_id=' + encodeURIComponent(dota),
            );
            if (!f.isConnected || dota !== f.elements.dota_match_id.value.trim()) return;
            f.elements.status.value = 'done';
            f.elements.winner_team.value = data.winner_team;
            const time = new Date(data.played_at);
            f.elements.played_at.value = new Date(data.played_at - time.getTimezoneOffset() * 60000)
              .toISOString()
              .slice(0, 19);
            msg.textContent =
              '阵容一致 · 天辉为 ' +
              data.radiant +
              ' 号队，' +
              data.winner_team +
              ' 号队胜。请核对后确认录入。';
          } catch (err) {
            msg.textContent = err.message;
          }
        };
        if (m.winner_team) {
          $('#action [name=status]').value = m.status;
          $('#action [name=winner_team]').value = m.winner_team;
        }
      },
      review: () => {
        const r = cases.find((x) => x.id === id),
          dispute = r.category === 'dispute';
        const choices = dispute
          ? [
              ['reject', '驳回'],
              ['correct', '确认更正'],
            ]
          : [
              ['dismiss', '驳回'],
              ['anonymize', '成立，取消报名并匿名化'],
              ...(r.kind === 'smurf'
                ? [['correct_mmr', '成立，更正大号分数']]
                : r.kind === 'other'
                  ? [['exclude', '成立，移出候选']]
                  : []),
            ];
        action(
          '处理 · ' + name(r.target),
          (dispute ? 'score-disputes/' : 'player-reports/') + id + '/resolve',
          select('处理结果', 'decision', choices) +
            (dispute || r.kind === 'smurf'
              ? field(
                  '确认分数 · 更正时填写',
                  'mmr',
                  'type="number" min="1" max="20000"',
                  r.extracted?.mmr,
                )
              : '') +
            why,
          (x) => ({
            decision: dispute || x.decision === 'dismiss' ? x.decision : 'uphold',
            action: dispute ? undefined : x.decision,
            reason: x.reason,
            mmr: x.mmr ? +x.mmr : undefined,
          }),
        );
      },
    };
    try {
      if (actions[key]) await actions[key]();
      else action(label, 'season/' + key);
    } catch (err) {
      modal('暂时无法操作', '<p>' + esc(err.message) + '</p>');
    }
  };
}
