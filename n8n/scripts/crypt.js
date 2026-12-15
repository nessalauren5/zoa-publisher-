const fs=require('fs'), c=require('crypto'), {pipeline}=require('stream/promises')
async function run(){
 const [mode,keyfile,src,dst]=process.argv.slice(2)
 const key=fs.readFileSync(keyfile)
 if(key.length!==32) throw Error()
 const out=fs.createWriteStream(dst,{flags:'wx',mode:0o600})
 if(mode==='seal'){
  const iv=c.randomBytes(12), cipher=c.createCipheriv('aes-256-gcm',key,iv)
  out.write(iv)
  await pipeline(fs.createReadStream(src),cipher,out)
  fs.appendFileSync(dst,cipher.getAuthTag())
 }else{
  const fd=fs.openSync(src,'r'), end=fs.fstatSync(fd).size-16
  function part(p,n){const b=Buffer.alloc(n);fs.readSync(fd,b,0,n,p);return b}
  const cipher=c.createDecipheriv('aes-256-gcm',key,part(0,12))
  cipher.setAuthTag(part(end,16))
  await pipeline(fs.createReadStream(src,{start:12,end:end-1}),cipher,out)
 }
}
run().catch(()=>{console.error('Encryption or authentication failed');process.exitCode=1})
