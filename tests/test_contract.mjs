import assert from 'node:assert/strict';
import fs from 'node:fs';
import ganache from 'ganache';
import {BrowserProvider,ContractFactory,keccak256,toUtf8Bytes} from 'ethers';
const eip=ganache.provider({chain:{chainId:31337},logging:{quiet:true},wallet:{totalAccounts:2}});
const p=new BrowserProvider(eip);
try {
 const a=JSON.parse(fs.readFileSync('artifacts/ChronoVault.json','utf8'));
 const signer=await p.getSigner();
 const contract=await new ContractFactory(a.abi,a.bytecode,signer).deploy();
 await contract.waitForDeployment();
 const id=keccak256(toUtf8Bytes('fictional capsule')),hash=keccak256(toUtf8Bytes('ciphertext fixture'));
 const block=await p.getBlock('latest');
 const unlock=block.timestamp+90;
 await (await contract.seal(id,hash,unlock)).wait();
 assert.equal((await contract.getCapsule(id)).commitment,hash);
 assert.equal(await contract.isUnlocked(id),false);
 await assert.rejects(contract.seal(id,hash,unlock+3));
 await assert.rejects(contract.getCapsule(keccak256(toUtf8Bytes('unknown'))));
 await assert.rejects(contract.seal(keccak256(toUtf8Bytes('past')),hash,block.timestamp-1));
 await eip.request({method:'evm_increaseTime',params:[120]});
 await eip.request({method:'evm_mine',params:[]});
 assert.equal(await contract.isUnlocked(id),true);
 console.log('Contract: immutable commitment, duplicate/past rejection, unknown ID, time lock and release passed');
} finally { await p.destroy(); await eip.disconnect(); }
