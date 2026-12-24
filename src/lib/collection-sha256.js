// SHA-256 (FIPS 180-4), incremental for bounded-memory archive checksums.
// No native crypto, network, storage, or secrets are required. The same
// reviewed implementation is included verbatim in the offline verifier.
export function createArchiveSha256() {
  const K = new Uint32Array([
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
    0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
    0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
  ])
  const state = new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19])
  const words = new Uint32Array(64)
  const tail = new Uint8Array(64)
  let used = 0, total = 0, finished = false
  /** @param {number} value @param {number} shift */
  const rotr = (value, shift) => (value >>> shift) | (value << (32-shift))

  /** @param {Uint8Array} b @param {number} offset */
  function block(b, offset) {
    for(let i=0;i<16;i++) {
      const p=offset+4*i
      words[i]=(b[p]<<24)|(b[p+1]<<16)|(b[p+2]<<8)|b[p+3]
    }
    for(let i=16;i<64;i++) {
      const x=words[i-15], y=words[i-2]
      const a=rotr(x,7)^rotr(x,18)^(x>>>3), z=rotr(y,17)^rotr(y,19)^(y>>>10)
      words[i]=(words[i-16]+a+words[i-7]+z)>>>0
    }
    let a=state[0],b1=state[1],c=state[2],d=state[3],e=state[4],f=state[5],g=state[6],h=state[7]
    for(let i=0;i<64;i++) {
      const s1=rotr(e,6)^rotr(e,11)^rotr(e,25)
      const t1=(h+s1+((e&f)^(~e&g))+K[i]+words[i])>>>0
      const s0=rotr(a,2)^rotr(a,13)^rotr(a,22)
      const t2=(s0+((a&b1)^(a&c)^(b1&c)))>>>0
      h=g;g=f;f=e;e=(d+t1)>>>0;d=c;c=b1;b1=a;a=(t1+t2)>>>0
    }
    state[0]=(state[0]+a)>>>0;state[1]=(state[1]+b1)>>>0
    state[2]=(state[2]+c)>>>0;state[3]=(state[3]+d)>>>0
    state[4]=(state[4]+e)>>>0;state[5]=(state[5]+f)>>>0
    state[6]=(state[6]+g)>>>0;state[7]=(state[7]+h)>>>0
  }

  /** @param {Uint8Array} bytes */
  function update(bytes) {
    if(finished)throw new Error('SHA-256 already finalized')
    total+=bytes.byteLength
    let p=0
    if(used) {
      const count=Math.min(bytes.length,64-used)
      tail.set(bytes.subarray(0,count),used);used+=count;p+=count
      if(used<64)return
      block(tail,0);used=0
    }
    while(p+64<=bytes.length){block(bytes,p);p+=64}
    used=bytes.length-p
    if(used)tail.set(bytes.subarray(p),0)
  }

  function digest() {
    if(finished)throw new Error('SHA-256 already finalized')
    finished=true
    tail[used++]=0x80
    if(used>56){tail.fill(0,used);block(tail,0);used=0}
    tail.fill(0,used,56)
    const view=new DataView(tail.buffer)
    view.setUint32(56,Math.floor(total/0x20000000))
    view.setUint32(60,(total*8)>>>0)
    block(tail,0)
    const out=new Uint8Array(32), outView=new DataView(out.buffer)
    for(let i=0;i<8;i++)outView.setUint32(i*4,state[i])
    return out
  }
  return {update,digest}
}
