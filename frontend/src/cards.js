import { modal, date } from './ui.js';

import { wrap } from './text.js';
export function share(title, status, rows) {
  try {
    const canvas = document.createElement('canvas');
    canvas.width = 960;
    canvas.height = 1440;
    const ctx = canvas.getContext('2d');
    ctx.font = '32px sans-serif';
    const lines = rows.flatMap((row) => wrap(row, (t) => ctx.measureText(t).width, 796));
    const pages = Math.max(1, Math.ceil(lines.length / 20));
    const timestamp = date(Date.now());
    const images = [];
    for (let page = 0; page < pages; page++) {
      ctx.fillStyle = '#faf8f3';
      ctx.fillRect(0, 0, 960, 1440);
      ctx.strokeStyle = '#bf3c27';
      ctx.lineWidth = 3;
      ctx.strokeRect(34, 34, 892, 1372);
      ctx.fillStyle = '#bf3c27';
      ctx.font = 'bold 34px sans-serif';
      ctx.fillText('微企鹅杯   /   S1', 80, 112);
      ctx.textAlign = 'right';
      ctx.fillText(status, 880, 112);
      ctx.textAlign = 'left';
      ctx.fillStyle = '#25221e';
      ctx.font = 'bold 54px serif';
      ctx.fillText(title, 80, 207, 795);
      ctx.fillStyle = '#bf3c27';
      ctx.fillRect(80, 247, 800, 5);
      ctx.font = '32px sans-serif';
      ctx.fillStyle = '#25221e';
      lines.slice(page * 20, (page + 1) * 20).forEach((line, i) => ctx.fillText(line, 80, 325 + i * 51));
      ctx.font = '25px sans-serif';
      ctx.fillStyle = '#706859';
      ctx.fillText(timestamp + '　北京时间', 80, 1360);
      ctx.textAlign = 'right';
      ctx.fillText(page + 1 + ' / ' + pages, 880, 1360);
      ctx.textAlign = 'left';
      images.push(
        `<img class="share-image" alt="${page + 1} / ${pages}" src="${canvas.toDataURL('image/png')}">`,
      );
    }
    modal('长按图片保存', images.join(''));
  } catch {
    modal('图片生成失败', '<p>请关闭后重试，页面文字仍可查看。</p>');
  }
}
