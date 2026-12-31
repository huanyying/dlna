'use strict';
// Exercise the installed JSONL backend's exact Zstandard prefix reader on a file.
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const packages = 'C:\\Users\\Administrator\\AppData\\Local\\Programs\\DeepSeek Harness\\resources\\app.asar\\dsh\\node_modules\\@deepseek-ai';
const inputPath = process.argv[2];
if (!inputPath) {
  console.error('usage: electron validate-zstd-installed.cjs <session.v4.jsonl.zstd>');
  process.exit(2);
}

(async () => {
  const jsonl = await import(pathToFileURL(path.join(packages, 'dsh-session-persistence-jsonl/lib/index.js')).href);
  const persistence = await import(pathToFileURL(path.join(packages, 'dsh-session-persistence/lib/index.js')).href);
  const bytes = fs.readFileSync(inputPath);
  const parsed = await jsonl.JsonlSessionPersistence.prototype.readZstdPrefix.call({}, bytes, undefined);
  persistence.validateStoredEvents(parsed.meta, parsed.events, { kind: 'jsonl', path: inputPath });
  console.log(JSON.stringify({
    valid: true,
    reader: 'JsonlSessionPersistence.prototype.readZstdPrefix',
    events: parsed.events.length,
    lastSeq: parsed.events.at(-1)?.seq ?? null,
    inheritedEventCount: parsed.inheritedEventCount,
    tornTruncateTo: parsed.tornTruncateTo ?? null,
    recoveredTail: parsed.recoveredTail.length,
    header: parsed.meta,
  }, null, 2));
})().catch((error) => {
  console.error(error.stack || String(error));
  process.exit(1);
});
