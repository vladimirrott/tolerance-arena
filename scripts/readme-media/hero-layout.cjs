'use strict';
// SPDX-License-Identifier: EUPL-1.2
// The layout of the viewer pane of the hero clip: the 3D stage on top, a caption strip under it.
//
//   node hero-layout.cjs WxH   print the layout as JSON
//
// The strip holds two lines of the recorded caption. The stage takes the rest of the pane.

const MIN_STAGE = 300;

function layout(width, height) {
  if (!Number.isInteger(width) || !Number.isInteger(height) || width < 1 || height < 1) {
    throw new Error(`the pane size ${width}x${height} is not two whole numbers`);
  }
  const fontSize = Math.max(14, Math.round(width / 56));
  const lineHeight = Math.round(fontSize * 1.4);
  const padding = Math.round(fontSize * 0.6);
  const captionHeight = 2 * lineHeight + 2 * padding;
  const stageHeight = height - captionHeight;
  if (stageHeight < MIN_STAGE) {
    throw new Error(`the pane ${width}x${height} is too short: the stage keeps ${stageHeight} px, it needs ${MIN_STAGE}`);
  }
  return { width, height, stage_height: stageHeight, caption_height: captionHeight, font_size: fontSize, line_height: lineHeight, padding };
}

module.exports = { layout };

if (require.main === module) {
  try {
    const [w, h] = (process.argv[2] ?? '').split('x').map(Number);
    console.log(JSON.stringify(layout(w, h)));
  } catch (error) {
    console.error(`!! ${error.message}`);
    process.exit(1);
  }
}
