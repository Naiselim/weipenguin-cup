import test from 'node:test';
import assert from 'node:assert/strict';
import { posterLines, wrap } from './src/text.js';

test('长昵称换行保留汉字、标点和 emoji', () => {
  const text = '🐧企鹅队长 · ' + '四号位'.repeat(15);
  const lines = wrap(text, (s) => [...s].length, 12);
  assert.equal(lines.join(''), text);
  assert.ok(lines.every((line) => [...line].length <= 12));
  assert.ok(lines.length > 1);
});

test('恰好填满一行时不换行', () => {
  assert.deepEqual(
    wrap('微企鹅杯', (s) => s.length, 4),
    ['微企鹅杯'],
  );
});

test('当期海报包含冠军阵容、当期荣誉与名次变化', () => {
  const lines = posterLines({
    champion: 2,
    champion_team: [{ nickname: '队长甲' }, { nickname: '选手乙' }],
    awards: [
      { name: '当期 MVP', board: 'captain', names: ['队长甲'] },
      { name: '领头鹅', board: 'total', names: ['选手丙'] },
    ],
    changes: [
      { board: 'total', nickname: '选手乙', delta: 4, previous: 5, rank: 4 },
    ],
  });
  assert.equal(lines[0], '冠军阵容 · 2 号队：队长甲、选手乙');
  assert.ok(lines.includes('当期 MVP 话事人积分　队长甲'));
  assert.ok(lines.includes('领头鹅 总榜　选手丙'));
  assert.ok(lines.includes('总榜 · 选手乙　+4　5 → 4'));
});
