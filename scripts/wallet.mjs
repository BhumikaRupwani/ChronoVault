// EIP-191 signature recovery, independent of any blockchain RPC.
import fs from 'node:fs';
import {verifyMessage} from 'ethers';
const input=JSON.parse(fs.readFileSync(0,'utf8'));
try {
  console.log(JSON.stringify({address:verifyMessage(input.message,input.signature).toLowerCase()}));
} catch {
  console.log(JSON.stringify({address:null}));
}
