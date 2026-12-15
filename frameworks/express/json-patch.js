'use strict';

// The json profile's patch: RFC 6902's add, remove and replace, applied to the
// document in order, each path a JSON Pointer (RFC 6901) read on the document
// the operations before it left. An operation that doesn't apply throws a
// PatchError, which the route answers with a 400.
class PatchError extends Error {}

const INDEX = /^(0|[1-9][0-9]*)$/;

// An array index: digits, without a leading zero, below n
function index(token, n) {
    if (!INDEX.test(token) || Number(token) >= n) throw new PatchError(`${token} is not an index below ${n}`);
    return Number(token);
}

function isObject(v) {
    return v !== null && typeof v === 'object' && !Array.isArray(v);
}

function child(v, token) {
    if (Array.isArray(v)) return v[index(token, v.length)];
    if (isObject(v) && Object.hasOwn(v, token)) return v[token];
    throw new PatchError(`nothing to go into at ${token}`);
}

function applyPatch(doc, ops) {
    if (!Array.isArray(ops)) throw new PatchError('the patch is not an array');
    for (const op of ops) {
        if (!isObject(op) || typeof op.path !== 'string' || op.path[0] !== '/') {
            throw new PatchError('an operation without a JSON Pointer path');
        }
        // "~1" is "/" and "~0" is "~", read in that order: "~01" is "~1"
        const tokens = op.path.slice(1).split('/').map(t => t.replaceAll('~1', '/').replaceAll('~0', '~'));
        let parent = doc;
        for (let i = 0; i < tokens.length - 1; i++) parent = child(parent, tokens[i]);
        const last = tokens[tokens.length - 1];
        const name = op.op;
        if ((name === 'add' || name === 'replace') && !Object.hasOwn(op, 'value')) {
            throw new PatchError(`${name} ${op.path} has no value`);
        }
        if (Array.isArray(parent)) {
            if (name === 'add') parent.splice(last === '-' ? parent.length : index(last, parent.length + 1), 0, op.value);
            else if (name === 'remove') parent.splice(index(last, parent.length), 1);
            else if (name === 'replace') parent[index(last, parent.length)] = op.value;
            else throw new PatchError(`the operation ${name} is not add, remove or replace`);
        } else if (isObject(parent)) {
            const has = Object.hasOwn(parent, last);
            if (name === 'add' || (name === 'replace' && has)) parent[last] = op.value;
            else if (name === 'remove' && has) delete parent[last];
            else throw new PatchError(`${name} ${op.path} does not apply`);
        } else {
            throw new PatchError(`${op.path} goes into a value that is not an object or an array`);
        }
    }
    return doc;
}

module.exports = { applyPatch, PatchError };
