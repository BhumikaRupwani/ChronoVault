// Fictional, deterministic wallets solely for isolated signature tests.
// Never use these publicly known keys with funds.
import fs from 'node:fs';
import {Wallet,id} from 'ethers';
const {message,fixture}=JSON.parse(fs.readFileSync(0,'utf8'));
const wallet=new Wallet(id('ChronoVault test only '+fixture));
console.log(JSON.stringify({address:wallet.address.toLowerCase(),signature:message?await wallet.signMessage(message):null}));
