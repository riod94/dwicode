"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs"), os = require("node:os"), path = require("node:path");
const recovery = require("../desktop/recovery");
const root = fs.mkdtempSync(path.join(os.tmpdir(), "dwicode-recovery-test-"));
const file = path.join(root, "recovery.json");
try {
  recovery.save(file, { "dwicode.drafts": { a: "first", b: "other" }, "dwicode.sideWidth": "300" });
  recovery.save(file, { "dwicode.drafts": { a: "latest" } });
  recovery.ack(file, { "dwicode.drafts": { a: "first", b: "other" }, "dwicode.sideWidth": "300" });
  assert.deepEqual(recovery.read(file), { "dwicode.drafts": { a: "latest" } });
  recovery.ack(file, { "dwicode.drafts": { a: "latest" } });
  assert.deepEqual(recovery.read(file), {});
  assert.throws(() => recovery.save(file, { credentials: "forbidden" }));
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
} finally { fs.rmSync(root, { recursive: true, force: true }); }
