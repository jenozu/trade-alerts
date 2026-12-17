// Standalone wire verifier for synthetic interoperability, NOT extension code.
import {createHash, createHmac, createPublicKey, verify} from 'node:crypto';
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
// Contract v2 golden vectors produced by make_vectors.py (synthetic test key).
const v=JSON.parse(readFileSync(new URL('./contract_vectors.json',import.meta.url),'utf8'));
const spki=v.pairing.offer.public_key,secret=Buffer.from(v.pairing.secret_hex,'hex');
const mac=(key,x)=>createHmac('sha256',key).update(canonical(x),'ascii').digest('hex');
assert.equal(createHash('sha256').update(Buffer.from(spki,'base64')).digest('hex'),v.pairing.offer.key_id);
const transcript={...v.pairing.offer,client_nonce:v.pairing.client_nonce};
assert.equal(mac(secret,transcript),v.pairing.proof);
const {signature:pairSig,...echo}=v.pairing.signed_transcript;
assert.equal(canonical(echo),canonical(transcript));
assert(verifyValue(echo,pairSig,spki));
const authKey=Buffer.from(mac(secret,{...transcript,purpose:'b06-fixture-request-key-v1'}),'hex');
for(const {wire} of v.requests){
  const {auth,...body}=JSON.parse(wire);
  assert.equal(canonical(JSON.parse(wire)),wire);
  assert.equal(mac(authKey,body),auth);
}
for(const {value:env} of v.envelopes){
  const {signature,...value}=env;
  assert.equal(env.schema_version,2);
  assert(verifyValue(value,signature,spki));
  assert(!verifyValue({...value,publication_event_seq:value.publication_event_seq+1},signature,spki));
  if(env.context_current)assert.equal(env.payload.expiresAt,env.meta.originalExpiresAt);
}
assert.deepEqual(Object.keys(v.error.value).sort(),['error','purpose','schema_version']);
console.log('B06-A synthetic wire verification passed');
