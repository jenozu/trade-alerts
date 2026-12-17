// Standalone wire verifier for synthetic interoperability, NOT extension code.
import {createPublicKey, verify} from 'node:crypto';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
function canonical(v,depth=0){
  assert(depth<=8);
  if(v===null||typeof v==='boolean')return JSON.stringify(v);
  if(typeof v==='string'){assert(v.length<=512&&/^[\x20-\x7e]*$/.test(v));return JSON.stringify(v);}
  if(typeof v==='number'){assert(Number.isSafeInteger(v)||(Math.abs(v)<=1000000&&Number.isSafeInteger(v*4)));return JSON.stringify(v);}
  if(Array.isArray(v)){assert(v.length<=100);return '['+v.map(x=>canonical(x,depth+1)).join(',')+']';}
  assert(v&&Object.getPrototypeOf(v)===Object.prototype&&Object.keys(v).length<=100);
  return '{'+Object.keys(v).sort().map(k=>canonical(k,depth+1)+':'+canonical(v[k],depth+1)).join(',')+'}';
}
function verifyValue(value,sig,spki){
  return verify('sha256',Buffer.from(canonical(value),'ascii'),
    {key:createPublicKey({key:Buffer.from(spki,'base64'),format:'der',type:'spki'}),dsaEncoding:'ieee-p1363'},
    Buffer.from(sig,'base64'));
}
const g=JSON.parse(readFileSync(new URL('./golden.json',import.meta.url),'utf8'));
assert.equal(canonical(g.value),g.canonical);
assert(verifyValue(g.value,g.signature,g.public_key));
assert(!verifyValue({...g.value,price:20005.5},g.signature,g.public_key));
if(process.argv.includes('--stdin')){
  const {envelope,public_key}=JSON.parse(readFileSync(0,'utf8'));
  const {signature,...value}=envelope;
  assert(verifyValue(value,signature,public_key));
  assert(!verifyValue({...value,request_nonce:value.request_nonce+'x'},signature,public_key));
  assert(!verifyValue({...value,publication_event_seq:value.publication_event_seq+1},signature,public_key));
}
console.log('B06-A synthetic wire verification passed');
