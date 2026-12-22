export function wrap(text, measure, width) {
  const lines = [];
  let line = '';
  for (const char of text) {
    if (line && measure(line + char) > width) {
      lines.push(line);
      line = '';
    }
    line += char;
  }
  lines.push(line);
  return lines;
}

function signed(value) {
  return value > 0 ? '+' + value : String(value);
}

function boardName(board) {
  return board === 'captain' ? '话事人积分' : board === 'pokemon' ? '宝可梦积分' : '总榜';
}

export function posterLines(period) {
  const roster = (period.champion_team || []).map((player) => player.nickname).join('、');
  return [
    `冠军阵容 · ${period.champion} 号队${roster ? '：' + roster : ''}`,
    ...period.awards.map(
      (item) => `${item.name} ${boardName(item.board)}　${item.names.join('、')}`,
    ),
    '本期名次变化',
    ...period.changes.map(
      (item) =>
        `${boardName(item.board)} · ${item.nickname}　${signed(item.delta)}　${
          item.previous ? item.previous + ' → ' + item.rank : '新上榜 #' + item.rank
        }${item.overtook ? ' · 反超登顶' : ''}`,
    ),
  ];
}
