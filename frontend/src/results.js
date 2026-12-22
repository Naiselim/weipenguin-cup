import {
  $,
  api,
  root,
  esc,
  path,
  query,
  link,
  button,
  empty,
  head,
  list,
  badges,
  signed,
  periodSelect,
  games,
  boardName,
  modal,
} from './ui.js';
import { share } from './cards.js';
const change = (x) =>
  `${boardName(x.board)} · ${x.nickname}　${signed(x.delta)}　${x.previous ? x.previous + ' → ' + x.rank : '新上榜 #' + x.rank}${x.overtook ? ' · 反超登顶' : ''}`;
const changeList = (rows) =>
  `<div class="sheet">${list(rows, (x) => `<div>${esc(change(x))}</div>`)}</div>`;
const award = (x) => `${x.name} ${boardName(x.board)}　${x.names.join('、')}`;
const titleRow = (t) => t.name + ' ×' + t.count + ' ' + signed(t.delta);
const matchup = (m) => games[m.stage] + ' · ' + m.team_a + ' 号队 对 ' + m.team_b + ' 号队';
function filter() {
  if ($('#filter'))
    $('#filter').onchange = (e) => {
      query.set('period', e.target.value);
      location.search = query;
    };
}
const breakdown = (row) => '话事人 ' + signed(row.tracks.captain) + '　·　宝可梦 ' + signed(row.tracks.pokemon);
function stats(row) {
  return [
    row.nickname + ' · 第 ' + row.rank + ' 名　净分 ' + signed(row.total),
    '正分 ' + row.positive + '　负分称号 ' + row.negative_count + ' 次　到阵 ' + row.appearances + ' 期',
    row.games
      ? '战绩 ' +
        row.wins +
        ' 胜 / ' +
        row.games +
        ' 局　胜率 ' +
        Math.round((row.wins / row.games) * 100) +
        '%'
      : '暂无战绩',
    ...row.titles.map(titleRow),
    ...row.honors,
  ];
}
export async function standings(h) {
  const board = ['captain', 'pokemon'].includes(query.get('board')) ? query.get('board') : 'total';
  const period = query.get('period') || 'all';
  const d = await api('standings?board=' + board + '&period=' + encodeURIComponent(period));
  root.innerHTML =
    head(
      boardName(board),
      d.tentative
        ? '暂定成绩 · 包含本期已录入对局，赛果更正后同步重算。'
        : '选人称号即时入账，对局称号按期确认。点开选手查看明细。',
      periodSelect(h, period),
    ) +
    `<div class="actions">${list(['total', 'captain', 'pokemon'], (b) => link('/standings?board=' + b + '&period=' + esc(period), boardName(b), b === board))}${link('/honors', '赛季荣誉')}${link('/grudges', '恩怨板')}</div>` +
    (d.rows.length
      ? `<div class="sheet">${list(
          d.rows,
          (
            r,
          ) => `<details><summary><span class="rank">${r.rank}</span> ${esc(r.nickname)} ${badges(r)} <b class="score">${signed(r.total)} 分</b></summary>
 ${board === 'total' ? '<p>' + breakdown(r) + '</p>' : ''}<p>${esc(stats(r).slice(1, 3).join('　·　'))}</p><div class="actions">${list(r.titles, (t) => `<span class="badge">${titleRow(t)}</span>`)}</div>
 ${h.current_player?.id === r.player_id ? button('个人战绩卡', `data-card="${r.player_id}"`) : ''}</details>`,
        )}</div>`
      : empty('还没有积分记录', '选人或比赛产生称号后，成绩会显示在这里。'));
  filter();
  root.querySelectorAll('[data-card]').forEach(
    (b) =>
      (b.onclick = async () => {
        try {
          const [scores, relations, hall] = await Promise.all([
            api('standings?official=true&board=total'),
            api('grudges'),
            api('honors'),
          ]);
          const player = scores.rows.find((x) => x.player_id === Number(b.dataset.card));
          if (!player || !hall.history.length)
            return modal('个人战绩卡', '<p>本期正式结算后可生成战绩卡。</p>');
          const lines = stats(player);
          lines.splice(1, 0, breakdown(player));
          for (const r of relations.grudges.filter((x) => [x.a, x.b].includes(player.player_id))) {
            const wins = r.records.filter((m) => m.winners.includes(player.player_id)).length;
            lines.push(
              '宿敌 · ' +
                r.names[r.a === player.player_id ? 1 : 0] +
                '　' +
                wins +
                ' 胜 / ' +
                r.count +
                ' 局',
            );
          }
          share(
            '总榜 · 个人战绩',
            '截至第 ' + hall.history.at(-1).period + ' 期 · 正式',
            lines,
          );
        } catch (e) {
          modal('暂时无法生成', esc(e.message));
        }
      }),
  );
}
export async function grudges() {
  const d = await api('grudges');
  root.innerHTML =
    head(
      '恩怨板',
      '只展示双方互填的关系。混填按宿敌算，交手记录在当期结算后更新。',
      link('/standings', '积分总榜'),
    ) +
    list(
      ['grudges', 'bonds'],
      (k, i) => `<h2 class="block-title">${i ? '羁绊' : '恩怨局'} · ${d[k].length}</h2>
 ${
   d[k].length
     ? `<div class="grid">${list(
         d[k],
         (r) => `<section class="panel compact"><h3>${r.names.map(esc).join(i ? ' &amp; ' : ' VS ')}</h3>
 <p>${r.count ? `${i ? '同队' : '交手'} ${r.count} 局` : `尚未${i ? '同队' : '交手'} · 已 ${r.periods} 期`}</p>
 ${list(r.records, (x) => `<a class="text-link" href="/report/${x.match_id}">第 ${x.period} 期 · ${i ? (x.winners.length ? '共同获胜' : '同队落败') : esc(r.names[x.winners.includes(r.a) ? 0 : 1]) + ' 胜'} ↗</a>`)}</section>`,
       )}</div>`
     : empty('还没有成立的关系')
 }`,
    );
}
export async function honors(h) {
  const d = await api('honors');
  root.innerHTML =
    head(
      '荣誉与名人堂',
      d.status === 'ended_early'
        ? '赛季提前结束。保留已确认的各期荣誉，赛季大奖空缺。'
        : '每期正式结算后更新。并列共享荣誉，标识仅用于展示。',
      link('/standings', '积分总榜'),
    ) +
    (d.hall.length
      ? `<section class="panel"><h2>S1 名人堂</h2>${list(d.hall, (x) => `<p>${esc(award(x))} · ${x.value}</p>`)}</section>`
      : '') +
    (d.history.length
      ? list(
          d.history.reverse(),
          (
            p,
          ) => `<section class="panel block-title"><div class="section-head"><h2>第 ${p.period} 期 · ${p.champion} 号队夺冠</h2>${button('生成海报', `data-poster="${p.period}"`)}</div>
 <div class="awards">${list(p.awards, (x) => `<div><b>${x.name}</b><small>${boardName(x.board)}</small><p>${x.names.map(esc).join('、')}</p></div>`)}</div>
 <details><summary>本期名次变化</summary>${changeList(p.changes)}</details></section>`,
        )
      : empty('等待首期正式结算', '首期结束后，领头鹅、两项积分第一和冠军队员将带着荣誉进入下一期。'));
  root.querySelectorAll('[data-poster]').forEach(
    (b) =>
      (b.onclick = async () => {
        const p = (await api('honors?period=' + b.dataset.poster)).history[0];
        share('第 ' + p.period + ' 期 · ' + p.champion + ' 号队夺冠', '正式', [
          ...p.awards.map(award),
          '本期名次变化',
          ...p.changes.map(change),
        ]);
      }),
  );
}
export async function report() {
  const id = path.split('/').at(-1);
  const d = await api('reports/' + id);
  const m = d.match;
  const title = '第 ' + d.period + ' 期 · ' + games[m.stage],
    status = d.status === 'official' ? '正式' : '暂定';
  const result =
    matchup(m) + '　' + m.winner_team + ' 号队胜' + (m.status === 'forfeit' ? '（判负）' : '');
  const next = d.next_match ? '下一场 · ' + matchup(d.next_match) : '';
  const event = (x) =>
    x.nickname + '　' + x.name + ' ' + signed(x.delta) + (x.peer ? ' · ' + x.peer : '');
  root.innerHTML =
    head(title + '战报', status + '成绩 · ' + esc(result), button('生成图片', 'id="share"', true)) +
    `<div class="cols"><div><h2>本局称号</h2><div class="sheet">${list(d.events, (x) => `<div>${esc(event(x))}</div>`)}</div></div>
 <div><h2>总榜变化</h2>${changeList(d.changes)}</div></div><div class="actions">${link('/bracket', '查看对阵')}${esc(next)}</div>`;
  $('#share').onclick = async () => {
    const latest = await api('reports/' + id).catch(() => null);
    if (JSON.stringify(d) !== JSON.stringify(latest))
      return modal('战报已变更', '<a href="' + path + '">刷新后重新生成</a>');
    share(title, status, [result, ...d.events.map(event), '总榜变化', ...d.changes.map(change), next]);
  };
}
