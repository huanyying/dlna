'use strict';
// Recover a DSH v4 session whose continuation restarted from an earlier seq after
// one or more stale restored-log boundary rows. The recovery drops exactly those
// stale rows, leaving the continuation's original seq values contiguous. It
// writes new files and never edits the input.
const fs = require('node:fs');
const zlib = require('node:zlib');
const crypto = require('node:crypto');

const [inputPath, outputZstdPath, outputPlainPath] = process.argv.slice(2);
if (!inputPath || !outputZstdPath || !outputPlainPath) {
  console.error('usage: node recover-session.cjs <input.v4.jsonl.zstd> <output.v4.jsonl.zstd> <output.jsonl>');
  process.exit(2);
}
const ZSTD_MAGIC = 4247762216;
const CHECKSUM_OPTIONS = { params: { [zlib.constants.ZSTD_c_checksumFlag]: 1 } };
const sha256 = (buffer) => crypto.createHash('sha256').update(buffer).digest('hex');

function scanZstdFrames(buffer) {
  const frames = [];
  let offset = 0;
  while (offset < buffer.length) {
    const start = offset;
    if (buffer.length - offset < 4) throw new Error(`torn zstd frame at byte ${offset}`);
    if (buffer.readUInt32LE(offset) !== ZSTD_MAGIC) throw new Error(`invalid zstd frame magic at byte ${offset}`);
    offset += 4;
    if (offset === buffer.length) throw new Error(`torn zstd frame at byte ${start}`);
    const descriptor = buffer.readUInt8(offset++);
    if ((descriptor & 24) !== 0) throw new Error(`reserved zstd frame-header bit at byte ${offset - 1}`);
    const contentSizeFlag = descriptor >>> 6;
    const singleSegment = (descriptor & 32) !== 0;
    const checksum = (descriptor & 4) !== 0;
    const dictionaryFlag = descriptor & 3;
    const dictionaryBytes = dictionaryFlag === 3 ? 4 : dictionaryFlag;
    const contentSizeBytes = contentSizeFlag === 0 ? (singleSegment ? 1 : 0) : 1 << contentSizeFlag;
    const remainingHeaderBytes = (singleSegment ? 0 : 1) + dictionaryBytes + contentSizeBytes;
    if (buffer.length - offset < remainingHeaderBytes) throw new Error(`torn zstd header at byte ${start}`);
    offset += remainingHeaderBytes;
    for (;;) {
      if (buffer.length - offset < 3) throw new Error(`torn zstd block header at byte ${start}`);
      const blockHeader = buffer.readUIntLE(offset, 3);
      offset += 3;
      const lastBlock = (blockHeader & 1) !== 0;
      const blockType = (blockHeader >>> 1) & 3;
      const blockSize = blockHeader >>> 3;
      if (blockType === 3) throw new Error(`reserved zstd block type at byte ${offset - 3}`);
      const payloadBytes = blockType === 1 ? 1 : blockSize;
      if (buffer.length - offset < payloadBytes) throw new Error(`torn zstd block at byte ${start}`);
      offset += payloadBytes;
      if (lastBlock) break;
    }
    if (checksum) {
      if (buffer.length - offset < 4) throw new Error(`torn zstd checksum at byte ${start}`);
      offset += 4;
    }
    frames.push({ start, end: offset, checksum });
  }
  return frames;
}

const source = fs.readFileSync(inputPath);
const frames = scanZstdFrames(source);
if (frames.length < 2) throw new Error('session has no event frames');
const decodedFrames = frames.map((frame) => zlib.zstdDecompressSync(source.subarray(frame.start, frame.end)));
const headerFrame = decodedFrames[0];
if (headerFrame.length === 0 || headerFrame.indexOf(0x0a) !== headerFrame.length - 1) {
  throw new Error('first zstd frame is not exactly one header line');
}
const headerText = headerFrame.subarray(0, -1).toString('utf8');
const header = JSON.parse(headerText);
if (header.type !== 'session' || header.version !== 4) {
  throw new Error(`expected session header version 4, got type=${header.type} version=${header.version}`);
}

const bodyFrameTexts = decodedFrames.slice(1).map((buffer) => buffer.toString('utf8'));
const lineBoundaryAligned = bodyFrameTexts.every((text) => text.length === 0 || text.endsWith('\n'));
const bodyText = Buffer.concat(decodedFrames.slice(1)).toString('utf8');
if (!bodyText.endsWith('\n')) throw new Error('body has no trailing newline');
const bodyLines = bodyText.slice(0, -1).split('\n');
if (bodyLines.length === 0) throw new Error('session has no event rows');
const events = bodyLines.map((line, index) => {
  let value;
  try { value = JSON.parse(line); }
  catch (error) { throw new Error(`cannot parse event row ${index + 1}: ${error.message}`); }
  return { index, line, value };
});

const firstBad = events.findIndex((event, index) => event.value.seq !== index);
if (firstBad < 0) throw new Error('session sequence is already contiguous; no recovery needed');
const removeCount = firstBad - events[firstBad].value.seq;
if (!Number.isSafeInteger(removeCount) || removeCount <= 0) {
  throw new Error(`unsupported sequence discontinuity at event row ${firstBad + 1}: expected ${firstBad}, got ${events[firstBad].value.seq}`);
}
const removeStart = firstBad - removeCount;
if (removeStart < 0) throw new Error('sequence repair would remove before the start of the log');
const removed = events.slice(removeStart, firstBad);
const removedTypes = removed.map((event) => event.value.type);
if (removed.at(-1)?.value.type !== 'session/end-seed') {
  throw new Error(`refusing to drop unexpected rows ${JSON.stringify(removedTypes)}; the stale range must end in session/end-seed`);
}
if (removed.at(-1).value.data?.inherited === true) {
  throw new Error('refusing to drop a fork-inherited end-seed marker');
}
let recoveryKind;
if (JSON.stringify(removedTypes) === JSON.stringify(['session/end-seed'])) {
  recoveryKind = 'drop-stale-end-seed';
} else if (JSON.stringify(removedTypes) === JSON.stringify(['step/end', 'turn/end', 'session/end-seed'])) {
  if (removed[1].value.data?.reason?.kind !== 'interrupted') {
    throw new Error('refusing to drop a non-interrupted turn closure');
  }
  recoveryKind = 'drop-stale-interrupted-closure';
} else {
  throw new Error(`refusing to drop unexpected rows ${JSON.stringify(removedTypes)}; expected a stale end-seed marker or an interrupted step/turn closure followed by it`);
}

const keptEvents = events.slice(0, removeStart).concat(events.slice(firstBad));
for (let index = 0; index < keptEvents.length; index++) {
  if (keptEvents[index].value.seq !== index) {
    throw new Error(`dropping the stale closure does not restore continuity at kept row ${index + 1}: got seq ${keptEvents[index].value.seq}`);
  }
}

// Check that all known event-reference fields in kept rows still resolve to an earlier row.
const indicesBySeq = new Map();
for (let index = 0; index < keptEvents.length; index++) indicesBySeq.set(keptEvents[index].value.seq, index);
function checkReference(ref, ownerIndex, label) {
  if (!Number.isSafeInteger(ref)) throw new Error(`${label} contains non-integer reference ${String(ref)}`);
  const target = indicesBySeq.get(ref);
  if (target === undefined || target >= ownerIndex) {
    throw new Error(`${label} at kept event seq ${ownerIndex} has unresolved/non-prior seq reference ${ref}`);
  }
}
function checkKnownReferences(value, ownerIndex, label) {
  if (Array.isArray(value)) {
    value.forEach((child, index) => checkKnownReferences(child, ownerIndex, `${label}[${index}]`));
    return;
  }
  if (!value || typeof value !== 'object') return;
  for (const [key, child] of Object.entries(value)) {
    if (key === 'sourceEventSeqs' || key === 'messageSeqs') {
      if (!Array.isArray(child)) throw new Error(`${label}.${key} at kept event seq ${ownerIndex} is not an array`);
      child.forEach((ref) => checkReference(ref, ownerIndex, `${label}.${key}`));
    } else if (key === 'requestSeq') {
      checkReference(child, ownerIndex, `${label}.requestSeq`);
    } else {
      checkKnownReferences(child, ownerIndex, `${label}.${key}`);
    }
  }
}
for (let index = 0; index < keptEvents.length; index++) {
  checkKnownReferences(keptEvents[index].value, index, `$`);
}

const removedIndices = new Set(removed.map((event) => event.index));
const keptLines = keptEvents.map((event) => event.line);
const encodedFrames = [source.subarray(frames[0].start, frames[0].end)];
const removedFrameNumbers = [];
const emptiedFrameNumbers = [];
let preservedBodyFrames = 0;
let recompressedBodyFrames = 0;
if (lineBoundaryAligned) {
  let lineCursor = 0;
  for (let frameIndex = 1; frameIndex < frames.length; frameIndex++) {
    const frameText = bodyFrameTexts[frameIndex - 1];
    const lineCount = frameText.split('\n').length - 1;
    const frameStart = lineCursor;
    const frameEnd = lineCursor + lineCount;
    let touchesRemoved = false;
    for (let eventIndex = frameStart; eventIndex < frameEnd; eventIndex++) {
      if (removedIndices.has(eventIndex)) { touchesRemoved = true; break; }
    }
    if (!touchesRemoved) {
      encodedFrames.push(source.subarray(frames[frameIndex].start, frames[frameIndex].end));
      preservedBodyFrames += 1;
    } else {
      removedFrameNumbers.push(frameIndex - 1);
      const remaining = [];
      for (let eventIndex = frameStart; eventIndex < frameEnd; eventIndex++) {
        if (!removedIndices.has(eventIndex)) remaining.push(bodyLines[eventIndex]);
      }
      if (remaining.length === 0) {
        emptiedFrameNumbers.push(frameIndex - 1);
      } else {
        const rebuiltFrame = remaining.join('\n') + '\n';
        encodedFrames.push(zlib.zstdCompressSync(Buffer.from(rebuiltFrame, 'utf8'), CHECKSUM_OPTIONS));
        recompressedBodyFrames += 1;
      }
    }
    lineCursor = frameEnd;
  }
  if (lineCursor !== events.length) {
    throw new Error(`frame line accounting mismatch: ${lineCursor} != ${events.length}`);
  }
} else {
  encodedFrames.push(zlib.zstdCompressSync(Buffer.from(keptLines.join('\n') + '\n', 'utf8'), CHECKSUM_OPTIONS));
  recompressedBodyFrames = 1;
  preservedBodyFrames = 0;
}

const repairedBytes = Buffer.concat(encodedFrames);
const plainBytes = Buffer.from(headerText + '\n' + keptLines.join('\n') + '\n', 'utf8');
fs.writeFileSync(outputZstdPath, repairedBytes);
fs.writeFileSync(outputPlainPath, plainBytes);

console.log(JSON.stringify({
  recovered: true,
  source: { path: inputPath, bytes: source.length, sha256: sha256(source), frames: frames.length },
  recovery: {
    kind: recoveryKind,
    firstBadEventIndex: firstBad,
    firstBadEventRow: firstBad + 1,
    expectedSeq: firstBad,
    foundSeq: events[firstBad].value.seq,
    removedEventIndices: removed.map((event) => event.index),
    removedPhysicalLines: removed.map((event) => event.index + 2),
    removedEvents: removed.map((event) => ({
      seq: event.value.seq,
      type: event.value.type,
      time: event.value.time,
      turn: event.value.data?.turn ?? null,
      step: event.value.data?.step ?? null,
      reason: event.value.data?.reason ?? null,
    })),
    keptEvents: keptEvents.length,
    lastKeptSeq: keptEvents.at(-1).value.seq,
    sourceReferencesChecked: true,
    lineBoundaryAligned,
    originalFramesTouchingRemovedRows: removedFrameNumbers,
    emptiedOriginalFrames: emptiedFrameNumbers,
    preservedBodyFrames,
    recompressedBodyFrames,
  },
  output: {
    zstdPath: outputZstdPath,
    zstdBytes: repairedBytes.length,
    zstdSha256: sha256(repairedBytes),
    plainPath: outputPlainPath,
    plainBytes: plainBytes.length,
    events: keptEvents.length,
  },
}, null, 2));
