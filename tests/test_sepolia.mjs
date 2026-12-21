import assert from 'node:assert/strict';
import fs from 'node:fs';
import {execFile} from 'node:child_process';
import ganache from 'ganache';
import {JsonRpcProvider,ContractFactory,keccak256,toUtf8Bytes} from 'ethers';
const server=ganache.server({chain:{chainId:11155111},logging:{quiet:true},wallet:{totalAccounts:2}});
await server.listen(0,'127.0.0.1');
const url='http://127.0.0.1:'+server.address().port;
const provider=new JsonRpcProvider(url);
try{
 const a=JSON.parse(fs.readFileSync('frontend/public/registry-artifact.json','utf8'));
 const signer=await provider.getSigner(),registrar=(await signer.getAddress()).toLowerCase();
 const contract=await new ContractFactory(a.abi,a.bytecode,signer).deploy();
 await contract.waitForDeployment();
 const env={...process.env,ENVIRONMENT:'test',CHRONO_CHAIN_MODE:'sepolia',CHRONO_SEPOLIA_RPC_URL:url,CHRONO_CONTRACT_ADDRESS:await contract.getAddress()};
 const call=(name,payload={},override={})=>new Promise((resolve,reject)=>{
  const child=execFile(process.execPath,['scripts/chain.mjs',name],{env:{...env,...override},timeout:15000},(err,stdout)=>err?reject(err):resolve(JSON.parse(stdout)));child.stdin.end(JSON.stringify(payload));
 });
 const payload={id:keccak256(toUtf8Bytes('test ID')).slice(2),commitment:keccak256(toUtf8Bytes('fictional ciphertext')).slice(2),unlock_at:(await provider.getBlock('latest')).timestamp+600,registrar};
 const tx=await call('prepare',payload);
 assert.equal(tx.chain_id,11155111);
 await assert.rejects(call('seal',payload));
 await assert.rejects(call('deploy'));
 await assert.rejects(call('prepare',payload,{CHRONO_CHAIN_MODE:'local-chain',CHRONO_RPC_URL:url}));
 await assert.rejects(call('prepare',payload,{CHRONO_CONTRACT_ADDRESS:await signer.getAddress()}));
 const other=await provider.getSigner(1);
 await (await other.sendTransaction({to:tx.to,data:tx.data,value:0})).wait();
 const sent=await signer.sendTransaction({to:tx.to,data:tx.data,value:0});
 await sent.wait();
 assert.equal((await call('confirm',{...payload,tx_hash:sent.hash})).pending,true);
 await provider.send('evm_mine',[]);
 assert.equal((await call('confirm',{...payload,tx_hash:sent.hash})).valid,true);
 assert.equal((await call('confirm',{...payload,registrar:(await (await provider.getSigner(1)).getAddress()).toLowerCase(),tx_hash:sent.hash})).valid,false);
 const rec=await call('verify',payload);
 assert.equal(rec.commitment,payload.commitment);assert.equal(rec.registrar_matches,true);assert.equal(rec.is_unlocked,false);
 await provider.send('evm_increaseTime',[700]);await provider.send('evm_mine',[]);
 assert.equal((await call('verify',payload)).is_unlocked,true);
 console.log('Simulated Sepolia: two confirmations, registry bytecode, chain ID, user signer, no server signing, timed release passed');
}finally{await provider.destroy();await server.close()}
