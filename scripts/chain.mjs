// Only a local development node is supported. Never use its unlocked accounts
// on a real network.
import fs from 'node:fs';
import {JsonRpcProvider,Contract,ContractFactory} from 'ethers';
const rpc=process.env.CHRONO_RPC_URL??'http://127.0.0.1:8545';
if(!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(rpc))throw Error('Use a local development RPC only');
const provider=new JsonRpcProvider(rpc);
provider.pollingInterval=200;
const network=await provider.getNetwork();
if(network.chainId!==31337n)throw Error('Unexpected local chain ID');
const artifact=JSON.parse(fs.readFileSync('artifacts/ChronoVault.json','utf8'));
const command=process.argv[2];
if(command==='deploy'){
  const signer=await provider.getSigner(0);
  const factory=new ContractFactory(artifact.abi,artifact.bytecode,signer);
  const contract=await factory.deploy();
  await contract.waitForDeployment();
  console.log(JSON.stringify({address:await contract.getAddress(),registrar:await signer.getAddress(),chain_id:Number(network.chainId)}));
}else{
  const input=JSON.parse(fs.readFileSync(0,'utf8'));
  const signer=await provider.getSigner(0);
  const contract=new Contract(process.env.CHRONO_CONTRACT_ADDRESS,artifact.abi,signer);
  if(command==='seal'){
    const tx=await contract.seal('0x'+input.id,'0x'+input.commitment,input.unlock_at);
    const receipt=await tx.wait();
    console.log(JSON.stringify({tx_hash:receipt.hash,chain_id:Number(network.chainId),contract:await contract.getAddress()}));
  }else if(command==='verify'){
    const rec=await contract.getCapsule('0x'+input.id);
    const latest=await provider.getBlock('latest');
    console.log(JSON.stringify({commitment:rec.commitment.slice(2),unlock_at:Number(rec.unlockAt),registrar:rec.registrar,registrar_matches:rec.registrar.toLowerCase()===(await signer.getAddress()).toLowerCase(),is_unlocked:await contract.isUnlocked('0x'+input.id),chain_timestamp:latest.timestamp}));
  }else throw Error('Unknown command');
}
await provider.destroy();
