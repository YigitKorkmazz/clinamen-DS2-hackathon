const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync('app/static/app.js', 'utf8');
const line = app.split('\n').find(l => l.includes('const newestChats ='));
assert.ok(line, 'newestChats is defined in app.js');
const context = {};
vm.createContext(context);
vm.runInContext(line.trim().replace(/^const /, 'var '), context);
// 60 chats, oldest first (new chats are appended): the newest one must survive a save and reload.
const chats = Array.from({length: 60}, (_, i) => ({id: `c${i}`, updatedAt: 1000 + i}));
const kept = context.newestChats(chats);
assert.equal(kept.length, 50);
assert.ok(kept.some(c => c.id === 'c59'), 'the newest chat is kept');
assert.ok(!kept.some(c => c.id === 'c0'), 'the oldest chat is dropped');
assert.equal(chats[0].id, 'c0', 'the list in memory is not reordered');
console.log('saving keeps the 50 most recently used chats');
