// Sepolia mode uses RPC read calls only. All public transactions must be signed in the user wallet.
import fs from 'node:fs';
import {JsonRpcProvider,Contract,ContractFactory} from 'ethers';
const sepolia=process.env.CHRONO_CHAIN_MODE==='sepolia';
const rpc=sepolia?process.env.CHRONO_SEPOLIA_RPC_URL:process.env.CHRONO_RPC_URL??'http://127.0.0.1:8545';
const local=/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(rpc??'');
if(!rpc||(!sepolia&&!local)||(sepolia&&!rpc.startsWith('https://')&&!(local&&process.env.ENVIRONMENT!=='production')))throw Error('Invalid registry RPC configuration');
const provider=new JsonRpcProvider(rpc);
provider.pollingInterval=200;
const network=await provider.getNetwork();
if(network.chainId!==(sepolia?11155111n:31337n))throw Error('Unexpected chain ID');
const artifact=JSON.parse(fs.readFileSync('frontend/public/registry-artifact.json','utf8'));
const command=process.argv[2];
if(sepolia&&['deploy','seal'].includes(command))throw Error('Server-side signing is prohibited on Sepolia');
if(command==='deploy'){
  const signer=await provider.getSigner(0);
  const factory=new ContractFactory(artifact.abi,artifact.bytecode,signer);
  const contract=await factory.deploy();
  await contract.waitForDeployment();
  console.log(JSON.stringify({address:await contract.getAddress(),registrar:await signer.getAddress(),chain_id:Number(network.chainId)}));
}else{
  const input=JSON.parse(fs.readFileSync(0,'utf8'));
  const signer=sepolia?null:await provider.getSigner(0);
  const contract=new Contract(process.env.CHRONO_CONTRACT_ADDRESS,artifact.abi,signer??provider);
  if(sepolia&&(await provider.getCode(await contract.getAddress())).toLowerCase()!==artifact.deployedBytecode.toLowerCase())throw Error('Registry runtime code mismatch');
  if(command==='seal'){
    const tx=await contract.seal('0x'+input.id,'0x'+input.commitment,input.unlock_at);
    const receipt=await tx.wait();
    console.log(JSON.stringify({tx_hash:receipt.hash,chain_id:Number(network.chainId),contract:await contract.getAddress()}));
  }else if(command==='verify'){
    const rec=sepolia?await contract.getScopedCapsule('0x'+input.id,input.registrar):await contract.getCapsule('0x'+input.id);
    const latest=await provider.getBlock('latest');
    console.log(JSON.stringify({commitment:rec.commitment.slice(2),unlock_at:Number(rec.unlockAt),registrar:rec[2],registrar_matches:rec[2].toLowerCase()===(input.registrar??(signer?await signer.getAddress():'')).toLowerCase(),is_unlocked:sepolia?await contract.isScopedUnlocked('0x'+input.id,input.registrar):await contract.isUnlocked('0x'+input.id),chain_timestamp:latest.timestamp}));
  }else if(command==='prepare'){
    const data=contract.interface.encodeFunctionData(sepolia?'sealScoped':'seal',['0x'+input.id,'0x'+input.commitment,input.unlock_at]);
    console.log(JSON.stringify({data,to:await contract.getAddress(),chain_id:Number(network.chainId)}));
  }else if(command==='confirm'){
    const address=(await contract.getAddress()).toLowerCase();
    const receipt=await provider.getTransactionReceipt(input.tx_hash);
    if(!receipt||(sepolia&&await receipt.confirmations()<2)){
      console.log(JSON.stringify({valid:false,pending:true,detail:'Transaction is pending or needs more confirmations'}));
    }else{
      const tx=await provider.getTransaction(input.tx_hash);
      const expectedData=contract.interface.encodeFunctionData(sepolia?'sealScoped':'seal',['0x'+input.id,'0x'+input.commitment,input.unlock_at]);
      const from=input.registrar.toLowerCase();
      const receiptValid=receipt.status===1&&receipt.to?.toLowerCase()===address&&receipt.from.toLowerCase()===from&&tx?.to?.toLowerCase()===address&&tx.from.toLowerCase()===from&&tx.data.toLowerCase()===expectedData.toLowerCase()&&tx.value===0n;
      const eventValid=receipt.logs.some(log=>{
        if(log.address.toLowerCase()!==address)return false;
        try {
          const event=contract.interface.parseLog(log);
          return event?.name==='Sealed'&&event.args.capsuleId.toLowerCase()==='0x'+input.id&&event.args.commitment.toLowerCase()==='0x'+input.commitment&&Number(event.args.unlockAt)===input.unlock_at&&event.args.registrar.toLowerCase()===from;
        }catch{return false;}
      });
      let valid=false;
      if(receiptValid&&eventValid){
        const rec=sepolia?await contract.getScopedCapsule('0x'+input.id,input.registrar):await contract.getCapsule('0x'+input.id);
        valid=rec.commitment.slice(2)===input.commitment&&Number(rec.unlockAt)===input.unlock_at&&rec[2].toLowerCase()===from;
      }
      console.log(JSON.stringify({valid,pending:false,detail:valid?'Wallet transaction and registry record confirmed':'Transaction does not match this capsule and wallet'}));
    }
  }else throw Error('Unknown command');
}
await provider.destroy();
