import test from 'node:test';
import assert from 'node:assert/strict';
import { wrap } from './src/text.js';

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
