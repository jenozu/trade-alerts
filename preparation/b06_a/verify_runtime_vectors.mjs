/* Offline Node verifier for runtime-derived cross-language schema-v2 vectors.
 * Never opens sockets, browser, transport, or live provider. */
import {createPublicKey,verify,createHash,createHmac} from 'node:crypto';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const canonical=(value,depth=0)=>{
  assert(depth<=8);
  if(value===null||typeof value==='boolean'||typeof value==='string')return JSON.stringify(value);
  if(typeof value==='number'){assert(Number.isSafeInteger(value)||(Math.abs(value)<=1000000&&Number.isSafeInteger(value*4)));return JSON.stringify(value);}
  if(Array.isArray(value))return '['+value.map(v=>canonical(v,depth+1)).join(',')+']';
  assert(value&&Object.getPrototypeOf(value)===Object.prototype);
  return '{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+canonical(value[k],depth+1)).join(',')+'}';
};
const file=JSON.parse(readFileSync(new URL('./runtime_vectors.json',import.meta.url),'utf8'));
assert.equal(file.schema_version,2);
assert.equal(file.purpose,'current_contextual_projection');
const key=createPublicKey({key:Buffer.from(file.public_key,'base64'),format:'der',type:'spki'});
assert.equal(createHash('sha256').update(Buffer.from(file.public_key,'base64')).digest('hex'),file.key_id);
for(const v of file.positive_and_signed_negative){
  const e=v.response;
  const {signature,...unsigned}=e;
  assert.equal(e.schema_version,2);assert.equal(e.purpose,file.purpose);
  assert.equal(e.key_id,file.key_id);assert.equal(e.request_nonce,JSON.parse(v.request_wire).nonce);
  assert(verify('sha256',Buffer.from(canonical(unsigned),'ascii'),{key,dsaEncoding:'ieee-p1363'},Buffer.from(signature,'base64')));
  assert(!verify('sha256',Buffer.from(canonical({...unsigned,publication_event_seq:unsigned.publication_event_seq+1}),'ascii'),{key,dsaEncoding:'ieee-p1363'},Buffer.from(signature,'base64')));
  if(e.context_current){
    assert.equal(e.reason,'current');assert.equal(e.meta.revision,0);
    assert.equal(e.readiness,'context_ready_analysis_pending');
    assert.equal(e.meta.originalExpiresAt,Math.min(e.meta.serverLeaseExpiresAt,e.meta.providerExpiresAt,e.meta.completedExpiresAt));
    assert.equal(e.payload.expiresAt,e.meta.originalExpiresAt);
    assert.equal(e.meta.contract_id,file.identity.contract_id);
    assert.deepEqual(e.unavailable,['support','resistance','liquidity']);
    assert.equal(e.payload.lines.length,8);
  }else{assert(!Object.hasOwn(e,'payload'));assert(!Object.hasOwn(e,'meta'));}
}
assert.equal(file.negative_projection.historical,'NOT_CURRENT_CONTEXT');
assert.equal(file.negative_projection.stale,'STALE_CONTEXT');
assert.equal(file.negative_projection.expired,'EXPIRED');
assert.equal(file.negative_projection.wrong_stage,'CONTEXT_REVISION');
console.log('B02/B06 runtime cross-language schema-v2 golden vectors PASS');
